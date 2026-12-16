package publication

import (
	"bytes"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
)

// utf8BOM is prepended to CSV exports so Microsoft Excel opens Vietnamese text with UTF-8 encoding.
var utf8BOM = []byte{0xEF, 0xBB, 0xBF}

const maxArchiveExportPages = 20

// adminExportTopics serves GET /api/v1/admin/publication/export/topics?view=all|live|pending|hidden&format=csv|json.
func (h *Handler) adminExportTopics(c *gin.Context) {
	format := strings.ToLower(strings.TrimSpace(c.DefaultQuery("format", "csv")))
	if format != "csv" && format != "json" {
		invalidQuery(c, "format must be csv or json.")
		return
	}
	view := strings.ToLower(strings.TrimSpace(c.DefaultQuery("view", "all")))
	var rows []AdminTopicRow
	var err error
	if view == "all" {
		seen := map[string]bool{}
		for _, v := range []AdminView{ViewLive, ViewPending, ViewHidden} {
			part, loadErr := h.api.AdminTopics(c.Request.Context(), v)
			if loadErr != nil {
				h.fail(c, loadErr)
				return
			}
			for _, row := range part {
				if !seen[row.ID] {
					seen[row.ID] = true
					rows = append(rows, row)
				}
			}
		}
	} else {
		rows, err = h.api.AdminTopics(c.Request.Context(), AdminView(view))
		if err != nil {
			h.fail(c, err)
			return
		}
	}
	if rows == nil {
		rows = []AdminTopicRow{}
	}
	stamp := time.Now().In(vietnam).Format("20060102-1504")
	filename := fmt.Sprintf("trendgi-topics-%s-%s.%s", view, stamp, format)
	c.Header("Cache-Control", "no-store")
	c.Header("Content-Disposition", fmt.Sprintf(`attachment; filename="%s"`, filename))
	if format == "json" {
		body, encErr := json.MarshalIndent(map[string]any{
			"exported_at": time.Now().UTC().Format(time.RFC3339),
			"view":        view,
			"count":       len(rows),
			"topics":      rows,
		}, "", "  ")
		if encErr != nil {
			h.fail(c, encErr)
			return
		}
		c.Data(http.StatusOK, "application/json; charset=utf-8", body)
		return
	}
	data, csvErr := encodeAdminTopicsCSV(rows)
	if csvErr != nil {
		h.fail(c, csvErr)
		return
	}
	c.Data(http.StatusOK, "text/csv; charset=utf-8", data)
}

// publicExportRanking serves GET /api/public/v1/rankings/hot/export?source=&domain=&format=csv|json.
func (h *Handler) publicExportRanking(c *gin.Context) {
	format := strings.ToLower(strings.TrimSpace(c.DefaultQuery("format", "csv")))
	if format != "csv" && format != "json" {
		invalidQuery(c, "format must be csv or json.")
		return
	}
	source, domain := c.Query("source"), c.Query("domain")
	if (source != "" && !codePattern.MatchString(source)) || (domain != "" && !codePattern.MatchString(domain)) {
		invalidQuery(c, "source and domain must be plain codes.")
		return
	}
	ranking, err := h.api.HotRanking(c.Request.Context(), source, domain)
	if err != nil {
		h.fail(c, err)
		return
	}
	entries := ranking.Entries
	if entries == nil {
		entries = []PublicTopicCard{}
	}
	stamp := time.Now().In(vietnam).Format("20060102-1504")
	scope := "all"
	if domain != "" {
		scope = strings.ToLower(domain)
	}
	filename := fmt.Sprintf("trendgi-ranking-%s-%s.%s", scope, stamp, format)
	c.Header("Cache-Control", "no-store")
	c.Header("Content-Disposition", fmt.Sprintf(`attachment; filename="%s"`, filename))
	if format == "json" {
		body, encErr := json.MarshalIndent(map[string]any{
			"exported_at":  time.Now().UTC().Format(time.RFC3339),
			"kind":         "hot_ranking",
			"evaluated_at": ranking.EvaluatedAt,
			"domain":       domain,
			"count":        len(entries),
			"entries":      entries,
		}, "", "  ")
		if encErr != nil {
			h.fail(c, encErr)
			return
		}
		c.Data(http.StatusOK, "application/json; charset=utf-8", body)
		return
	}
	data, csvErr := encodePublicCardsCSV(entries)
	if csvErr != nil {
		h.fail(c, csvErr)
		return
	}
	c.Data(http.StatusOK, "text/csv; charset=utf-8", data)
}

// publicExportArchive serves GET /api/public/v1/archive/export?month=&q=&domain=&status=&sentiment=&risk=&sort=&format=csv|json.
func (h *Handler) publicExportArchive(c *gin.Context) {
	format := strings.ToLower(strings.TrimSpace(c.DefaultQuery("format", "csv")))
	if format != "csv" && format != "json" {
		invalidQuery(c, "format must be csv or json.")
		return
	}
	month := c.Query("month")
	if month != "" && !monthPattern.MatchString(month) {
		invalidQuery(c, "month must be YYYY-MM.")
		return
	}
	domain := c.Query("domain")
	status := c.Query("status")
	sentiment := c.Query("sentiment")
	risk := c.Query("risk")
	sortBy := c.Query("sort")
	query := strings.TrimSpace(c.Query("q"))
	if len([]rune(query)) > 100 {
		invalidQuery(c, "q must be at most 100 characters.")
		return
	}
	if (domain != "" && !codePattern.MatchString(domain)) || !validArchiveStatuses[status] ||
		!validArchiveSentiments[sentiment] || !validArchiveRisks[risk] || !validArchiveSorts[sortBy] {
		invalidQuery(c, "invalid archive filter parameter.")
		return
	}
	filter := ArchiveFilter{
		Month:     month,
		Query:     query,
		Domain:    domain,
		Status:    status,
		Sentiment: sentiment,
		Risk:      risk,
		Sort:      sortBy,
	}
	entries := make([]PublicTopicCard, 0)
	for page := 1; page <= maxArchiveExportPages; page++ {
		res, err := h.api.Archive(c.Request.Context(), filter, page)
		if err != nil {
			h.fail(c, err)
			return
		}
		entries = append(entries, res.Entries...)
		if len(res.Entries) == 0 || page >= res.Pages {
			break
		}
	}
	stamp := time.Now().In(vietnam).Format("20060102-1504")
	filename := fmt.Sprintf("trendgi-explore-%s.%s", stamp, format)
	c.Header("Cache-Control", "no-store")
	c.Header("Content-Disposition", fmt.Sprintf(`attachment; filename="%s"`, filename))
	if format == "json" {
		body, encErr := json.MarshalIndent(map[string]any{
			"exported_at": time.Now().UTC().Format(time.RFC3339),
			"kind":        "archive",
			"filter":      filter,
			"count":       len(entries),
			"entries":     entries,
		}, "", "  ")
		if encErr != nil {
			h.fail(c, encErr)
			return
		}
		c.Data(http.StatusOK, "application/json; charset=utf-8", body)
		return
	}
	data, csvErr := encodePublicCardsCSV(entries)
	if csvErr != nil {
		h.fail(c, csvErr)
		return
	}
	c.Data(http.StatusOK, "text/csv; charset=utf-8", data)
}

// publicExportTopic serves GET /api/public/v1/topics/:shortId/export?format=csv|json|md using only allowlisted PublicTopic fields.
func (h *Handler) publicExportTopic(c *gin.Context) {
	format := strings.ToLower(strings.TrimSpace(c.DefaultQuery("format", "json")))
	if format != "csv" && format != "json" && format != "md" {
		invalidQuery(c, "format must be csv, json, or md.")
		return
	}
	topic, err := h.api.Topic(c.Request.Context(), c.Param("shortId"))
	if err != nil {
		h.fail(c, err)
		return
	}
	safeSlug := topic.Slug
	if safeSlug == "" {
		safeSlug = topic.ShortID
	}
	filename := fmt.Sprintf("trendgi-%s.%s", safeSlug, format)
	c.Header("Cache-Control", "no-store")
	c.Header("Content-Disposition", fmt.Sprintf(`attachment; filename="%s"`, filename))
	switch format {
	case "json":
		body, encErr := json.MarshalIndent(topic, "", "  ")
		if encErr != nil {
			h.fail(c, encErr)
			return
		}
		c.Data(http.StatusOK, "application/json; charset=utf-8", body)
	case "md":
		c.Data(http.StatusOK, "text/markdown; charset=utf-8", encodePublicTopicMarkdown(topic))
	default:
		data, csvErr := encodePublicTopicCSV(topic)
		if csvErr != nil {
			h.fail(c, csvErr)
			return
		}
		c.Data(http.StatusOK, "text/csv; charset=utf-8", data)
	}
}

// encodeAdminTopicsCSV serializes admin topic rows into a UTF-8 BOM CSV spreadsheet.
func encodeAdminTopicsCSV(rows []AdminTopicRow) ([]byte, error) {
	var buf bytes.Buffer
	buf.Write(utf8BOM)
	w := csv.NewWriter(&buf)
	header := []string{
		"id", "short_id", "name", "domain", "category", "placement", "pinned", "rank",
		"trend_status", "wave", "risk", "items", "news", "youtube", "tiktok", "facebook", "threads",
		"last_seen_at", "development", "summary",
	}
	if err := w.Write(header); err != nil {
		return nil, err
	}
	for _, r := range rows {
		trendStatus, wave, risk := "", "", ""
		if r.Trend != nil {
			trendStatus = r.Trend.Status
			wave = strconv.FormatInt(r.Trend.Wave, 10)
		}
		if r.OpenTrend != nil {
			if trendStatus == "" {
				trendStatus = r.OpenTrend.Status
			}
			risk = derefStr(r.OpenTrend.Risk)
		}
		rank := ""
		if r.Rank != nil {
			rank = strconv.Itoa(*r.Rank)
		}
		pinned := "false"
		if r.Publication != nil && r.Publication.Pinned {
			pinned = "true"
		}
		record := []string{
			r.ID,
			r.ShortID,
			r.Name,
			derefStr(r.Domain),
			r.Category,
			string(r.Decision.Placement),
			pinned,
			rank,
			trendStatus,
			wave,
			risk,
			strconv.FormatInt(r.Items, 10),
			strconv.FormatInt(r.Sources["news"], 10),
			strconv.FormatInt(r.Sources["youtube"], 10),
			strconv.FormatInt(r.Sources["tiktok"], 10),
			strconv.FormatInt(r.Sources["facebook"], 10),
			strconv.FormatInt(r.Sources["threads"], 10),
			r.LastSeenAt,
			derefStr(r.Development),
			derefStr(r.Summary),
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

// encodePublicCardsCSV serializes public ranking or archive cards into a flat UTF-8 BOM CSV spreadsheet.
func encodePublicCardsCSV(entries []PublicTopicCard) ([]byte, error) {
	var buf bytes.Buffer
	buf.Write(utf8BOM)
	w := csv.NewWriter(&buf)
	header := []string{
		"rank", "short_id", "name", "domain", "status", "wave", "sentiment", "risk", "score",
		"items_24h", "total_posts", "interactions", "views",
		"news", "youtube", "tiktok", "facebook", "threads",
		"last_seen_at", "development", "summary",
	}
	if err := w.Write(header); err != nil {
		return nil, err
	}
	for idx, e := range entries {
		rank := strconv.Itoa(idx + 1)
		if e.Rank != nil {
			rank = strconv.Itoa(*e.Rank)
		}
		status, wave := "ENDED", ""
		if e.Trend != nil {
			status = e.Trend.Status
			wave = strconv.FormatInt(e.Trend.Wave, 10)
		}
		interactions, views := "", ""
		if e.Engagement != nil && e.Engagement.PostsWithMetrics > 0 {
			interactions = formatInt64Ptr(e.Engagement.InteractionsTotal)
			views = formatInt64Ptr(e.Engagement.ViewsTotal)
		}
		record := []string{
			rank,
			e.ShortID,
			e.Name,
			derefStr(e.Domain),
			status,
			wave,
			derefStr(e.Sentiment),
			derefStr(e.Risk),
			formatFloatPtr(e.Score, 1),
			formatInt64Ptr(e.Items24h),
			strconv.FormatInt(e.Items, 10),
			interactions,
			views,
			strconv.FormatInt(e.Sources["news"], 10),
			strconv.FormatInt(e.Sources["youtube"], 10),
			strconv.FormatInt(e.Sources["tiktok"], 10),
			strconv.FormatInt(e.Sources["facebook"], 10),
			strconv.FormatInt(e.Sources["threads"], 10),
			e.LastSeenAt,
			derefStr(e.Development),
			derefStr(e.Summary),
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

// encodePublicTopicCSV serializes one public trend report (overview, engagement, sources, guidance,
// story events, lifecycle, and evidence) into a UTF-8 BOM CSV file.
func encodePublicTopicCSV(topic PublicTopic) ([]byte, error) {
	var buf bytes.Buffer
	buf.Write(utf8BOM)
	w := csv.NewWriter(&buf)
	if err := w.Write([]string{"section", "time_or_key", "status_or_source", "value_or_title", "detail_or_url"}); err != nil {
		return nil, err
	}
	trendStatus, wave := "", ""
	if topic.Trend != nil {
		trendStatus = topic.Trend.Status
		wave = strconv.FormatInt(topic.Trend.Wave, 10)
	}
	overview := [][]string{
		{"overview", "name", trendStatus, topic.Name, derefStr(topic.Development)},
		{"overview", "summary", derefStr(topic.Domain), derefStr(topic.Summary), ""},
		{"overview", "metrics", derefStr(topic.Sentiment), fmt.Sprintf("items=%d, items_24h=%s, score=%s, risk=%s, wave=%s", topic.Items, formatInt64Ptr(topic.Items24h), formatFloatPtr(topic.Score, 1), derefStr(topic.Risk), wave), topic.LastSeenAt},
		{"overview", "sources", "", fmt.Sprintf("news=%d, youtube=%d, tiktok=%d, facebook=%d, threads=%d", topic.Sources["news"], topic.Sources["youtube"], topic.Sources["tiktok"], topic.Sources["facebook"], topic.Sources["threads"]), ""},
	}
	if topic.Engagement != nil && topic.Engagement.PostsWithMetrics > 0 {
		overview = append(overview, []string{
			"overview", "engagement", "",
			fmt.Sprintf("interactions=%s, views=%s, posts_with_metrics=%d/%d", formatInt64Ptr(topic.Engagement.InteractionsTotal), formatInt64Ptr(topic.Engagement.ViewsTotal), topic.Engagement.PostsWithMetrics, topic.Engagement.PostsTotal),
			"",
		})
	}
	if topic.SentimentBreakdown != nil {
		sb := topic.SentimentBreakdown
		overview = append(overview, []string{
			"overview", "sentiment_breakdown", derefStr(topic.Sentiment),
			fmt.Sprintf("positive=%.1f%%, neutral=%.1f%%, negative=%.1f%%", sb.Positive*100, sb.Neutral*100, sb.Negative*100),
			"",
		})
	}
	if len(topic.Keywords) > 0 {
		overview = append(overview, []string{"overview", "keywords", "", strings.Join(topic.Keywords, ", "), ""})
	}
	if len(topic.Entities) > 0 {
		overview = append(overview, []string{"overview", "entities", "", strings.Join(topic.Entities, ", "), ""})
	}
	for _, row := range overview {
		if err := w.Write(row); err != nil {
			return nil, err
		}
	}
	if topic.Guidance != nil {
		for _, pair := range []struct {
			label string
			aud   *PublicAudienceGuidance
		}{
			{"marketing", topic.Guidance.Marketing},
			{"social_management", topic.Guidance.SocialManagement},
		} {
			if pair.aud == nil {
				continue
			}
			if err := w.Write([]string{
				"guidance", pair.label, derefStr(pair.aud.Stance),
				derefStr(pair.aud.Rationale),
				strings.Join(pair.aud.Actions, " | "),
			}); err != nil {
				return nil, err
			}
		}
	}
	for _, ev := range topic.StoryEvents {
		date := derefStr(ev.Date)
		flag := "minor"
		if ev.Major {
			flag = "major"
		}
		if err := w.Write([]string{"story_event", date, flag, ev.Text, ev.FirstSeenAt}); err != nil {
			return nil, err
		}
	}
	for _, pt := range topic.Lifecycle {
		share := ""
		if pt.SmoothedShare24h != nil {
			share = fmt.Sprintf("%.4f", *pt.SmoothedShare24h)
		} else if pt.Share24h != nil {
			share = fmt.Sprintf("%.4f", *pt.Share24h)
		}
		raw := ""
		if pt.Share24h != nil {
			raw = fmt.Sprintf("raw=%.4f", *pt.Share24h)
		}
		if err := w.Write([]string{"lifecycle", pt.At, pt.Status, share, raw}); err != nil {
			return nil, err
		}
	}
	for _, ev := range topic.Evidence {
		detail := ev.URL
		if ev.Channel != "" || ev.Interactions != nil {
			meta := make([]string, 0, 2)
			if ev.Channel != "" {
				meta = append(meta, "channel="+ev.Channel)
			}
			if ev.Interactions != nil {
				meta = append(meta, "interactions="+strconv.FormatInt(*ev.Interactions, 10))
			}
			detail = fmt.Sprintf("%s (%s)", ev.URL, strings.Join(meta, ", "))
		}
		if err := w.Write([]string{"evidence", derefStr(ev.PublishedAt), ev.Source, derefStr(ev.Title), detail}); err != nil {
			return nil, err
		}
	}
	w.Flush()
	if err := w.Error(); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}

// encodePublicTopicMarkdown renders one public trend into a clean, portable Markdown report.
func encodePublicTopicMarkdown(topic PublicTopic) []byte {
	var b strings.Builder
	fmt.Fprintf(&b, "# %s\n\n", topic.Name)
	status := "ENDED"
	wave := int64(1)
	if topic.Trend != nil {
		status = topic.Trend.Status
		if topic.Trend.Wave > 1 {
			wave = topic.Trend.Wave
		}
	}
	fmt.Fprintf(&b, "- **Trạng thái**: `%s` (Đợt %d)\n", status, wave)
	if topic.Domain != nil && *topic.Domain != "" {
		fmt.Fprintf(&b, "- **Lĩnh vực**: `%s`\n", *topic.Domain)
	}
	if topic.Sentiment != nil && *topic.Sentiment != "" {
		if topic.SentimentBreakdown != nil {
			sb := topic.SentimentBreakdown
			fmt.Fprintf(&b, "- **Sắc thái**: `%s` (Tích cực %.0f%% · Trung lập %.0f%% · Tiêu cực %.0f%%)\n", *topic.Sentiment, sb.Positive*100, sb.Neutral*100, sb.Negative*100)
		} else {
			fmt.Fprintf(&b, "- **Sắc thái**: `%s`\n", *topic.Sentiment)
		}
	}
	if topic.Risk != nil && *topic.Risk != "" {
		fmt.Fprintf(&b, "- **Mức độ rủi ro**: `%s`\n", *topic.Risk)
	}
	if topic.Score != nil {
		fmt.Fprintf(&b, "- **Điểm xu hướng**: %.1f/100\n", *topic.Score)
	}
	fmt.Fprintf(&b, "- **Bài viết**: %d tổng", topic.Items)
	if topic.Items24h != nil {
		fmt.Fprintf(&b, " (%d trong 24h)", *topic.Items24h)
	}
	b.WriteString("\n")
	if topic.Engagement != nil && topic.Engagement.PostsWithMetrics > 0 {
		fmt.Fprintf(&b, "- **Tương tác**: %s", formatInt64Ptr(topic.Engagement.InteractionsTotal))
		if topic.Engagement.ViewsTotal != nil {
			fmt.Fprintf(&b, " · **Lượt xem**: %d", *topic.Engagement.ViewsTotal)
		}
		b.WriteString("\n")
	}
	fmt.Fprintf(&b, "- **Ghi nhận từ**: %s · **Cập nhật**: %s\n\n", topic.CreatedAt, topic.LastSeenAt)

	if topic.Development != nil && strings.TrimSpace(*topic.Development) != "" {
		fmt.Fprintf(&b, "## Diễn biến mới nhất\n\n%s\n\n", strings.TrimSpace(*topic.Development))
	}
	if topic.Summary != nil && strings.TrimSpace(*topic.Summary) != "" {
		fmt.Fprintf(&b, "## Tóm tắt\n\n%s\n\n", strings.TrimSpace(*topic.Summary))
	}

	b.WriteString("## Phân bổ theo nền tảng\n\n")
	b.WriteString("| Nền tảng | Số bài viết |\n|---|---:|\n")
	for _, src := range []struct{ key, label string }{
		{"news", "Báo chí"}, {"youtube", "YouTube"}, {"tiktok", "TikTok"}, {"facebook", "Facebook"}, {"threads", "Threads"},
	} {
		fmt.Fprintf(&b, "| %s | %d |\n", src.label, topic.Sources[src.key])
	}
	b.WriteString("\n")

	if len(topic.Keywords) > 0 || len(topic.Entities) > 0 {
		b.WriteString("## Từ khóa & Thực thể\n\n")
		if len(topic.Keywords) > 0 {
			fmt.Fprintf(&b, "- **Từ khóa**: %s\n", strings.Join(topic.Keywords, ", "))
		}
		if len(topic.Entities) > 0 {
			fmt.Fprintf(&b, "- **Thực thể**: %s\n", strings.Join(topic.Entities, ", "))
		}
		b.WriteString("\n")
	}

	if len(topic.StoryEvents) > 0 {
		b.WriteString("## Dòng thời gian diễn biến\n\n")
		for _, ev := range topic.StoryEvents {
			dateStr := derefStr(ev.Date)
			if dateStr == "" {
				dateStr = ev.FirstSeenAt
			}
			prefix := ""
			if ev.Major {
				prefix = "**[Nổi bật]** "
			}
			fmt.Fprintf(&b, "- `%s`: %s%s\n", dateStr, prefix, ev.Text)
		}
		b.WriteString("\n")
	}

	if topic.Guidance != nil && (topic.Guidance.Marketing != nil || topic.Guidance.SocialManagement != nil) {
		b.WriteString("## Gợi ý hành động\n\n")
		for _, pair := range []struct {
			title string
			aud   *PublicAudienceGuidance
		}{
			{"Marketing", topic.Guidance.Marketing},
			{"Quản trị cộng đồng (Social Management)", topic.Guidance.SocialManagement},
		} {
			if pair.aud == nil {
				continue
			}
			fmt.Fprintf(&b, "### %s", pair.title)
			if pair.aud.Stance != nil && *pair.aud.Stance != "" {
				fmt.Fprintf(&b, " — `%s`", *pair.aud.Stance)
			}
			b.WriteString("\n\n")
			if pair.aud.Rationale != nil && strings.TrimSpace(*pair.aud.Rationale) != "" {
				fmt.Fprintf(&b, "%s\n\n", strings.TrimSpace(*pair.aud.Rationale))
			}
			for _, act := range pair.aud.Actions {
				fmt.Fprintf(&b, "- %s\n", act)
			}
			b.WriteString("\n")
		}
	}

	if len(topic.Evidence) > 0 {
		b.WriteString("## Bài viết tiêu biểu\n\n")
		for _, ev := range topic.Evidence {
			title := derefStr(ev.Title)
			if title == "" {
				title = ev.URL
			}
			meta := make([]string, 0, 3)
			meta = append(meta, ev.Source)
			if ev.Channel != "" {
				meta = append(meta, ev.Channel)
			}
			if ev.Interactions != nil {
				meta = append(meta, fmt.Sprintf("%d tương tác", *ev.Interactions))
			}
			fmt.Fprintf(&b, "- [%s](%s) *(%s)*\n", title, ev.URL, strings.Join(meta, " · "))
		}
		b.WriteString("\n")
	}

	if len(topic.Lifecycle) > 0 {
		b.WriteString("## Dữ liệu vòng đời\n\n")
		b.WriteString("| Thời điểm | Trạng thái | Tỷ trọng mượt 24h | Tỷ trọng gốc 24h |\n|---|---|---:|---:|\n")
		for _, pt := range topic.Lifecycle {
			sm := "—"
			if pt.SmoothedShare24h != nil {
				sm = fmt.Sprintf("%.2f%%", *pt.SmoothedShare24h*100)
			}
			raw := "—"
			if pt.Share24h != nil {
				raw = fmt.Sprintf("%.2f%%", *pt.Share24h*100)
			}
			fmt.Fprintf(&b, "| %s | %s | %s | %s |\n", pt.At, pt.Status, sm, raw)
		}
		b.WriteString("\n")
	}

	return []byte(b.String())
}

// derefStr returns the string value of a nullable pointer or empty string.
func derefStr(s *string) string {
	if s == nil {
		return ""
	}
	return *s
}

func formatInt64Ptr(v *int64) string {
	if v == nil {
		return ""
	}
	return strconv.FormatInt(*v, 10)
}

func formatFloatPtr(v *float64, prec int) string {
	if v == nil {
		return ""
	}
	return strconv.FormatFloat(*v, 'f', prec, 64)
}
