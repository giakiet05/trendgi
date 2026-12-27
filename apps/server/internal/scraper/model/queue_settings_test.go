package model

import "testing"

// TestQueueSettingFieldsAreConsistent checks that every setting has a unique key, a default inside its limits
// that survives a round trip, and that the defaults of every source pass the cross checks.
func TestQueueSettingFieldsAreConsistent(t *testing.T) {
	for _, source := range []Source{SourceFacebook, SourceThreads, SourceTikTok, SourceYouTube} {
		defaults, seen, all := DefaultQueueSettings(source), map[string]bool{}, map[string]float64{}
		for _, field := range QueueSettingFields(source) {
			value := field.Value(defaults)
			if seen[field.Key] || value < field.Min || value > field.Max {
				t.Errorf("%s %s = %v, limits %v to %v, repeated %v", source, field.Key, value, field.Min, field.Max, seen[field.Key])
			}
			seen[field.Key], all[field.Key] = true, value
		}
		if again, err := defaults.With(source, all); err != nil || again != defaults {
			t.Errorf("%s defaults do not survive a round trip: %v", source, err)
		}
	}
}
