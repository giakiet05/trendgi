package notify

import (
	"fmt"
	"strings"
	"time"
)

const displayTimeFormat = "2006-01-02 15:04 MST"

// displayZone formats operational timestamps in UTC+7 by default so digests match the dashboard.
var defaultDisplayLocation = time.FixedZone("UTC+7", 7*60*60)

// FormatTestMessage builds the verification message for POST `/api/v1/admin/notifications/test`.
func FormatTestMessage(envMode, publicURL string, sentAt time.Time) Message {
	if envMode == "" {
		envMode = "dev"
	}
	var b strings.Builder
	b.WriteString("This is a test notification from the Trend Detection server.\n")
	fmt.Fprintf(&b, "Environment: %s\n", envMode)
	fmt.Fprintf(&b, "Sent at: %s\n", formatTime(sentAt, defaultDisplayLocation))
	if link := dashboardURL(publicURL, "/admin/system/notifications"); link != "" {
		fmt.Fprintf(&b, "Settings: %s\n", link)
	}
	return Message{
		Subject: fmt.Sprintf("[Trend System] Test notification (%s)", envMode),
		Body:    strings.TrimSpace(b.String()),
	}
}

// FormatAutoApproveMessage builds one grouped summary for all keywords auto-approved in a single run.
func FormatAutoApproveMessage(summary AutoApproveSummary, publicURL string) Message {
	count := len(summary.Approved)
	subject := fmt.Sprintf("[Trend System] Auto-approved %d keyword(s)", count)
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
		if link := dashboardURL(publicURL, "/topics/"+item.TopicID); link != "" && item.TopicID != "" {
			fmt.Fprintf(&b, "   Link: %s\n", link)
		}
	}
	if link := dashboardURL(publicURL, "/admin/proposals"); link != "" {
		fmt.Fprintf(&b, "\nReview proposals: %s", link)
	}
	return Message{Subject: subject, Body: strings.TrimSpace(b.String())}
}

// FormatDigestMessage builds the scheduled operational status summary.
func FormatDigestMessage(summary DigestSummary, timezone, publicURL string) Message {
	loc := loadLocationOrDefault(timezone)
	day := summary.GeneratedAt.In(loc).Format("2006-01-02")
	subject := fmt.Sprintf("[Trend System] Status digest - %s", day)

	var b strings.Builder
	fmt.Fprintf(&b, "Generated at: %s\n\n", formatTime(summary.GeneratedAt, loc))

	b.WriteString("Processing\n")
	if summary.LatestRunID == "" {
		b.WriteString("- Latest run: none recorded\n")
	} else {
		when := "unknown time"
		if summary.LatestRunAt != nil {
			when = formatTime(*summary.LatestRunAt, loc)
		}
		fmt.Fprintf(&b, "- Latest run: %s (%s, %s)\n", summary.LatestRunStatus, summary.LatestRunID, when)
	}
	fmt.Fprintf(&b, "- Active live topics: %d\n\n", summary.ActiveTopics)

	b.WriteString("Trends\n")
	fmt.Fprintf(&b, "- Open trends: %d (RISING: %d, PEAKED: %d)\n", summary.OpenTrends, summary.RisingTrends, summary.PeakedTrends)
	for i, trend := range summary.TopTrends {
		scoreText := ""
		if trend.TrendScore != nil {
			scoreText = fmt.Sprintf(", score %.2f", *trend.TrendScore)
		}
		fmt.Fprintf(&b, "  %d. [%s%s] %s\n", i+1, trend.Status, scoreText, truncateRunes(trend.Title, 100))
	}
	b.WriteString("\n")

	b.WriteString("Keywords & Proposals\n")
	fmt.Fprintf(&b, "- Active keywords: %d (activated last 24h: %d, archived last 24h: %d)\n",
		summary.ActiveKeywords, summary.ActivatedKeywords24h, summary.ArchivedKeywords24h)
	fmt.Fprintf(&b, "- Pending live proposals: %d\n\n", summary.PendingProposals)

	b.WriteString("Scrapers\n")
	if len(summary.ScraperIssues) == 0 {
		b.WriteString("- All scrapers healthy on latest runs\n")
	} else {
		for _, issue := range summary.ScraperIssues {
			detail := issue.Status
			if issue.Health != "" {
				detail += " / " + issue.Health
			}
			if issue.Message != "" {
				detail += " - " + truncateRunes(issue.Message, 140)
			}
			fmt.Fprintf(&b, "- %s: %s\n", issue.Source, detail)
		}
	}

	if link := dashboardURL(publicURL, "/admin/overview"); link != "" {
		fmt.Fprintf(&b, "\nDashboard: %s", link)
	}
	return Message{Subject: subject, Body: strings.TrimSpace(b.String())}
}

// FormatFailureAlertMessage builds an urgent operational alert for a failed pipeline, scraper or backup run.
func FormatFailureAlertMessage(alert FailureAlert, publicURL string) Message {
	label := strings.ToUpper(alert.Kind)
	if alert.Source != "" {
		label = fmt.Sprintf("%s (%s)", label, alert.Source)
	}
	subject := fmt.Sprintf("[Trend System] ALERT: %s %s", label, alert.Status)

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

// FormatNewTrendMessage builds a grouped alert for live trends that entered RISING or PEAKED.
func FormatNewTrendMessage(trends []NewTrendAlert, publicURL string, occurredAt time.Time) Message {
	subject := fmt.Sprintf("[Trend System] %d trend(s) RISING/PEAKED", len(trends))
	if len(trends) == 1 {
		subject = fmt.Sprintf("[Trend System] Trend %s: %s", trends[0].Status, truncateRunes(trends[0].Title, 80))
	}
	var b strings.Builder
	fmt.Fprintf(&b, "Detected at: %s\n\n", formatTime(occurredAt, defaultDisplayLocation))
	for i, trend := range trends {
		scoreText := ""
		if trend.TrendScore != nil {
			scoreText = fmt.Sprintf(" (score %.2f)", *trend.TrendScore)
		}
		fmt.Fprintf(&b, "%d. [%s%s] %s\n", i+1, trend.Status, scoreText, trend.Title)
		if summary := strings.TrimSpace(trend.Summary); summary != "" {
			fmt.Fprintf(&b, "   %s\n", truncateRunes(summary, 220))
		}
		if link := dashboardURL(publicURL, "/trends/"+trend.ID); link != "" {
			fmt.Fprintf(&b, "   Link: %s\n", link)
		}
	}
	return Message{Subject: subject, Body: strings.TrimSpace(b.String())}
}

// alertDashboardPath resolves the most useful dashboard route for a failure alert.
func alertDashboardPath(alert FailureAlert) string {
	switch alert.Kind {
	case "pipeline":
		return "/admin/pipeline/runs"
	case "scraper":
		if alert.Source != "" {
			return "/admin/scrapers/" + alert.Source + "/runs"
		}
		return "/admin/overview"
	case "backup":
		return "/admin/system/backup"
	default:
		return "/admin/overview"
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
