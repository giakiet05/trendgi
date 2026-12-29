package proposalhttp

import (
	"context"
	"io"
	"log/slog"
	"net/http"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	"github.com/gin-gonic/gin"
)

// fakePolicyService keeps one policy and checks the expected revision.
type fakePolicyService struct{ policy model.Policy }

func (f *fakePolicyService) Policy(context.Context) (model.Policy, error) { return f.policy, nil }

func (f *fakePolicyService) UpdatePolicy(_ context.Context, expected int64, policy model.Policy) (model.Policy, error) {
	if expected != f.policy.Revision {
		return model.Policy{}, model.ErrPolicyConflict
	}
	if err := policy.Validate(); err != nil {
		return model.Policy{}, err
	}
	policy.Revision, policy.UpdatedAt = expected+1, time.Date(2026, 11, 30, 0, 0, 0, 0, time.UTC)
	f.policy = policy
	return policy, nil
}

// ActiveTopicKeywords returns a fixed count.
func (f *fakePolicyService) ActiveTopicKeywords(context.Context) (int, error) { return 7, nil }

func TestPolicyRoutes(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := gin.New()
	handler, err := NewHandler(&fakeService{}, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatal(err)
	}
	policies := &fakePolicyService{policy: model.DefaultPolicy()}
	if err := RegisterRoutes(router.Group("/api/v1/admin/keyword-proposals"), handler.WithPolicy(policies)); err != nil {
		t.Fatal(err)
	}
	status, payload := do(t, router, http.MethodGet, "/api/v1/admin/keyword-proposals/policy", "")
	data := payload["data"].(map[string]any)
	if status != http.StatusOK || data["keyword_ttl_hours"].(float64) != 24 || data["action"] != "ARCHIVE" || data["auto_approve"] != false || data["auto_approve_min_score"].(float64) != 80 || data["active_topic_keywords"].(float64) != 7 {
		t.Fatalf("GET policy = %d %v", status, payload)
	}
	body := `{"proposal_ttl_hours":12,"expire_proposals_when_topic_inactive":true,"keyword_ttl_hours":48,"user_keyword_default_ttl_hours":72,"keyword_after_topic_inactive_hours":24,
		"keyword_max_empty_crawls":4,"action":"NOTIFY","keyword_archive_retention_days":14,"proposal_archive_retention_days":10,"renewal_min_natural_items":5,"max_keywords_per_topic":3,"max_topic_keywords":30,
		"sweep_enabled":true,"auto_approve":true,"auto_approve_min_score":85,"auto_approve_sources":["facebook","tiktok"],"expected_revision":0}`
	status, payload = do(t, router, http.MethodPut, "/api/v1/admin/keyword-proposals/policy", body)
	data = payload["data"].(map[string]any)
	if status != http.StatusOK || data["revision"].(float64) != 1 || data["action"] != "NOTIFY" || data["auto_approve"] != true || data["auto_approve_min_score"].(float64) != 85 || data["active_topic_keywords"].(float64) != 7 {
		t.Fatalf("PUT policy = %d %v", status, payload)
	}
	status, _ = do(t, router, http.MethodPut, "/api/v1/admin/keyword-proposals/policy", body)
	if status != http.StatusConflict {
		t.Fatalf("stale PUT = %d", status)
	}
	status, payload = do(t, router, http.MethodPut, "/api/v1/admin/keyword-proposals/policy", `{"expected_revision":1}`)
	if status != http.StatusUnprocessableEntity {
		t.Fatalf("incomplete PUT = %d %v", status, payload)
	}
}

func TestListQueryAcceptsScoreSort(t *testing.T) {
	query, err := ParseListQuery("filter[status]=PENDING&sort=-review_score")
	if err != nil || !query.ByScore || query.Status != model.StatusPending {
		t.Fatalf("query = %+v, err = %v", query, err)
	}
	if _, err := ParseListQuery("sort=score"); err == nil {
		t.Fatal("unknown sort must fail")
	}
	if query, err := ParseListQuery("filter[status]=EXPIRED"); err != nil || query.ByScore || query.Status != model.StatusExpired {
		t.Fatalf("query = %+v, err = %v", query, err)
	}
}
