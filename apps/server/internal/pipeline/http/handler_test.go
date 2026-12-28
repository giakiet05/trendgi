package pipelinehttp

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"github.com/gin-gonic/gin"
)

const (
	runID      = "01a1caae-801b-76a5-b71a-cbb2881c6a78"
	commandID  = "01a1caae-901b-76a5-b71a-cbb2881c6a78"
	documentID = "5b1c7e1e-8f6a-5d2b-9a4e-3c1f2b7d8e90"
)

// fakeService records calls and returns canned results or a fixed error.
type fakeService struct {
	clusterMap    model.ClusterMap
	err           error
	created       bool
	kind          model.Kind
	criteria      *model.Criteria
	commandID     string
	action        string
	expected      int64
	runQuery      model.RunListOptions
	documentQuery model.DocumentListOptions
	overrides     map[string]any
	changes       map[string]any
	note          string
	schedule      model.IngestSchedule
	includeAll    bool
	reclusterAt   *time.Time
}

func sampleRun() model.PipelineRun {
	at := time.Date(2026, 11, 12, 8, 0, 0, 0, time.UTC)
	run := model.NewRun(runID, commandID, model.KindIngest, nil, nil, nil, at)
	run.Status = model.RunRunning
	run.Steps[0].Status = model.StepCompleted
	run.Steps[0].Attempts = []model.Attempt{{Number: 1, JobID: "job-1", Status: model.StepCompleted, Counts: map[string]int64{"records_sealed": 3}}}
	run.Steps[1].Status = model.StepRunning
	run.Sealed = &model.Sealed{Offsets: []model.Offset{{Topic: "raw-news", StartOffset: 0, EndOffset: 3}}}
	return run
}

func (f *fakeService) CreateRunWithOverrides(_ context.Context, commandID string, kind model.Kind, criteria *model.Criteria, _ *time.Time, overrides map[string]any) (model.PipelineRun, bool, error) {
	f.commandID, f.kind, f.criteria, f.overrides = commandID, kind, criteria, overrides
	return sampleRun(), f.created, f.err
}
func (f *fakeService) GetConfig(context.Context) (model.ProcessingConfig, error) {
	return model.ProcessingConfig{Revision: 3, Parameters: model.ProcessingParameters{MinClusterSize: 100}}, f.err
}
func (f *fakeService) UpdateConfig(_ context.Context, expected int64, changes map[string]any, note string) (model.ProcessingConfig, error) {
	f.expected, f.changes, f.note = expected, changes, note
	return model.ProcessingConfig{Revision: expected + 1, Parameters: model.ProcessingParameters{MinClusterSize: 120}}, f.err
}
func (f *fakeService) GetSchedule(context.Context) (model.IngestScheduleView, error) {
	return model.IngestScheduleView{IngestSchedule: model.IngestSchedule{Revision: 2, Enabled: true, AnchorTime: "01:00", IntervalMinutes: 360, Timezone: "Asia/Ho_Chi_Minh"}}, f.err
}
func (f *fakeService) UpdateSchedule(_ context.Context, expected int64, next model.IngestSchedule) (model.IngestScheduleView, error) {
	f.expected, f.schedule = expected, next
	next.Revision = expected + 1
	return model.IngestScheduleView{IngestSchedule: next}, f.err
}
func (f *fakeService) ResetAnalytics(_ context.Context, includeBacktests bool) (model.AnalyticsReset, error) {
	f.includeAll = includeBacktests
	return model.AnalyticsReset{ID: "reset-1", IncludeBacktests: includeBacktests, Deleted: map[string]int64{"topics": 31}}, f.err
}
func (f *fakeService) ListResets(context.Context) ([]model.AnalyticsReset, error) {
	return []model.AnalyticsReset{{ID: "reset-1", IncludeBacktests: true}}, f.err
}
func (f *fakeService) ReclusterPreview(_ context.Context, at *time.Time) (model.ReclusterPreview, error) {
	f.reclusterAt = at
	return model.ReclusterPreview{WindowHours: 336, Documents: 66000, MissingVectors: 12}, f.err
}
func (f *fakeService) Recluster(_ context.Context, key string, at *time.Time) (model.PipelineRun, bool, error) {
	f.commandID, f.reclusterAt = key, at
	return sampleRun(), f.created, f.err
}
func (f *fakeService) ConfigHistory(context.Context) ([]model.ConfigRevision, error) {
	return []model.ConfigRevision{{ID: "h", Revision: 2, Changes: []model.ConfigChange{{Key: "min_cluster_size", Before: 100.0, After: 120.0}}}}, f.err
}
func (f *fakeService) GetRun(context.Context, string) (model.PipelineRun, error) {
	return sampleRun(), f.err
}
func (f *fakeService) PinRun(_ context.Context, _ string, pinned bool) (model.PipelineRun, error) {
	run := sampleRun()
	run.Pinned = pinned
	return run, f.err
}
func (f *fakeService) ListRuns(_ context.Context, q model.RunListOptions) (model.Page[model.PipelineRun], error) {
	f.runQuery = q
	return model.Page[model.PipelineRun]{Items: []model.PipelineRun{sampleRun()}, TotalItems: 21}, f.err
}
func (f *fakeService) Control(_ context.Context, _ string, action string, expected int64) (model.PipelineRun, error) {
	f.action, f.expected = action, expected
	return sampleRun(), f.err
}
func (f *fakeService) Summary(context.Context) (model.RunSummary, error) {
	run := sampleRun()
	return model.RunSummary{Data: model.Summary{Observations: 5, Items: 3, Documents: []model.VersionCount{{Version: "v1", Documents: 3}}}, LatestRun: &run, ActiveRun: &run,
		Backlog: model.ComputeBacklog([]model.Watermark{{Topic: "raw-news", Low: 0, High: 9}}, nil)}, f.err
}
func (f *fakeService) ListDocuments(_ context.Context, q model.DocumentListOptions) (model.Page[model.ItemDocument], error) {
	f.documentQuery = q
	return model.Page[model.ItemDocument]{Items: []model.ItemDocument{{ID: documentID, Source: "news", AnalysisText: "Bão"}}, TotalItems: 1}, f.err
}
func (f *fakeService) GetDocument(context.Context, string) (model.DocumentDetail, error) {
	return model.DocumentDetail{Document: model.ItemDocument{ID: documentID}}, f.err
}

func (f *fakeService) PreviewOffsetReset(_ context.Context, target string, at *time.Time) (model.OffsetReset, error) {
	return model.OffsetReset{Target: target, At: at, Partitions: []model.ResetPartition{{Topic: "raw-news", Before: 5, After: 2}}}, f.err
}
func (f *fakeService) CreateOffsetReset(_ context.Context, target string, at *time.Time, reason string) (model.OffsetReset, error) {
	return model.OffsetReset{ID: "reset-1", Target: target, At: at, Reason: reason}, f.err
}
func (f *fakeService) ListOffsetResets(context.Context) ([]model.OffsetReset, error) {
	return []model.OffsetReset{{ID: "reset-1"}}, f.err
}

func (f *fakeService) CreateBacktest(_ context.Context, name string, from, to time.Time, step int64, _ map[string]any) (model.BacktestSeries, error) {
	return model.BacktestSeries{ID: "series-1", Name: name, From: from, To: to, StepHours: step, Status: model.BacktestRunning}, f.err
}
func (f *fakeService) ListBacktests(context.Context) ([]model.BacktestSeries, error) {
	from := time.Date(2026, 11, 20, 0, 0, 0, 0, time.UTC)
	return []model.BacktestSeries{{ID: "series-1", From: from, To: from.Add(12 * time.Hour), StepHours: 6, RunIDs: []string{"a"}}}, f.err
}
func (f *fakeService) GetBacktest(context.Context, string) (model.BacktestSeries, error) {
	return model.BacktestSeries{ID: "series-1", StepHours: 6}, f.err
}
func (f *fakeService) ControlBacktest(_ context.Context, _ string, action string) (model.BacktestSeries, error) {
	f.action = action
	return model.BacktestSeries{ID: "series-1", StepHours: 6}, f.err
}

// serve sends one request through the registered routes and decodes the envelope.
func serve(t *testing.T, service Service, method, target, body string, headers map[string]string) (int, map[string]any) {
	t.Helper()
	gin.SetMode(gin.TestMode)
	router := gin.New()
	handler, err := NewHandler(service, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatalf("create handler: %v", err)
	}
	handler.WithDevMode(headers["X-Test-Dev-Mode"] == "1")
	if err := RegisterRoutes(router.Group("/api/v1/admin/pipeline"), handler); err != nil {
		t.Fatalf("register routes: %v", err)
	}
	request := httptest.NewRequest(method, target, strings.NewReader(body))
	if body != "" {
		request.Header.Set("Content-Type", "application/json")
	}
	for key, value := range headers {
		request.Header.Set(key, value)
	}
	recorder := httptest.NewRecorder()
	router.ServeHTTP(recorder, request)
	var decoded map[string]any
	if err := json.Unmarshal(recorder.Body.Bytes(), &decoded); err != nil {
		t.Fatalf("decode %q: %v", recorder.Body.String(), err)
	}
	return recorder.Code, decoded
}

func TestCreateRunRequiresKeyAndMapsBody(t *testing.T) {
	service := &fakeService{created: true}
	code, body := serve(t, service, http.MethodPost, "/api/v1/admin/pipeline/runs", `{"kind":"REPROCESS","criteria":{"sources":["news"],"last_seen_from":"2026-11-01T00:00:00Z","last_seen_until":"2026-11-02T00:00:00Z"}}`,
		map[string]string{"Idempotency-Key": commandID})
	if code != http.StatusAccepted || service.kind != model.KindReprocess || service.criteria == nil || service.criteria.Sources[0] != "news" || service.commandID != commandID {
		t.Fatalf("status=%d body=%v service=%+v", code, body, service)
	}
	stages := body["data"].(map[string]any)["stages"].([]any)
	if len(stages) != 2 || stages[1].(map[string]any)["name"] != "PROCESSING" || len(stages[1].(map[string]any)["steps"].([]any)) != 0 {
		t.Fatalf("stages = %v", stages)
	}
	steps := stages[0].(map[string]any)["steps"].([]any)
	if len(steps) != 4 || steps[0].(map[string]any)["status"] != "COMPLETED" || steps[2].(map[string]any)["status"] != "PENDING" ||
		steps[1].(map[string]any)["name"] != "STORE_OBSERVATIONS" || steps[2].(map[string]any)["name"] != "EXTRACT_OCR" {
		t.Fatalf("steps = %v", steps)
	}
	for _, tc := range []struct {
		name, body string
		headers    map[string]string
		status     int
		code       string
	}{
		{"missing key", `{"kind":"INGEST"}`, nil, 400, "MALFORMED_REQUEST"},
		{"unknown field", `{"kind":"INGEST","x":1}`, map[string]string{"Idempotency-Key": commandID}, 422, "VALIDATION_FAILED"},
		{"missing kind", `{}`, map[string]string{"Idempotency-Key": commandID}, 422, "VALIDATION_FAILED"},
		{"partial criteria", `{"kind":"REPROCESS","criteria":{"sources":null}}`, map[string]string{"Idempotency-Key": commandID}, 422, "VALIDATION_FAILED"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			status, body := serve(t, &fakeService{}, http.MethodPost, "/api/v1/admin/pipeline/runs", tc.body, tc.headers)
			if status != tc.status || (tc.code != "" && body["error"].(map[string]any)["code"] != tc.code) {
				t.Fatalf("status=%d body=%v", status, body)
			}
		})
	}
	if status, _ := serve(t, &fakeService{created: false}, http.MethodPost, "/api/v1/admin/pipeline/runs", `{"kind":"INGEST"}`, map[string]string{"Idempotency-Key": commandID}); status != http.StatusOK {
		t.Fatalf("replay status = %d", status)
	}
}

func TestControlRoutesAndErrors(t *testing.T) {
	for _, action := range []string{"pause", "resume", "cancel", "retry"} {
		service := &fakeService{}
		code, _ := serve(t, service, http.MethodPost, "/api/v1/admin/pipeline/runs/"+runID+"/"+action, `{"expected_control_revision":2}`, nil)
		if code != http.StatusAccepted || service.action != action || service.expected != 2 {
			t.Fatalf("%s: status=%d service=%+v", action, code, service)
		}
	}
	if code, body := serve(t, &fakeService{}, http.MethodPost, "/api/v1/admin/pipeline/runs/"+runID+"/pause", `{}`, nil); code != 422 || body["error"].(map[string]any)["code"] != "VALIDATION_FAILED" {
		t.Fatalf("missing revision: %d %v", code, body)
	}
	cases := []struct {
		err    error
		status int
		code   string
	}{
		{model.ErrControlConflict, 409, "PIPELINE_CONTROL_CONFLICT"},
		{fmt.Errorf("retry: %w", model.ErrStepRetired), 409, "PIPELINE_STEP_RETIRED"},
		{model.ErrRunAlreadyActive, 409, "PIPELINE_RUN_ALREADY_ACTIVE"},
		{model.ErrRunNotFound, 404, "PIPELINE_RUN_NOT_FOUND"},
		{model.ErrInvalidID, 400, "MALFORMED_REQUEST"},
		{model.ErrIdempotencyKeyReused, 409, "IDEMPOTENCY_KEY_REUSED"},
		{errors.Join(model.ErrDatabaseUnavailable, errors.New("timeout")), 503, "DATABASE_UNAVAILABLE"},
		{errors.New("boom"), 500, "INTERNAL_SERVER_ERROR"},
	}
	for _, tc := range cases {
		code, body := serve(t, &fakeService{err: tc.err}, http.MethodPost, "/api/v1/admin/pipeline/runs/"+runID+"/cancel", `{"expected_control_revision":0}`, nil)
		if code != tc.status || body["error"].(map[string]any)["code"] != tc.code {
			t.Fatalf("%v: status=%d body=%v", tc.err, code, body)
		}
	}
}

func TestReadEndpoints(t *testing.T) {
	service := &fakeService{}
	code, body := serve(t, service, http.MethodGet, "/api/v1/admin/pipeline/runs?filter[kind]=INGEST&filter[status]=PAUSED&page[number]=2&page[size]=10", "", nil)
	if code != 200 || service.runQuery != (model.RunListOptions{Kind: model.KindIngest, Status: model.RunPaused, PageNumber: 2, PageSize: 10}) {
		t.Fatalf("runs: %d %v %+v", code, body, service.runQuery)
	}
	if body["meta"].(map[string]any)["page"].(map[string]any)["total_pages"].(float64) != 3 {
		t.Fatalf("page meta = %v", body["meta"])
	}
	for _, target := range []string{"/api/v1/admin/pipeline/runs?filter[kind]=BATCH", "/api/v1/admin/pipeline/runs?filter[status]=DONE", "/api/v1/admin/pipeline/documents?filter[flag]=spam", "/api/v1/admin/pipeline/documents?filter[run_id]=x"} {
		if code, _ := serve(t, &fakeService{}, http.MethodGet, target, "", nil); code != 400 {
			t.Fatalf("%s: status %d", target, code)
		}
	}
	code, body = serve(t, service, http.MethodGet, "/api/v1/admin/pipeline/summary", "", nil)
	data := body["data"].(map[string]any)
	if backlog := data["backlog"].(map[string]any); backlog["available"] != true || backlog["pending"].(float64) != 9 || len(backlog["partitions"].([]any)) != 1 {
		t.Fatalf("backlog = %v", backlog)
	}
	if code != 200 || data["items"].(float64) != 3 || data["active_run"].(map[string]any)["id"] != runID {
		t.Fatalf("summary: %d %v", code, body)
	}
	code, body = serve(t, service, http.MethodGet, "/api/v1/admin/pipeline/documents?filter[q]=b%C3%A3o&filter[source]=news", "", nil)
	if code != 200 || service.documentQuery.Search != "bão" || body["data"].([]any)[0].(map[string]any)["id"] != documentID {
		t.Fatalf("documents: %d %v", code, body)
	}
	if code, _ := serve(t, service, http.MethodGet, "/api/v1/admin/pipeline/documents/"+documentID, "", nil); code != 200 {
		t.Fatalf("document status %d", code)
	}
	if code, body := serve(t, &fakeService{err: model.ErrDocumentNotFound}, http.MethodGet, "/api/v1/admin/pipeline/documents/"+documentID, "", nil); code != 404 || body["error"].(map[string]any)["code"] != "ITEM_DOCUMENT_NOT_FOUND" {
		t.Fatalf("missing document: %d %v", code, body)
	}
}

func TestConstructorRejectsNil(t *testing.T) {
	if _, err := NewHandler(nil, slog.Default()); err == nil {
		t.Fatal("expected error")
	}
	if err := RegisterRoutes(nil, &Handler{}); err == nil {
		t.Fatal("expected error")
	}
}

// TestOffsetResetRoutes verifies the offset reset endpoints and their error mapping.
func TestOffsetResetRoutes(t *testing.T) {
	t.Parallel()

	status, body := serve(t, &fakeService{}, http.MethodPost, "/api/v1/admin/pipeline/offset-resets/preview",
		`{"target":"time","at":"2026-11-01T00:00:00+07:00"}`, nil)
	if status != http.StatusOK || body["data"].(map[string]any)["target"] != "time" {
		t.Fatalf("unexpected preview %d %v", status, body)
	}
	status, body = serve(t, &fakeService{}, http.MethodPost, "/api/v1/admin/pipeline/offset-resets", `{"target":"latest","reason":"skip"}`, nil)
	if status != http.StatusCreated || body["data"].(map[string]any)["reason"] != "skip" {
		t.Fatalf("unexpected create %d %v", status, body)
	}
	status, _ = serve(t, &fakeService{}, http.MethodGet, "/api/v1/admin/pipeline/offset-resets", "", nil)
	if status != http.StatusOK {
		t.Fatalf("unexpected list status %d", status)
	}
	for _, tc := range []struct {
		err    error
		status int
		code   string
	}{
		{model.ErrIngestActive, http.StatusConflict, "PIPELINE_INGEST_ACTIVE"},
		{model.ErrWorkerUnavailable, http.StatusServiceUnavailable, "PROCESSOR_UNAVAILABLE"},
		{model.NewValidationError("target", "must be time, earliest or latest"), http.StatusUnprocessableEntity, "VALIDATION_FAILED"},
	} {
		status, body = serve(t, &fakeService{err: tc.err}, http.MethodPost, "/api/v1/admin/pipeline/offset-resets", `{"target":"latest"}`, nil)
		if status != tc.status || body["error"].(map[string]any)["code"] != tc.code {
			t.Fatalf("expected %d %s, got %d %v", tc.status, tc.code, status, body)
		}
	}
	status, _ = serve(t, &fakeService{}, http.MethodPost, "/api/v1/admin/pipeline/offset-resets", `{"target":"latest","extra":1}`, nil)
	if status != http.StatusUnprocessableEntity {
		t.Fatalf("expected unknown fields to be rejected, got %d", status)
	}
}

// TestBacktestSnapshotResponse preserves the frozen configuration and an array-valued override list on the wire.
func TestBacktestSnapshotResponse(t *testing.T) {
	t.Parallel()
	series := model.BacktestSeries{ID: "frozen-series", StepHours: 6, ConfigRevision: 4,
		Parameters: &model.ProcessingParameters{AnalysisMode: "none", DataSources: []string{"news"}, DiscoveryScope: "seed_only"}}
	data, err := json.Marshal(newBacktestResponse(series))
	if err != nil {
		t.Fatal(err)
	}
	var response struct {
		ConfigRevision int64                      `json:"config_revision"`
		Parameters     model.ProcessingParameters `json:"parameters"`
		Overrides      []model.ConfigChange       `json:"overrides"`
	}
	if err := json.Unmarshal(data, &response); err != nil {
		t.Fatal(err)
	}
	if response.ConfigRevision != 4 || response.Parameters.AnalysisMode != "none" || response.Parameters.DiscoveryScope != "seed_only" ||
		len(response.Parameters.DataSources) != 1 || response.Parameters.DataSources[0] != "news" || response.Overrides == nil || len(response.Overrides) != 0 {
		t.Fatalf("unexpected snapshot response: %s", data)
	}
}

// TestBacktestRoutes verifies the dev-only gate, defaults, progress and error mapping of backtest series.
func TestBacktestRoutes(t *testing.T) {
	t.Parallel()
	dev := map[string]string{"X-Test-Dev-Mode": "1"}

	status, body := serve(t, &fakeService{}, http.MethodGet, "/api/v1/admin/pipeline/backtests", "", nil)
	if status != http.StatusForbidden || body["error"].(map[string]any)["code"] != "DEV_MODE_REQUIRED" {
		t.Fatalf("production mode must reject backtests, got %d %v", status, body)
	}
	status, body = serve(t, &fakeService{}, http.MethodGet, "/api/v1/admin/pipeline/backtests", "", dev)
	item := body["data"].([]any)[0].(map[string]any)
	if status != http.StatusOK || item["total"] != float64(3) || item["completed"] != float64(1) {
		t.Fatalf("unexpected list %d %v", status, body)
	}
	status, body = serve(t, &fakeService{}, http.MethodPost, "/api/v1/admin/pipeline/backtests",
		`{"name":"live-week","from":"2026-11-20T00:00:00Z","to":"2026-11-21T00:00:00Z"}`, dev)
	if status != http.StatusCreated || body["data"].(map[string]any)["step_hours"] != float64(6) {
		t.Fatalf("unexpected create %d %v", status, body)
	}
	status, _ = serve(t, &fakeService{}, http.MethodPost, "/api/v1/admin/pipeline/backtests", `{"name":"x"}`, dev)
	if status != http.StatusUnprocessableEntity {
		t.Fatalf("missing times must be rejected, got %d", status)
	}
	service := &fakeService{}
	if status, _ = serve(t, service, http.MethodPost, "/api/v1/admin/pipeline/backtests/series-1/pause", "", dev); status != http.StatusAccepted || service.action != "pause" {
		t.Fatalf("pause: %d %q", status, service.action)
	}
	for _, tc := range []struct {
		err    error
		status int
		code   string
	}{
		{model.ErrBacktestNotFound, http.StatusNotFound, "BACKTEST_NOT_FOUND"},
		{model.ErrBacktestNameTaken, http.StatusConflict, "BACKTEST_NAME_TAKEN"},
		{model.ErrBacktestControlConflict, http.StatusConflict, "BACKTEST_CONTROL_CONFLICT"},
	} {
		status, body = serve(t, &fakeService{err: tc.err}, http.MethodGet, "/api/v1/admin/pipeline/backtests/series-1", "", dev)
		if status != tc.status || body["error"].(map[string]any)["code"] != tc.code {
			t.Fatalf("expected %d %s, got %d %v", tc.status, tc.code, status, body)
		}
	}

	// Production mode with BacktestEnabled=true allows /backtests while keeping /dev strictly forbidden.
	h, err := NewHandler(&fakeService{}, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatalf("NewHandler: %v", err)
	}
	h.WithDevMode(false).WithBacktestEnabled(true)
	router := gin.New()
	if err := RegisterRoutes(router.Group("/api/v1/admin/pipeline"), h); err != nil {
		t.Fatalf("RegisterRoutes: %v", err)
	}
	recBT := httptest.NewRecorder()
	router.ServeHTTP(recBT, httptest.NewRequest(http.MethodGet, "/api/v1/admin/pipeline/backtests", nil))
	if recBT.Code != http.StatusOK {
		t.Fatalf("expected 200 on /backtests with BacktestEnabled=true in prod, got %d", recBT.Code)
	}
	recDev := httptest.NewRecorder()
	router.ServeHTTP(recDev, httptest.NewRequest(http.MethodPost, "/api/v1/admin/pipeline/dev/reset-analytics", strings.NewReader(`{"confirm":"RESET"}`)))
	if recDev.Code != http.StatusForbidden {
		t.Fatalf("expected 403 on /dev/reset-analytics in prod even with BacktestEnabled=true, got %d", recDev.Code)
	}
}

// TestConfigRoutes checks the config read, update validation and history, and run overrides.
func TestConfigRoutes(t *testing.T) {
	service := &fakeService{created: true}
	code, body := serve(t, service, http.MethodGet, "/api/v1/admin/pipeline/config", "", nil)
	data, _ := body["data"].(map[string]any)
	if code != http.StatusOK || data["revision"] != 3.0 || len(data["fields"].([]any)) != len(model.ConfigFields) || data["values"].(map[string]any)["min_cluster_size"] != 100.0 {
		t.Fatalf("get config: %d %v", code, body)
	}
	visible := map[string]map[string]any{}
	for _, raw := range data["fields"].([]any) {
		f := raw.(map[string]any)
		if when, ok := f["visible_when"].(map[string]any); ok {
			visible[f["key"].(string)] = when
		}
	}
	if len(visible) != 12 || visible["review.name_min_probability"]["review.merge_same_names"] != "on" || visible["writing.topic_effort"]["analysis_mode"] != "full" || visible["facets.max_facets"]["facets.enabled"] != "on" || visible["matching.regroup_min_cluster_size"]["matching.regroup_leftovers"] != "on" || visible["umap_neighbors"]["reduction"] != "umap" || visible["burst_alpha"]["burst_mode"] != "on" || visible["burst_window_hours"]["burst_mode"] != "on" {
		t.Fatalf("visible_when must scope only the UMAP, burst, regroup, name, facet and reasoning fields: %v", visible)
	}
	code, body = serve(t, service, http.MethodPut, "/api/v1/admin/pipeline/config", `{"expected_revision":3,"changes":{"min_cluster_size":120},"note":"tune"}`, nil)
	if code != http.StatusOK || service.expected != 3 || service.changes["min_cluster_size"] != 120.0 || service.note != "tune" {
		t.Fatalf("put config: %d %v %+v", code, body, service)
	}
	if code, _ = serve(t, service, http.MethodPut, "/api/v1/admin/pipeline/config", `{"changes":{}}`, nil); code != http.StatusUnprocessableEntity {
		t.Fatalf("missing revision: %d", code)
	}
	service.err = model.ErrConfigRevisionConflict
	if code, body = serve(t, service, http.MethodPut, "/api/v1/admin/pipeline/config", `{"expected_revision":1,"changes":{}}`, nil); code != http.StatusConflict {
		t.Fatalf("conflict: %d %v", code, body)
	}
	service.err = nil
	if code, body = serve(t, service, http.MethodGet, "/api/v1/admin/pipeline/config/history", "", nil); code != http.StatusOK || len(body["data"].([]any)) != 1 {
		t.Fatalf("history: %d %v", code, body)
	}
	code, _ = serve(t, service, http.MethodPost, "/api/v1/admin/pipeline/runs", `{"kind":"INGEST","parameters":{"seed":7}}`, map[string]string{"Idempotency-Key": commandID})
	if code != http.StatusAccepted || service.overrides["seed"] != 7.0 {
		t.Fatalf("run overrides: %d %+v", code, service.overrides)
	}
}

// TestScheduleRoutes reads and replaces the ingest schedule, requiring the revision and the enabled flag.
func TestScheduleRoutes(t *testing.T) {
	service := &fakeService{}
	code, body := serve(t, service, http.MethodGet, "/api/v1/admin/pipeline/schedule", "", nil)
	data, _ := body["data"].(map[string]any)
	if code != http.StatusOK || data["revision"] != 2.0 || data["enabled"] != true || data["interval_minutes"] != 360.0 {
		t.Fatalf("get schedule: %d %v", code, body)
	}
	code, body = serve(t, service, http.MethodPut, "/api/v1/admin/pipeline/schedule",
		`{"expected_revision":2,"enabled":false,"anchor_time":"02:30","interval_minutes":180,"timezone":"Asia/Ho_Chi_Minh"}`, nil)
	if code != http.StatusOK || service.expected != 2 || service.schedule.Enabled || service.schedule.AnchorTime != "02:30" || service.schedule.IntervalMinutes != 180 {
		t.Fatalf("put schedule: %d %v %+v", code, body, service.schedule)
	}
	for _, payload := range []string{`{"enabled":true}`, `{"expected_revision":2}`} {
		if code, _ = serve(t, service, http.MethodPut, "/api/v1/admin/pipeline/schedule", payload, nil); code != http.StatusUnprocessableEntity {
			t.Fatalf("payload %s: %d", payload, code)
		}
	}
	service.err = model.ErrScheduleRevisionConflict
	if code, _ = serve(t, service, http.MethodPut, "/api/v1/admin/pipeline/schedule", `{"expected_revision":1,"enabled":true}`, nil); code != http.StatusConflict {
		t.Fatalf("conflict: %d", code)
	}
}

// TestDevToolRoutes requires dev mode, the RESET confirmation and an Idempotency-Key, and passes T through.
func TestDevToolRoutes(t *testing.T) {
	dev := map[string]string{"X-Test-Dev-Mode": "1"}
	if status, _ := serve(t, &fakeService{}, http.MethodPost, "/api/v1/admin/pipeline/dev/reset-analytics", `{"confirm":"RESET"}`, nil); status != http.StatusForbidden {
		t.Fatalf("production mode must reject the reset, got %d", status)
	}
	service := &fakeService{}
	if status, _ := serve(t, service, http.MethodPost, "/api/v1/admin/pipeline/dev/reset-analytics", `{"confirm":"reset"}`, dev); status != http.StatusUnprocessableEntity {
		t.Fatalf("wrong confirmation: %d", status)
	}
	status, body := serve(t, service, http.MethodPost, "/api/v1/admin/pipeline/dev/reset-analytics", `{"confirm":"RESET","include_backtests":true}`, dev)
	if status != http.StatusOK || !service.includeAll || body["data"].(map[string]any)["deleted"].(map[string]any)["topics"] != 31.0 {
		t.Fatalf("reset: %d %v", status, body)
	}
	service.err = model.ErrRunAlreadyActive
	if status, _ = serve(t, service, http.MethodPost, "/api/v1/admin/pipeline/dev/reset-analytics", `{"confirm":"RESET"}`, dev); status != http.StatusConflict {
		t.Fatalf("active run: %d", status)
	}

	if status, body = serve(t, &fakeService{}, http.MethodGet, "/api/v1/admin/pipeline/dev/resets", "", dev); status != http.StatusOK || len(body["data"].([]any)) != 1 {
		t.Fatalf("reset history: %d %v", status, body)
	}
	service = &fakeService{created: true}
	status, body = serve(t, service, http.MethodGet, "/api/v1/admin/pipeline/dev/recluster?evaluated_at=2026-11-10T04:17:00Z", "", dev)
	if status != http.StatusOK || service.reclusterAt == nil || !service.reclusterAt.Equal(time.Date(2026, 11, 10, 4, 17, 0, 0, time.UTC)) || body["data"].(map[string]any)["missing_vectors"] != 12.0 {
		t.Fatalf("preview: %d %v", status, body)
	}
	if status, _ = serve(t, service, http.MethodGet, "/api/v1/admin/pipeline/dev/recluster?evaluated_at=yesterday", "", dev); status != http.StatusUnprocessableEntity {
		t.Fatalf("bad time: %d", status)
	}
	if status, _ = serve(t, service, http.MethodPost, "/api/v1/admin/pipeline/dev/recluster", `{}`, dev); status != http.StatusBadRequest {
		t.Fatalf("missing key: %d", status)
	}
	headers := map[string]string{"X-Test-Dev-Mode": "1", "Idempotency-Key": commandID}
	if status, _ = serve(t, service, http.MethodPost, "/api/v1/admin/pipeline/dev/recluster", `{}`, headers); status != http.StatusAccepted || service.reclusterAt != nil || service.commandID != commandID {
		t.Fatalf("recluster: %d %+v", status, service)
	}
}

// GetClusterMap supplies map fixtures for pipeline tests.
func (f *fakeService) GetClusterMap(context.Context, string) (model.ClusterMap, error) {
	if f.err != nil {
		return model.ClusterMap{}, f.err
	}
	if f.clusterMap.RunID == "" {
		return model.ClusterMap{}, model.ErrClusterMapNotFound
	}
	return f.clusterMap, nil
}

// TestClusterMapEndpoint verifies the public success and legacy-empty error envelopes.
func TestClusterMapEndpoint(t *testing.T) {
	topicID := "topic"
	fixture := model.ClusterMap{RunID: runID, Clusters: []model.MapCluster{{Label: 0, TopicName: "ECCO", Decision: &model.ClusterDecision{Action: "JOINED", TopicID: &topicID}}}}
	status, body := serve(t, &fakeService{clusterMap: fixture}, "GET", "/api/v1/admin/pipeline/runs/"+runID+"/cluster-map", "", nil)
	if status != 200 || body["success"] != true {
		t.Fatalf("success: %d %+v", status, body)
	}
	data := body["data"].(map[string]any)
	cluster := data["clusters"].([]any)[0].(map[string]any)
	if cluster["decision"].(map[string]any)["topic_id"] != "topic" || cluster["topic_name"] != "ECCO" {
		t.Fatalf("missing enrichment: %+v", cluster)
	}
	status, body = serve(t, &fakeService{}, "GET", "/api/v1/admin/pipeline/runs/"+runID+"/cluster-map", "", nil)
	if status != 404 || body["error"].(map[string]any)["code"] != "CLUSTER_MAP_NOT_FOUND" {
		t.Fatalf("empty: %d %+v", status, body)
	}
}

// TestPinRoutes keeps and releases the detail of a run and maps an expired run to a conflict.
func TestPinRoutes(t *testing.T) {
	t.Parallel()
	for action, want := range map[string]bool{"pin": true, "unpin": false} {
		code, body := serve(t, &fakeService{}, http.MethodPost, "/api/v1/admin/pipeline/runs/"+runID+"/"+action, "", nil)
		if code != http.StatusOK || body["data"].(map[string]any)["pinned"] != want {
			t.Fatalf("%s: %d %v", action, code, body)
		}
	}
	code, body := serve(t, &fakeService{err: model.ErrRunDetailsExpired}, http.MethodPost, "/api/v1/admin/pipeline/runs/"+runID+"/pin", "", nil)
	if code != http.StatusConflict || body["error"].(map[string]any)["code"] != "PIPELINE_RUN_DETAILS_EXPIRED" {
		t.Fatalf("expired: %d %v", code, body)
	}
}
