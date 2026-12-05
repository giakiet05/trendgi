package proposalhttp

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/gin-gonic/gin"
)

const proposalID = "6f1c2c43-5d0e-5b7e-9a51-0e5d4f3b2a10"

// fakeService records calls and returns canned results.
type fakeService struct {
	listed   model.ListOptions
	sources  []scrapermodel.Source
	expected int64
	replace  []string
	err      error
}

func (f *fakeService) List(_ context.Context, options model.ListOptions) (model.Page, error) {
	f.listed = options
	decided := time.Date(2026, 11, 15, 8, 0, 0, 0, time.UTC)
	return model.Page{Items: []model.KeywordProposal{{ID: proposalID, TopicID: "topic-1", Query: "bão yagi", Status: model.StatusApproved,
		DecidedAt: &decided, Keywords: []model.LinkedKeyword{{Source: scrapermodel.SourceThreads, KeywordID: "k1", Created: true}}}}, TotalItems: 21}, f.err
}

func (f *fakeService) ApproveReplacing(_ context.Context, id string, sources []scrapermodel.Source, expected int64, replace []string) (model.KeywordProposal, error) {
	f.sources, f.expected, f.replace = sources, expected, replace
	return model.KeywordProposal{ID: id, Status: model.StatusApproved, Revision: expected + 1}, f.err
}

func (f *fakeService) Reject(_ context.Context, id string, expected int64) (model.KeywordProposal, error) {
	f.expected = expected
	return model.KeywordProposal{ID: id, Status: model.StatusRejected, Revision: expected + 1}, f.err
}

func (f *fakeService) Restore(_ context.Context, id string, expected int64) (model.KeywordProposal, error) {
	f.expected = expected
	return model.KeywordProposal{ID: id, Status: model.StatusPending, Revision: expected + 1}, f.err
}

func newRouter(t *testing.T, service Service) *gin.Engine {
	t.Helper()
	gin.SetMode(gin.TestMode)
	router := gin.New()
	handler, err := NewHandler(service, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatal(err)
	}
	if err := RegisterRoutes(router.Group("/api/v1/admin/keyword-proposals"), handler); err != nil {
		t.Fatal(err)
	}
	return router
}

func do(t *testing.T, router http.Handler, method, path, body string) (int, map[string]any) {
	t.Helper()
	request := httptest.NewRequest(method, path, strings.NewReader(body))
	if body != "" {
		request.Header.Set("Content-Type", "application/json")
	}
	recorder := httptest.NewRecorder()
	router.ServeHTTP(recorder, request)
	payload := map[string]any{}
	if err := json.Unmarshal(recorder.Body.Bytes(), &payload); err != nil {
		t.Fatalf("decode %s: %v", recorder.Body.String(), err)
	}
	return recorder.Code, payload
}

func errorCode(payload map[string]any) string {
	return payload["error"].(map[string]any)["code"].(string)
}

func TestListParsesFiltersAndRendersPage(t *testing.T) {
	service := &fakeService{}
	router := newRouter(t, service)
	status, payload := do(t, router, "GET", "/api/v1/admin/keyword-proposals?filter[status]=PENDING&page[number]=2&page[size]=10", "")
	if status != 200 || service.listed != (model.ListOptions{Status: model.StatusPending, PageNumber: 2, PageSize: 10}) {
		t.Fatalf("list: %d %+v", status, service.listed)
	}
	item := payload["data"].([]any)[0].(map[string]any)
	if item["decided_at"] != "2026-11-15T08:00:00Z" || item["keywords"].([]any)[0].(map[string]any)["keyword_id"] != "k1" {
		t.Fatalf("item: %#v", item)
	}
	if pages := payload["meta"].(map[string]any)["page"].(map[string]any)["total_pages"]; pages != float64(3) {
		t.Fatalf("total pages: %v", pages)
	}
	if status, _ := do(t, router, "GET", "/api/v1/admin/keyword-proposals?filter[namespace]=bt-series&sort=-review_score", ""); status != 200 ||
		service.listed != (model.ListOptions{Namespace: "bt-series", ByScore: true, PageNumber: 1, PageSize: 20}) {
		t.Fatalf("namespace list: %d %+v", status, service.listed)
	}
	for _, query := range []string{"filter[status]=DONE", "filter[topic]=x", "page[size]=0", "page[number]=a", "filter[status]=PENDING&filter[status]=APPROVED"} {
		if status, payload := do(t, router, "GET", "/api/v1/admin/keyword-proposals?"+query, ""); status != 400 || errorCode(payload) != "INVALID_QUERY_PARAMETER" {
			t.Errorf("%s: %d %v", query, status, payload)
		}
	}
}

func TestApproveAndRejectRequests(t *testing.T) {
	service := &fakeService{}
	router := newRouter(t, service)
	path := "/api/v1/admin/keyword-proposals/" + proposalID
	status, payload := do(t, router, "POST", path+"/approve", `{"sources":["threads","youtube"],"expected_revision":0}`)
	if status != 200 || payload["data"].(map[string]any)["status"] != "APPROVED" || len(service.sources) != 2 || service.sources[1] != scrapermodel.SourceYouTube {
		t.Fatalf("approve: %d %v %v", status, payload, service.sources)
	}
	if payload["data"].(map[string]any)["keywords"] == nil {
		t.Fatal("keywords must render as an empty list, not null")
	}
	if service.replace != nil {
		t.Fatalf("replace without replace_queries = %v, want nil", service.replace)
	}
	status, _ = do(t, router, "POST", path+"/approve", `{"sources":["threads"],"expected_revision":0,"replace_queries":["lũ quét"]}`)
	if status != 200 || len(service.replace) != 1 || service.replace[0] != "lũ quét" {
		t.Fatalf("approve with replace_queries: %d %v", status, service.replace)
	}
	status, payload = do(t, router, "POST", path+"/reject", `{"expected_revision":4}`)
	if status != 200 || payload["data"].(map[string]any)["revision"] != float64(5) || service.expected != 4 {
		t.Fatalf("reject: %d %v", status, payload)
	}
	for body, code := range map[string]string{
		`{"sources":["threads"]}`:                             "VALIDATION_FAILED",
		`{"sources":["threads"],"expected_revision":-1}`:      "VALIDATION_FAILED",
		`{"sources":["threads"],"expected_revision":0,"x":1}`: "VALIDATION_FAILED",
		`{"sources":"threads","expected_revision":0}`:         "VALIDATION_FAILED",
		`[]`: "MALFORMED_REQUEST",
	} {
		if status, payload := do(t, router, "POST", path+"/approve", body); errorCode(payload) != code || status >= 500 {
			t.Errorf("%s: %d %v", body, status, payload)
		}
	}
}

func TestDomainErrorsMapToStableCodes(t *testing.T) {
	cases := []struct {
		err    error
		status int
		code   string
	}{
		{model.ErrInvalidID, 400, "MALFORMED_REQUEST"},
		{model.ErrProposalNotFound, 404, "KEYWORD_PROPOSAL_NOT_FOUND"},
		{model.ErrDecisionConflict, 409, "KEYWORD_PROPOSAL_CONFLICT"},
		{errors.Join(errors.New("decide"), model.ErrNotLive), 409, "KEYWORD_PROPOSAL_NOT_LIVE"},
		{model.NewValidationError("sources", "must contain at least one source"), 422, "VALIDATION_FAILED"},
		{errors.Join(model.ErrDatabaseUnavailable, errors.New("timeout")), 503, "DATABASE_UNAVAILABLE"},
		{errors.New("boom"), 500, "INTERNAL_SERVER_ERROR"},
	}
	for _, tc := range cases {
		router := newRouter(t, &fakeService{err: tc.err})
		status, payload := do(t, router, "POST", "/api/v1/admin/keyword-proposals/"+proposalID+"/reject", `{"expected_revision":0}`)
		if status != tc.status || errorCode(payload) != tc.code {
			t.Errorf("%v: %d %v", tc.err, status, payload)
		}
	}
}
