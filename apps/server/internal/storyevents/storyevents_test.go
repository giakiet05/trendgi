package storyevents

import "testing"

// day returns a pointer to a day.
func day(value string) *string { return &value }

// TestApplyReplacesAndHides checks that only the named event changes, that deleted ones disappear and that an edit of an
// event no longer recorded is ignored.
func TestApplyReplacesAndHides(t *testing.T) {
	events := []Event{{Date: day("2026-12-01"), Text: "a", FirstSeenRunID: "r1"}, {Text: "b", FirstSeenRunID: "r1"}, {Text: "a", FirstSeenRunID: "r2"}}
	edits := []Edit{{FirstSeenRunID: "r1", OriginalText: "a", Text: "A", Date: day("2026-12-02"), Major: true},
		{FirstSeenRunID: "r1", OriginalText: "b", Text: "b", Deleted: true}, {FirstSeenRunID: "gone", OriginalText: "x", Text: "y"}}
	shown := Apply(events, edits)
	if len(shown) != 2 || shown[0].Text != "A" || *shown[0].Date != "2026-12-02" || !shown[0].Major || shown[1].Text != "a" || shown[1].FirstSeenRunID != "r2" {
		t.Fatalf("shown = %+v", shown)
	}
	if events[0].Text != "a" || events[0].Major {
		t.Fatalf("the recorded events must not change: %+v", events[0])
	}
	if edits[1].Changes(events[1]) || !edits[0].Changes(events[0]) {
		t.Fatal("deleting alone changes no value; new values do")
	}
}

// TestIDNamesOneEvent checks that the same text recorded by two runs has two identities and that an ID is stable.
func TestIDNamesOneEvent(t *testing.T) {
	first, second := Event{Text: "a", FirstSeenRunID: "r1"}, Event{Text: "a", FirstSeenRunID: "r2"}
	if first.ID() == second.ID() || len(first.ID()) != 16 || first.ID() != (Event{Text: "a", FirstSeenRunID: "r1", Major: true}).ID() {
		t.Fatalf("ids = %s %s", first.ID(), second.ID())
	}
}

// TestLatestPrefersTheLatestDay checks ties, undated events and an empty timeline.
func TestLatestPrefersTheLatestDay(t *testing.T) {
	if Latest(nil) != nil {
		t.Fatal("no events, no latest")
	}
	events := []Event{{Date: day("2026-12-02"), Text: "first"}, {Date: day("2026-12-02"), Text: "second"}, {Date: day("2026-12-01"), Text: "older"}, {Text: "undated"}}
	if got := Latest(events); *got != "second" {
		t.Fatalf("latest = %s", *got)
	}
	if got := Latest([]Event{{Text: "a"}, {Text: "b"}}); *got != "b" {
		t.Fatalf("latest undated = %s", *got)
	}
}
