package ranking

import "testing"

func count(value int64) *int64 { return &value }

func TestScore(t *testing.T) {
	peaks := PeaksOf(map[string]Activity{"a": {Recent: 200, Posts: 900}, "b": {Recent: 40, Posts: 2000, Interactions: count(1_000_000)}, "c": {}})
	if peaks != (Peaks{Recent: 200, Posts: 2000, Interactions: 1_000_000}) {
		t.Fatalf("peaks = %+v", peaks)
	}
	for name, tc := range map[string]struct {
		activity Activity
		want     float64
	}{
		"leads every part":            {Activity{Recent: 200, Posts: 2000, Interactions: count(1_000_000)}, 100},
		"press leads without numbers": {Activity{Recent: 200, Posts: 2000}, 100},
		"zero is not missing":         {Activity{Recent: 200, Posts: 2000, Interactions: count(0)}, 75},
		"nothing":                     {Activity{}, 0},
		"only recent":                 {Activity{Recent: 200, Interactions: count(0)}, 50},
		"below zero counts as zero":   {Activity{Recent: -3, Posts: -1, Interactions: count(-1)}, 0},
	} {
		if got := Score(tc.activity, peaks); got != tc.want {
			t.Errorf("%s: %v, want %v", name, got, tc.want)
		}
	}
	if got := Score(Activity{Interactions: count(5)}, Peaks{}); got <= 0 {
		t.Errorf("score without peaks = %v", got)
	}
}

func TestLargeOldTrendCanOutrankAFreshSmallOne(t *testing.T) {
	old := Activity{Recent: 70, Posts: 900, Interactions: count(1_200_000)}
	fresh := Activity{Recent: 80, Posts: 85, Interactions: count(400)}
	peaks := Peaks{}.Raise(old).Raise(fresh)
	if Score(old, peaks) <= Score(fresh, peaks) {
		t.Fatalf("old %v, fresh %v", Score(old, peaks), Score(fresh, peaks))
	}
}
