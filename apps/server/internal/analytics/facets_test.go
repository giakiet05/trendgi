package analytics

import "testing"

// TestFacetsKind covers every explanation of why a topic has parts or not.
func TestFacetsKind(t *testing.T) {
	cases := []struct {
		name    string
		facets  int
		kind    string
		planned int64
		want    string
	}{
		{"divided", 2, "EVENT", 300, "EVENT"},
		{"divided before outcomes were stored", 2, "", 300, "EVENT"},
		{"single story", 0, "INCIDENT", 300, "INCIDENT"},
		{"answers disagree", 0, "UNSETTLED", 300, "UNSETTLED"},
		{"calls failed", 0, "UNANSWERED", 0, "UNANSWERED"},
		{"never looked at", 0, "", 0, "NOT_ASKED"},
		{"looked at before outcomes were stored", 0, "", 300, ""},
	}
	for _, test := range cases {
		t.Run(test.name, func(t *testing.T) {
			topic := storedTopic{Facets: make([]storedFacet, test.facets)}
			topic.FacetsState.Kind, topic.FacetsState.PlannedSize = test.kind, test.planned
			got := ""
			if kind := topic.facetsKind(); kind != nil {
				got = *kind
			}
			if got != test.want {
				t.Fatalf("facetsKind() = %q, want %q", got, test.want)
			}
		})
	}
}
