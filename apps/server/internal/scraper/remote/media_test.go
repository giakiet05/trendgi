package remote

import (
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"testing"
)

// TestMediaCounterValidation preserves legacy nulls and rejects contradictory totals.
func TestMediaCounterValidation(t *testing.T) {
	discovered, stored, failed, negative := int64(3), int64(2), int64(1), int64(-1)
	cases := []struct {
		name   string
		counts model.MediaCounts
		valid  bool
	}{
		{"legacy", model.MediaCounts{}, true},
		{"partial", model.MediaCounts{MediaDiscovered: &discovered, MediaStored: &stored, MediaFailed: &failed}, true},
		{"negative", model.MediaCounts{MediaFailed: &negative}, false},
		{"overcount", model.MediaCounts{MediaDiscovered: &stored, MediaStored: &stored, MediaFailed: &failed}, false},
	}
	for _, entry := range cases {
		t.Run(entry.name, func(t *testing.T) {
			if validMediaCounts(entry.counts) != entry.valid {
				t.Fatal("unexpected archive counter validation")
			}
		})
	}
}
