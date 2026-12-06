package publication

import (
	"context"
	"io"
	"log/slog"
	"net/http"
	"sort"
	"testing"
	"time"
)

type fakeCommunityStore struct {
	feedback []FeedbackItem
	views    map[string]int64
}

func newFakeCommunityStore() *fakeCommunityStore {
	return &fakeCommunityStore{views: map[string]int64{}}
}

func (f *fakeCommunityStore) InsertFeedback(_ context.Context, item FeedbackItem) error {
	f.feedback = append([]FeedbackItem{item}, f.feedback...)
	return nil
}

func (f *fakeCommunityStore) ListFeedback(_ context.Context, status string, _ int64) ([]FeedbackItem, error) {
	out := []FeedbackItem{}
	for _, item := range f.feedback {
		if status == "" || string(item.Status) == status {
			out = append(out, item)
		}
	}
	return out, nil
}

func (f *fakeCommunityStore) UpdateFeedbackStatus(_ context.Context, id string, status FeedbackStatus, actor string, now time.Time) (FeedbackItem, error) {
	for i := range f.feedback {
		if f.feedback[i].ID == id {
			f.feedback[i].Status = status
			if status == FeedbackStatusResolved {
				f.feedback[i].ResolvedAt = &now
				f.feedback[i].ResolvedBy = &actor
			}
			return f.feedback[i], nil
		}
	}
	return FeedbackItem{}, ErrTopicNotFound
}

func (f *fakeCommunityStore) IncrementTraffic(_ context.Context, day, _ string, _ time.Time) error {
	f.views[day]++
	return nil
}

func (f *fakeCommunityStore) ReadTrafficTotals(_ context.Context, day, month string) (int64, int64, error) {
	var today, total int64
	for k, v := range f.views {
		if len(k) >= 7 && k[:7] == month {
			total += v
		}
		if k == day {
			today = v
		}
	}
	return today, total, nil
}

func (f *fakeCommunityStore) ReadTrafficHistory(_ context.Context, _ int64) ([]DailyTrafficRow, error) {
	days := make([]string, 0, len(f.views))
	for k := range f.views {
		days = append(days, k)
	}
	sort.Sort(sort.Reverse(sort.StringSlice(days)))
	rows := make([]DailyTrafficRow, 0, len(days))
	for _, d := range days {
		rows = append(rows, DailyTrafficRow{Date: d, Month: d[:7], Views: f.views[d]})
	}
	return rows, nil
}

func TestCommunityTrafficDedupBotAndExpiry(t *testing.T) {
	store := newFakeCommunityStore()
	svc := NewCommunityServiceWithStore(store, slog.New(slog.NewTextHandler(io.Discard, nil)))
	base := time.Date(2026, 12, 6, 10, 0, 0, 0, vietnam)
	svc.now = func() time.Time { return base }

	ctx := context.Background()
	ua := "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"

	// Bot UA must not count online or views.
	stats, err := svc.Ping(ctx, "bot_session_1234", "/", true, "Googlebot/2.1")
	if err != nil || stats.Online != 0 || stats.TodayViews != 0 {
		t.Fatalf("bot ping = %+v, %v", stats, err)
	}

	// First real visit counts 1 online and 1 view.
	stats, err = svc.Ping(ctx, "user_session_aaa1", "/", true, ua)
	if err != nil || stats.Online != 1 || stats.TodayViews != 1 || stats.MonthViews != 1 {
		t.Fatalf("first ping = %+v, %v", stats, err)
	}

	// Immediate F5 on same path is deduplicated within 5 minutes.
	stats, err = svc.Ping(ctx, "user_session_aaa1", "/", true, ua)
	if err != nil || stats.Online != 1 || stats.TodayViews != 1 {
		t.Fatalf("dedup ping = %+v, %v", stats, err)
	}

	// Navigating to a different page counts as a new view.
	stats, err = svc.Ping(ctx, "user_session_aaa1", "/luu-tru", true, ua)
	if err != nil || stats.Online != 1 || stats.TodayViews != 2 {
		t.Fatalf("second page ping = %+v, %v", stats, err)
	}

	// Advance 4 minutes: stale session expires from online count.
	svc.now = func() time.Time { return base.Add(4 * time.Minute) }
	stats, err = svc.Stats(ctx)
	if err != nil || stats.Online != 0 || stats.TodayViews != 2 {
		t.Fatalf("expired stats = %+v, %v", stats, err)
	}

	// Admin traffic report aggregates daily and monthly views cleanly.
	store.views["2026-11-30"] = 15
	report, err := svc.AdminTraffic(ctx)
	if err != nil || report.TotalViews != 17 || len(report.Daily) != 2 || len(report.Monthly) != 2 {
		t.Fatalf("admin traffic report = %+v, %v", report, err)
	}
	if report.Monthly[0].Month != "2026-12" || report.Monthly[0].Views != 2 || report.Monthly[1].Month != "2026-11" || report.Monthly[1].Views != 15 {
		t.Fatalf("monthly breakdown = %+v", report.Monthly)
	}
}

func TestCommunityFeedbackAntiSpamAndAdminFlow(t *testing.T) {
	store := newFakeCommunityStore()
	svc := NewCommunityServiceWithStore(store, slog.New(slog.NewTextHandler(io.Discard, nil)))
	base := time.Date(2026, 12, 6, 10, 0, 0, 0, vietnam)
	svc.now = func() time.Time { return base }
	ctx := context.Background()

	// Honeypot filled -> silent 200 OK, nothing stored.
	code, _, err := svc.SubmitFeedback(ctx, feedbackSubmitRequest{
		Category: "SUGGESTION", Message: "Great site, please add dark mode.", Website: "http://spam.example", ElapsedMs: 5000,
	}, "203.0.113.10")
	if err != nil || code != http.StatusOK || len(store.feedback) != 0 {
		t.Fatalf("honeypot = code %d, stored %d, err %v", code, len(store.feedback), err)
	}

	// Too fast -> 400.
	code, _, _ = svc.SubmitFeedback(ctx, feedbackSubmitRequest{
		Category: "BUG", Message: "Something is broken on mobile.", ElapsedMs: 500,
	}, "203.0.113.10")
	if code != http.StatusBadRequest {
		t.Fatalf("fast submit code = %d, want 400", code)
	}

	// Too short -> 400.
	code, _, _ = svc.SubmitFeedback(ctx, feedbackSubmitRequest{
		Category: "BUG", Message: "short", ElapsedMs: 4000,
	}, "203.0.113.10")
	if code != http.StatusBadRequest {
		t.Fatalf("short submit code = %d, want 400", code)
	}

	// Valid submissions up to short-window limit (3) succeed; 4th is rate-limited (429).
	for i := 0; i < feedbackShortLimit; i++ {
		code, _, err = svc.SubmitFeedback(ctx, feedbackSubmitRequest{
			Category: "SUGGESTION", Message: "Please add export CSV for trends.", PagePath: "/luu-tru", ElapsedMs: 4500,
		}, "203.0.113.10")
		if err != nil || code != http.StatusCreated {
			t.Fatalf("valid submit #%d = code %d, err %v", i+1, code, err)
		}
	}
	code, _, _ = svc.SubmitFeedback(ctx, feedbackSubmitRequest{
		Category: "SUGGESTION", Message: "Fourth spam message in same window.", ElapsedMs: 4500,
	}, "203.0.113.10")
	if code != http.StatusTooManyRequests {
		t.Fatalf("4th submit code = %d, want 429", code)
	}
	if store.feedback[0].IPHash == "203.0.113.10" || len(store.feedback[0].IPHash) != 64 {
		t.Fatalf("ip_hash should be 64-char sha256, got %q", store.feedback[0].IPHash)
	}

	// Admin list + resolve flow.
	list, err := svc.ListFeedback(ctx, "")
	if err != nil || list.Total != 3 || list.NewCount != 3 || list.ResolvedCount != 0 {
		t.Fatalf("list = %+v, %v", list, err)
	}
	updated, err := svc.UpdateFeedbackStatus(ctx, list.Items[0].ID, FeedbackStatusResolved, "admin@trendgi.io.vn")
	if err != nil || updated.Status != FeedbackStatusResolved || updated.ResolvedBy == nil || *updated.ResolvedBy != "admin@trendgi.io.vn" {
		t.Fatalf("updated = %+v, %v", updated, err)
	}
}
