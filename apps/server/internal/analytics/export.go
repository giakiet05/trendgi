package analytics

import (
	"bytes"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
)

// utf8BOM prefixes CSV downloads so Excel detects UTF-8 Vietnamese text automatically.
var utf8BOM = []byte{0xEF, 0xBB, 0xBF}

const (
	exportPageSize = 100
	exportMaxPages = 20
)

var vietnamTZ = time.FixedZone("ICT", 7*3600)

// ExportList streams filtered topics or trends as a downloadable CSV or JSON file,
// reusing the exact same filter validation and MongoDB query pipeline as List.
func (h *Handler) ExportList(collection string) gin.HandlerFunc {
	return func(c *gin.Context) {
		format := strings.ToLower(strings.TrimSpace(c.DefaultQuery("format", "csv")))
		if format != "csv" && format != "json" {
			httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeValidationFailed, "format must be csv or json.", nil)
			return
		}
		filtered := cloneQueryWithout(c.Request.URL.Query(), "format", "page[number]", "page[size]")
		q, err := ParseListQuery(filtered, collection)
		if err != nil {
			httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeValidationFailed, err.Error(), nil)
			return
		}
		if q.Namespace != "" && !h.canReadNamespace(c) {
			httpserver.WriteError(c, http.StatusForbidden, httpserver.ErrorCodeDevModeRequired, "Backtest series can only be viewed when backtests are enabled for signed-in users.", nil)
			return
		}
		if h.reads == nil {
			httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "Analytics reader is unavailable.", nil)
			return
		}

		q.Size = exportPageSize
		q.NoSparkline = true
		items := make([]ListItem, 0)
		for page := int64(1); page <= exportMaxPages; page++ {
			q.Number = page
			result, listErr := h.reads.List(c.Request.Context(), collection, q)
			if listErr != nil {
				h.queryError(c, listErr)
				return
			}
			items = append(items, result.Items...)
			if len(result.Items) == 0 || int64(len(items)) >= result.Page.TotalItems || page >= result.Page.TotalPages {
				break
			}
		}

		stamp := time.Now().In(vietnamTZ).Format("20060102-1504")
		filename := fmt.Sprintf("trendgi-%s-%s.%s", collection, stamp, format)
		c.Header("Cache-Control", "no-store")
		c.Header("Content-Disposition", fmt.Sprintf(`attachment; filename="%s"`, filename))

		if format == "json" {
			body, encErr := json.MarshalIndent(map[string]any{
				"exported_at": time.Now().UTC().Format(time.RFC3339),
				"collection":  collection,
				"namespace":   q.Namespace,
				"count":       len(items),
				"items":       items,
			}, "", "  ")
			if encErr != nil {
				h.logger.ErrorContext(c.Request.Context(), "encode analytics export json failed", "request_id", httpserver.RequestIDFromContext(c), "error", encErr)
				httpserver.WriteError(c, http.StatusInternalServerError, httpserver.ErrorCodeInternalServerError, "The server could not complete the request.", nil)
				return
			}
			c.Data(http.StatusOK, "application/json; charset=utf-8", body)
			return
		}

		var (
			csvData []byte
			csvErr  error
		)
		if collection == "topics" {
			csvData, csvErr = encodeTopicsExportCSV(items)
		} else {
			csvData, csvErr = encodeTrendsExportCSV(items)
		}
		if csvErr != nil {
			h.logger.ErrorContext(c.Request.Context(), "encode analytics export csv failed", "request_id", httpserver.RequestIDFromContext(c), "error", csvErr)
			httpserver.WriteError(c, http.StatusInternalServerError, httpserver.ErrorCodeInternalServerError, "The server could not complete the request.", nil)
			return
		}
		c.Data(http.StatusOK, "text/csv; charset=utf-8", csvData)
	}
}

// cloneQueryWithout copies URL query parameters while omitting specified keys.
func cloneQueryWithout(src url.Values, omit ...string) url.Values {
	skip := make(map[string]bool, len(omit))
	for _, k := range omit {
		skip[k] = true
	}
	dst := make(url.Values, len(src))
	for k, vals := range src {
		if skip[k] {
			continue
		}
		copied := make([]string, len(vals))
		copy(copied, vals)
		dst[k] = copied
	}
	return dst
}

// encodeTrendsExportCSV serializes filtered admin trend rows into a UTF-8 BOM CSV spreadsheet.
func encodeTrendsExportCSV(items []ListItem) ([]byte, error) {
	var buf bytes.Buffer
	buf.Write(utf8BOM)
	w := csv.NewWriter(&buf)
	header := []string{
		"id", "topic_id", "name", "domain", "status", "wave", "on_story", "score",
		"label", "label_note", "items_24h", "total_posts", "interactions", "views",
		"news", "youtube", "tiktok", "facebook", "threads", "updated_at",
	}
	if err := w.Write(header); err != nil {
		return nil, err
	}
	for _, it := range items {
		wave := it.Wave
		if wave < 1 {
			wave = 1
		}
		labelVal, labelNote := "", ""
		if it.Label != nil {
			labelVal = it.Label.Value
			labelNote = it.Label.Note
		}
		interactions, views := "", ""
		if it.Engagement != nil {
			interactions = formatOptionalInt64(it.Engagement.Interactions)
			views = formatOptionalInt64(it.Engagement.Views)
		}
		record := []string{
			it.ID,
			it.TopicID,
			it.Name,
			formatOptionalString(it.Domain),
			it.Status,
			strconv.FormatInt(wave, 10),
			formatOptionalString(it.OnStory),
			formatOptionalFloat(it.Score, 1),
			labelVal,
			labelNote,
			formatOptionalInt64(it.Items24h),
			formatOptionalInt64(it.Size),
			interactions,
			views,
			strconv.FormatInt(it.Sources["news"], 10),
			strconv.FormatInt(it.Sources["youtube"], 10),
			strconv.FormatInt(it.Sources["tiktok"], 10),
			strconv.FormatInt(it.Sources["facebook"], 10),
			strconv.FormatInt(it.Sources["threads"], 10),
			formatExportTime(it.Updated),
		}
		if err := w.Write(record); err != nil {
			return nil, err
		}
	}
	w.Flush()
	if err := w.Error(); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}

// encodeTopicsExportCSV serializes filtered admin topic rows into a UTF-8 BOM CSV spreadsheet.
func encodeTopicsExportCSV(items []ListItem) ([]byte, error) {
	var buf bytes.Buffer
	buf.Write(utf8BOM)
	w := csv.NewWriter(&buf)
	header := []string{
		"id", "name", "category", "domain", "quality", "flagged", "noise_reason",
		"hidden_reason", "reviewed", "open_trend_id", "trend_status", "size",
		"news", "youtube", "tiktok", "facebook", "threads", "keywords", "updated_at",
	}
	if err := w.Write(header); err != nil {
		return nil, err
	}
	for _, it := range items {
		flagged := ""
		if it.Flagged != nil {
			flagged = strconv.FormatBool(*it.Flagged)
		}
		hiddenReason := ""
		if it.Hidden != nil {
			hiddenReason = it.Hidden.Reason
		}
		terms := make([]string, 0, len(it.Keywords))
		for _, kw := range it.Keywords {
			if t := strings.TrimSpace(kw.Term); t != "" {
				terms = append(terms, t)
			}
		}
		record := []string{
			it.ID,
			it.Name,
			it.Category,
			formatOptionalString(it.Domain),
			formatOptionalString(it.Quality),
			flagged,
			formatOptionalString(it.NoiseReason),
			hiddenReason,
			strconv.FormatBool(it.Reviewed),
			it.OpenTrendID,
			it.Status,
			formatOptionalInt64(it.Size),
			strconv.FormatInt(it.Sources["news"], 10),
			strconv.FormatInt(it.Sources["youtube"], 10),
			strconv.FormatInt(it.Sources["tiktok"], 10),
			strconv.FormatInt(it.Sources["facebook"], 10),
			strconv.FormatInt(it.Sources["threads"], 10),
			strings.Join(terms, "; "),
			formatExportTime(it.Updated),
		}
		if err := w.Write(record); err != nil {
			return nil, err
		}
	}
	w.Flush()
	if err := w.Error(); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}

func formatOptionalString(v *string) string {
	if v == nil {
		return ""
	}
	return *v
}

func formatOptionalInt64(v *int64) string {
	if v == nil {
		return ""
	}
	return strconv.FormatInt(*v, 10)
}

func formatOptionalFloat(v *float64, prec int) string {
	if v == nil {
		return ""
	}
	return strconv.FormatFloat(*v, 'f', prec, 64)
}

func formatExportTime(t time.Time) string {
	if t.IsZero() {
		return ""
	}
	return t.UTC().Format(time.RFC3339)
}
