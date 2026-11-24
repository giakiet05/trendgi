package schedule

import (
	"testing"
	"time"
)

// TestLatestFollowsDailyAnchor checks slots within a day, before the anchor and at the day boundary.
func TestLatestFollowsDailyAnchor(t *testing.T) {
	location, err := time.LoadLocation("Asia/Ho_Chi_Minh")
	if err != nil {
		t.Fatal(err)
	}
	at := func(day, hour, minute int) time.Time { return time.Date(2026, 11, day, hour, minute, 0, 0, location) }
	sixHours, err := New("Asia/Ho_Chi_Minh", "00:00", 6*time.Hour)
	if err != nil {
		t.Fatal(err)
	}
	morning, err := New("Asia/Ho_Chi_Minh", "06:00", 6*time.Hour)
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		name string
		plan Plan
		now  time.Time
		want time.Time
	}{
		{"exactly on a slot", sixHours, at(16, 12, 0), at(16, 12, 0)},
		{"between slots", sixHours, at(16, 17, 59), at(16, 12, 0)},
		{"last slot of the day", sixHours, at(16, 23, 59), at(16, 18, 0)},
		{"midnight anchor", sixHours, at(17, 0, 1), at(17, 0, 0)},
		{"before the anchor uses yesterday's last slot", morning, at(16, 5, 30), at(15, 18, 0)},
		{"slots never cross midnight", morning, at(16, 23, 30), at(16, 18, 0)},
	} {
		if got := tc.plan.Latest(tc.now); !got.Equal(tc.want) {
			t.Fatalf("%s: got %s want %s", tc.name, got.In(location), tc.want)
		}
	}
}

// TestNewRejectsInvalidPlans keeps validation aligned with the scraper config rules.
func TestNewRejectsInvalidPlans(t *testing.T) {
	for _, tc := range []struct {
		timezone, anchor string
		interval         time.Duration
	}{
		{"", "06:00", time.Hour},
		{"Local", "06:00", time.Hour},
		{"Mars/Base", "06:00", time.Hour},
		{"Asia/Ho_Chi_Minh", "6:00", time.Hour},
		{"Asia/Ho_Chi_Minh", "06:00", 30 * time.Second},
	} {
		if _, err := New(tc.timezone, tc.anchor, tc.interval); err == nil {
			t.Fatalf("expected an error for %+v", tc)
		}
	}
}

// TestNextIsTheFollowingSlot moves within a day and rolls over to the next day's anchor.
func TestNextIsTheFollowingSlot(t *testing.T) {
	location, err := time.LoadLocation("Asia/Ho_Chi_Minh")
	if err != nil {
		t.Fatal(err)
	}
	at := func(day, hour, minute int) time.Time { return time.Date(2026, 11, day, hour, minute, 0, 0, location) }
	plan, err := New("Asia/Ho_Chi_Minh", "01:00", 6*time.Hour)
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		name      string
		now, want time.Time
	}{
		{"between slots", at(16, 8, 0), at(16, 13, 0)},
		{"exactly on a slot", at(16, 13, 0), at(16, 19, 0)},
		{"after the last slot of the day", at(16, 20, 0), at(17, 1, 0)},
		{"before the anchor", at(16, 0, 30), at(16, 1, 0)},
	} {
		if got := plan.Next(tc.now); !got.Equal(tc.want) {
			t.Errorf("%s: Next(%v) = %v, want %v", tc.name, tc.now, got.In(location), tc.want)
		}
	}
}
