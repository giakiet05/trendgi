package notify

import (
	"fmt"
	"math"
	"strings"
	"time"
)

const (
	brandPrefix       = "[TrendGi]"
	displayTimeFormat = "2006-01-02 15:04 MST"
)

// defaultDisplayLocation formats operational timestamps in UTC+7 by default so digests match the dashboard.
var defaultDisplayLocation = time.FixedZone("UTC+7", 7*60*60)

// FormatTestMessage builds the verification message for POST `/api/v1/admin/notifications/test`.
func FormatTestMessage(envMode, publicURL string, sentAt time.Time) Message {
	if envMode == "" {
		envMode = "dev"
	}
	var b strings.Builder
	b.WriteString("This is a test notification from TrendGi.\n")
	fmt.Fprintf(&b, "Environment: %s\n", envMode)
	fmt.Fprintf(&b, "Sent at: %s\n", formatTime(sentAt, defaultDisplayLocation))
	if link := dashboardURL(publicURL, "/admin/system/notifications"); link != "" {
		fmt.Fprintf(&b, "Settings: %s\n", link)
	}
	return Message{
		Subject: fmt.Sprintf("%s Test notification (%s)", brandPrefix, envMode),
		Body:    strings.TrimSpace(b.String()),
	}
}

// FormatAutoApproveMessage builds one grouped summary for all keywords auto-approved in a single run.
func FormatAutoApproveMessage(summary AutoApproveSummary, publicURL string) Message {
	count := len(summary.Approved)
	subject := fmt.Sprintf("%s Auto-approved %d keyword(s)", brandPrefix, count)
	var b strings.Builder
	fmt.Fprintf(&b, "Run ID: %s\n", summary.RunID)
	fmt.Fprintf(&b, "Time: %s\n", formatTime(summary.OccurredAt, defaultDisplayLocation))
	fmt.Fprintf(&b, "Auto-approved: %d | Remaining pending: %d\n\n", count, summary.PendingRemain)
	for i, item := range summary.Approved {
		topicLabel := strings.TrimSpace(item.TopicName)
		if topicLabel == "" {
			topicLabel = item.TopicID
		}
		fmt.Fprintf(&b, "%d. %q (score %d, TTL %dh)\n", i+1, item.Query, item.Score, item.TTLHours)
		fmt.Fprintf(&b, "   Topic: %s | Sources: %s\n", topicLabel, strings.Join(item.Sources, ", "))
		if reason := strings.TrimSpace(item.Reason); reason != "" {
			fmt.Fprintf(&b, "   Reason: %s\n", truncateRunes(reason, 220))
		}
		if link := dashboardURL(publicURL, "/admin/topics/"+item.TopicID); link != "" && item.TopicID != "" {
			fmt.Fprintf(&b, "   Link: %s\n", link)
		}
	}
	if link := dashboardURL(publicURL, "/admin/keyword-proposals"); link != "" {
		fmt.Fprintf(&b, "\nReview proposals: %s", link)
	}
	return Message{Subject: subject, Body: strings.TrimSpace(b.String())}
}

// FormatDigestMessage builds the scheduled operational status summary.
func FormatDigestMessage(summary DigestSummary, timezone, publicURL string) Message {
	loc := loadLocationOrDefault(timezone)
	day := summary.GeneratedAt.In(loc).Format("2006-01-02")
	subject := fmt.Sprintf("%s Status digest - %s", brandPrefix, day)

	var b strings.Builder
	fmt.Fprintf(&b, "Generated at: %s\n\n", formatTime(summary.GeneratedAt, loc))

	b.WriteString("Scrapers (last 24h)\n")
	fmt.Fprintf(&b, "- Total posts: %s%s\n", formatInt(summary.PostsLast24h), formatDelta(summary.PostsLast24h, summary.PostsPrev24h))
	if len(summary.Scrapers) == 0 {
		b.WriteString("- No scraper activity recorded\n")
	} else {
		for _, sc := range summary.Scrapers {
			b.WriteString("- " + formatScraperLine(sc) + "\n")
		}
	}
	b.WriteString("\n")

	b.WriteString("Processing\n")
	if summary.LatestRunID == "" {
		b.WriteString("- Latest run: none recorded\n")
	} else {
		when := "unknown time"
		if summary.LatestRunAt != nil {
			when = formatTime(*summary.LatestRunAt, loc)
		}
		fmt.Fprintf(&b, "- Latest run: %s (%s, %s)\n", summary.LatestRunStatus, truncateRunes(summary.LatestRunID, 12), when)
	}
	fmt.Fprintf(&b, "- Active live topics: %d\n\n", summary.ActiveTopics)

	b.WriteString("Trends\n")
	fmt.Fprintf(&b, "- Open trends: %d (EMERGING: %d, RISING: %d, FALLING: %d)\n", summary.OpenTrends, summary.EmergingTrends, summary.RisingTrends, summary.FallingTrends)
	for i, trend := range summary.TopTrends {
		fmt.Fprintf(&b, "  %d. [%s, %s posts in 24h] %s\n", i+1, trend.Status, formatInt(trend.Posts24h), truncateRunes(trend.Title, 100))
	}
	b.WriteString("\n")

	b.WriteString("Keywords & Proposals\n")
	fmt.Fprintf(&b, "- Active keywords: %d (activated 24h: %d, archived 24h: %d)\n",
		summary.ActiveKeywords, summary.ActivatedKeywords24h, summary.ArchivedKeywords24h)
	fmt.Fprintf(&b, "- Pending live proposals: %d\n", summary.PendingProposals)

	if summary.LatestBackupStatus != "" {
		b.WriteString("\nBackup\n")
		if summary.LatestBackupAt != nil {
			fmt.Fprintf(&b, "- Latest: %s (%s)\n", summary.LatestBackupStatus, formatTime(*summary.LatestBackupAt, loc))
		} else {
			fmt.Fprintf(&b, "- Latest: %s\n", summary.LatestBackupStatus)
		}
	}

	if link := dashboardURL(publicURL, "/admin"); link != "" {
		fmt.Fprintf(&b, "\nDashboard: %s", link)
	}
	return Message{Subject: subject, Body: strings.TrimSpace(b.String())}
}

// FormatFailureAlertMessage builds an urgent operational alert for a failed pipeline, scraper or backup run.
func FormatFailureAlertMessage(alert FailureAlert, publicURL string) Message {
	label := strings.ToUpper(alert.Kind)
	if alert.Source != "" {
		label = fmt.Sprintf("%s (%s)", label, strings.ToUpper(alert.Source))
	}
	subject := fmt.Sprintf("%s ALERT: %s %s", brandPrefix, label, alert.Status)

	var b strings.Builder
	fmt.Fprintf(&b, "Component: %s\n", label)
	fmt.Fprintf(&b, "Status: %s\n", alert.Status)
	if alert.RunID != "" {
		fmt.Fprintf(&b, "Run ID: %s\n", alert.RunID)
	}
	if alert.FailedStep != "" {
		fmt.Fprintf(&b, "Failed step: %s\n", alert.FailedStep)
	}
	if alert.ErrorCode != "" {
		fmt.Fprintf(&b, "Error code: %s\n", alert.ErrorCode)
	}
	if msg := strings.TrimSpace(alert.Message); msg != "" {
		fmt.Fprintf(&b, "Details: %s\n", truncateRunes(msg, 300))
	}
	fmt.Fprintf(&b, "Time: %s\n", formatTime(alert.OccurredAt, defaultDisplayLocation))
	if path := alertDashboardPath(alert); path != "" {
		if link := dashboardURL(publicURL, path); link != "" {
			fmt.Fprintf(&b, "Inspect: %s", link)
		}
	}
	return Message{Subject: subject, Body: strings.TrimSpace(b.String())}
}

// FormatRunSummaryMessage builds one concise summary message for a finished pipeline run.
func FormatRunSummaryMessage(summary PipelineRunReportSummary, publicURL string) Message {
	shortID := summary.RunID
	if len(shortID) > 8 {
		shortID = shortID[len(shortID)-8:]
	}
	verdictTag := "[OK]"
	switch summary.Verdict {
	case "WARNING":
		verdictTag = "[WARN]"
	case "FAILED":
		verdictTag = "[ALERT]"
	}
	duration := formatDurationMs(summary.DurationMs)
	subject := fmt.Sprintf("%s %s Pipeline #%s (%s)", brandPrefix, verdictTag, shortID, summary.Verdict)

	var b strings.Builder
	fmt.Fprintf(&b, "%s Pipeline #%s - %s (%s)\n", verdictTag, shortID, summary.Status, duration)
	if summary.Kind != "" || summary.Trigger != "" {
		fmt.Fprintf(&b, "Kind: %s | Trigger: %s\n", summary.Kind, summary.Trigger)
	}
	if summary.ErrorCode != "" {
		fmt.Fprintf(&b, "Error: %s", summary.ErrorCode)
		if msg := strings.TrimSpace(summary.ErrorMessage); msg != "" {
			fmt.Fprintf(&b, " - %s", truncateRunes(msg, 200))
		}
		b.WriteByte('\n')
	}
	if len(summary.Warnings) > 0 {
		fmt.Fprintf(&b, "Warnings: %s\n", strings.Join(summary.Warnings, ", "))
	}
	fmt.Fprintf(&b, "\nOutput:\n")
	fmt.Fprintf(&b, "- Sealed: %s records\n", formatInt(summary.RecordsSealed))
	fmt.Fprintf(&b, "- Topics: %s analyzed, %s reused, %s incomplete, %s failed\n",
		formatInt(summary.TopicsAnalyzed), formatInt(summary.TopicsReused), formatInt(summary.TopicsIncomplete), formatInt(summary.TopicsFailed))
	if summary.PostPicksFailed > 0 || summary.ReviewsFailed > 0 || summary.FacetCallsFailed > 0 {
		fmt.Fprintf(&b, "- Sub-step failures: post_picks=%s, reviews=%s, facets=%s\n",
			formatInt(summary.PostPicksFailed), formatInt(summary.ReviewsFailed), formatInt(summary.FacetCallsFailed))
	}
	fmt.Fprintf(&b, "- Facets: %s created, %s summaries | Trends: %s opened, %s updated\n",
		formatInt(summary.FacetsCreated), formatInt(summary.FacetSummariesWritten), formatInt(summary.TrendsOpened), formatInt(summary.TrendsUpdated))
	fmt.Fprintf(&b, "\nLLM (effort=%s):\n", defaultEffortLabel(summary.TopicEffort))
	fmt.Fprintf(&b, "- Tokens: %s in / %s out | cache_hits=%s | rt>0=%s\n",
		formatInt(summary.LLMInputTokens), formatInt(summary.LLMOutputTokens), formatInt(summary.LLMCacheHits), formatInt(summary.LLMUnexpectedReasoningCalls))
	if summary.PeakRSSMB != nil && summary.MemoryLimitMB > 0 {
		pct := float64(*summary.PeakRSSMB) / float64(summary.MemoryLimitMB) * 100
		fmt.Fprintf(&b, "\nPeak RAM (%s): %s / %s MiB (%.1f%%)\n",
			summary.PeakRSSStep, formatInt(*summary.PeakRSSMB), formatInt(summary.MemoryLimitMB), pct)
	}
	if link := dashboardURL(publicURL, "/admin/processing/runs/"+summary.RunID+"?view=report"); link != "" {
		fmt.Fprintf(&b, "Report: %s", link)
	}
	return Message{Subject: subject, Body: strings.TrimSpace(b.String())}
}

// FormatMemoryAlertMessage builds one grouped alert when container working-set memory exceeds the configured threshold.
func FormatMemoryAlertMessage(alerts []MemoryAlert, thresholdPct int, publicURL string, occurredAt time.Time) Message {
	subject := fmt.Sprintf("%s [RAM ALERT] %d container(s) above %d%%", brandPrefix, len(alerts), thresholdPct)
	var b strings.Builder
	fmt.Fprintf(&b, "Container memory exceeded %d%% threshold:\n", thresholdPct)
	for _, a := range alerts {
		name := a.Namespace + "/" + a.Container
		if a.Pod != "" {
			name = a.Namespace + "/" + a.Pod + " (" + a.Container + ")"
		}
		if a.LimitMB > 0 {
			fmt.Fprintf(&b, "- %s: %s / %s MiB (%.1f%%)\n", name, formatInt(a.UsedMB), formatInt(a.LimitMB), a.Percent)
		} else {
			fmt.Fprintf(&b, "- %s: %.1f%%\n", name, a.Percent)
		}
	}
	fmt.Fprintf(&b, "\nTime: %s\n", formatTime(occurredAt, defaultDisplayLocation))
	if link := dashboardURL(publicURL, "/admin/processing"); link != "" {
		fmt.Fprintf(&b, "Runs: %s", link)
	}
	return Message{Subject: subject, Body: strings.TrimSpace(b.String())}
}

func formatDurationMs(ms int64) string {
	if ms <= 0 {
		return "0s"
	}
	totalSec := ms / 1000
	if totalSec < 60 {
		return fmt.Sprintf("%ds", totalSec)
	}
	mins := totalSec / 60
	secs := totalSec % 60
	if mins < 60 {
		return fmt.Sprintf("%dm %ds", mins, secs)
	}
	return fmt.Sprintf("%dh %dm", mins/60, mins%60)
}

func defaultEffortLabel(effort string) string {
	if effort == "" {
		return "default"
	}
	return effort
}

// FormatTrendMessage builds one grouped message for the live trends a run opened and ended.
func FormatTrendMessage(opened, ended []TrendAlert, publicURL string, occurredAt time.Time) Message {
	subject := fmt.Sprintf("%s %d new trend(s), %d ended", brandPrefix, len(opened), len(ended))
	switch {
	case len(opened) == 1 && len(ended) == 0:
		subject = fmt.Sprintf("%s New trend: %s", brandPrefix, truncateRunes(opened[0].Title, 80))
	case len(opened) == 0 && len(ended) == 1:
		subject = fmt.Sprintf("%s Trend ended: %s", brandPrefix, truncateRunes(ended[0].Title, 80))
	}
	var b strings.Builder
	fmt.Fprintf(&b, "Detected at: %s\n", formatTime(occurredAt, defaultDisplayLocation))
	link := func(trend TrendAlert) {
		if link := dashboardURL(publicURL, "/admin/trends/"+trend.ID); link != "" {
			fmt.Fprintf(&b, "   Link: %s\n", link)
		}
	}
	if len(opened) > 0 {
		b.WriteString("\nNew trends\n")
	}
	for i, trend := range opened {
		fmt.Fprintf(&b, "%d. [%s, %s posts in 24h] %s\n", i+1, trend.Status, formatInt(trend.Posts24h), trend.Title)
		if summary := strings.TrimSpace(trend.Summary); summary != "" {
			fmt.Fprintf(&b, "   %s\n", truncateRunes(summary, 220))
		}
		link(trend)
	}
	if len(ended) > 0 {
		b.WriteString("\nEnded trends\n")
	}
	for i, trend := range ended {
		fmt.Fprintf(&b, "%d. [peak %s posts in 24h] %s\n", i+1, formatInt(trend.PeakPosts), trend.Title)
		link(trend)
	}
	return Message{Subject: subject, Body: strings.TrimSpace(b.String())}
}

func formatScraperLine(sc DigestScraperActivity) string {
	name := strings.ToUpper(sc.Source)
	var runsDesc string
	if sc.Runs24h == 0 {
		runsDesc = "0 runs"
	} else if sc.FailedRuns24h > 0 {
		runsDesc = fmt.Sprintf("%d/%d runs failed", sc.FailedRuns24h, sc.Runs24h)
	} else {
		runsDesc = fmt.Sprintf("%d/%d runs OK", sc.Runs24h, sc.Runs24h)
	}
	line := fmt.Sprintf("%s: %s posts (%s)", name, formatInt(sc.Posts24h), runsDesc)
	badHealth := sc.LatestHealth == "AUTH_REQUIRED" || sc.LatestHealth == "UNHEALTHY" || sc.LatestHealth == "DEGRADED"
	badStatus := sc.LatestStatus == "FAILED" || sc.LatestStatus == "UNKNOWN"
	if badHealth {
		line += fmt.Sprintf(" [%s]", sc.LatestHealth)
	} else if badStatus || sc.FailedRuns24h > 0 {
		line += " [FAIL]"
	} else if sc.Posts24h == 0 {
		line += " [WARN]"
	}
	if sc.Message != "" && (badHealth || badStatus) {
		line += " - " + truncateRunes(sc.Message, 100)
	}
	return line
}

func formatDelta(curr, prev int64) string {
	if prev <= 0 {
		if curr == 0 {
			return ""
		}
		return " (prev 24h: 0)"
	}
	pct := math.Round(float64(curr-prev) / float64(prev) * 100)
	if pct >= 0 {
		return fmt.Sprintf(" (+%.0f%% vs prev 24h)", pct)
	}
	return fmt.Sprintf(" (%.0f%% vs prev 24h)", pct)
}

func formatInt(n int64) string {
	neg := n < 0
	if neg {
		n = -n
	}
	s := fmt.Sprintf("%d", n)
	if len(s) <= 3 {
		if neg {
			return "-" + s
		}
		return s
	}
	var out strings.Builder
	rem := len(s) % 3
	if rem > 0 {
		out.WriteString(s[:rem])
		if len(s) > rem {
			out.WriteByte(',')
		}
	}
	for i := rem; i < len(s); i += 3 {
		if i > rem {
			out.WriteByte(',')
		}
		out.WriteString(s[i : i+3])
	}
	if neg {
		return "-" + out.String()
	}
	return out.String()
}

// alertDashboardPath resolves the most useful dashboard route for a failure alert.
func alertDashboardPath(alert FailureAlert) string {
	switch alert.Kind {
	case "pipeline":
		return "/admin/processing"
	case "scraper":
		if alert.Source != "" {
			return "/admin/scrapers/" + strings.ToLower(alert.Source)
		}
		return "/admin/scrapers"
	case "backup":
		return "/admin/system/backup"
	default:
		return "/admin"
	}
}

// dashboardURL joins publicURL with a relative dashboard path; returns empty when publicURL is unset.
func dashboardURL(publicURL, path string) string {
	base := strings.TrimRight(strings.TrimSpace(publicURL), "/")
	if base == "" {
		return ""
	}
	return base + path
}

// formatTime formats t in the chosen timezone.
func formatTime(t time.Time, loc *time.Location) string {
	if t.IsZero() {
		t = time.Now().UTC()
	}
	if loc == nil {
		loc = defaultDisplayLocation
	}
	return t.In(loc).Format(displayTimeFormat)
}

// loadLocationOrDefault resolves an IANA timezone name or falls back to UTC+7.
func loadLocationOrDefault(timezone string) *time.Location {
	if tz := strings.TrimSpace(timezone); tz != "" && tz != "Local" {
		if loc, err := time.LoadLocation(tz); err == nil {
			return loc
		}
	}
	return defaultDisplayLocation
}

// truncateRunes bounds long text cleanly without splitting UTF-8 characters.
func truncateRunes(text string, limit int) string {
	runes := []rune(strings.TrimSpace(text))
	if len(runes) <= limit || limit <= 3 {
		return string(runes)
	}
	return string(runes[:limit-3]) + "..."
}
