package publication

import (
	"bytes"
	"encoding/csv"
	"encoding/json"
	"io"
	"log/slog"
	"net/http"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

// TestExportEndpointsServeValidCSVAndJSON verifies admin, public topic (CSV/JSON/MD), ranking, and archive exports (plan v0.9.18).
func TestExportEndpointsServeValidCSVAndJSON(t *testing.T) {
	gin.SetMode(gin.TestMode)
	service := newTestService(t, newFixture())
	handler, err := NewHandler(service, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatal(err)
	}
	router := gin.New()
	handler.RegisterAdminRoutes(router.Group("/api/v1/admin/publication"))
	handler.RegisterPublicRoutes(router.Group("/api/public/v1"))

	// Admin CSV export with UTF-8 BOM.
	csvRes := call(router, http.MethodGet, "/api/v1/admin/publication/export/topics?view=all&format=csv", "")
	if csvRes.Code != http.StatusOK {
		t.Fatalf("admin csv status = %d, body = %s", csvRes.Code, csvRes.Body.String())
	}
	if !strings.Contains(csvRes.Header().Get("Content-Disposition"), "attachment;") {
		t.Fatalf("missing attachment header: %q", csvRes.Header().Get("Content-Disposition"))
	}
	raw := csvRes.Body.Bytes()
	if !bytes.HasPrefix(raw, utf8BOM) {
		t.Fatal("CSV export missing UTF-8 BOM for Excel compatibility")
	}
	records, err := csv.NewReader(bytes.NewReader(bytes.TrimPrefix(raw, utf8BOM))).ReadAll()
	if err != nil || len(records) < 2 {
		t.Fatalf("invalid admin csv: err=%v rows=%d", err, len(records))
	}

	// Admin JSON export.
	jsonRes := call(router, http.MethodGet, "/api/v1/admin/publication/export/topics?view=live&format=json", "")
	if jsonRes.Code != http.StatusOK {
		t.Fatalf("admin json status = %d", jsonRes.Code)
	}
	var adminPayload map[string]any
	if err := json.Unmarshal(jsonRes.Body.Bytes(), &adminPayload); err != nil {
		t.Fatalf("invalid admin json: %v", err)
	}
	if _, ok := adminPayload["topics"]; !ok {
		t.Fatalf("missing topics key in admin export: %+v", adminPayload)
	}

	// Public topic CSV, JSON, and Markdown export.
	pubCSV := call(router, http.MethodGet, "/api/public/v1/topics/bbbb2222/export?format=csv", "")
	if pubCSV.Code != http.StatusOK {
		t.Fatalf("public csv status = %d, body = %s", pubCSV.Code, pubCSV.Body.String())
	}
	pubRows, err := csv.NewReader(bytes.NewReader(bytes.TrimPrefix(pubCSV.Body.Bytes(), utf8BOM))).ReadAll()
	if err != nil || len(pubRows) < 5 {
		t.Fatalf("invalid public csv: err=%v rows=%d", err, len(pubRows))
	}
	if !strings.Contains(pubCSV.Body.String(), "sources") {
		t.Fatalf("enriched public csv missing sources row: %s", pubCSV.Body.String())
	}
	pubJSON := call(router, http.MethodGet, "/api/public/v1/topics/bbbb2222/export?format=json", "")
	if pubJSON.Code != http.StatusOK {
		t.Fatalf("public json status = %d", pubJSON.Code)
	}
	pubMD := call(router, http.MethodGet, "/api/public/v1/topics/bbbb2222/export?format=md", "")
	if pubMD.Code != http.StatusOK {
		t.Fatalf("public md status = %d, body = %s", pubMD.Code, pubMD.Body.String())
	}
	if !strings.HasPrefix(pubMD.Header().Get("Content-Type"), "text/markdown") || !strings.HasPrefix(pubMD.Body.String(), "# ") {
		t.Fatalf("unexpected markdown export response: ct=%q body=%q", pubMD.Header().Get("Content-Type"), pubMD.Body.String())
	}

	// Public hot ranking export (CSV + JSON).
	rankCSV := call(router, http.MethodGet, "/api/public/v1/rankings/hot/export?format=csv", "")
	if rankCSV.Code != http.StatusOK {
		t.Fatalf("ranking csv status = %d, body = %s", rankCSV.Code, rankCSV.Body.String())
	}
	rankRows, err := csv.NewReader(bytes.NewReader(bytes.TrimPrefix(rankCSV.Body.Bytes(), utf8BOM))).ReadAll()
	if err != nil || len(rankRows) < 2 {
		t.Fatalf("invalid ranking csv: err=%v rows=%d", err, len(rankRows))
	}
	rankJSON := call(router, http.MethodGet, "/api/public/v1/rankings/hot/export?format=json", "")
	if rankJSON.Code != http.StatusOK {
		t.Fatalf("ranking json status = %d", rankJSON.Code)
	}

	// Public archive/explore export (CSV + JSON).
	archCSV := call(router, http.MethodGet, "/api/public/v1/archive/export?format=csv", "")
	if archCSV.Code != http.StatusOK {
		t.Fatalf("archive csv status = %d, body = %s", archCSV.Code, archCSV.Body.String())
	}
	archRows, err := csv.NewReader(bytes.NewReader(bytes.TrimPrefix(archCSV.Body.Bytes(), utf8BOM))).ReadAll()
	if err != nil || len(archRows) < 2 {
		t.Fatalf("invalid archive csv: err=%v rows=%d", err, len(archRows))
	}
	archJSON := call(router, http.MethodGet, "/api/public/v1/archive/export?format=json", "")
	if archJSON.Code != http.StatusOK {
		t.Fatalf("archive json status = %d", archJSON.Code)
	}

	// Invalid format returns 400.
	bad := call(router, http.MethodGet, "/api/public/v1/topics/bbbb2222/export?format=xml", "")
	if bad.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 on unsupported format, got %d", bad.Code)
	}
}
