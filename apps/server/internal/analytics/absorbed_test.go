package analytics

import (
	"encoding/json"
	"testing"

	"go.mongodb.org/mongo-driver/v2/bson"
)

// TestTopicAbsorbedMapsTheProcessorMark checks that the stored `absorbed_into` mark reaches the API as a link
// to the absorbing topic, and that a topic without the mark serializes `absorbed_into: null`.
func TestTopicAbsorbedMapsTheProcessorMark(t *testing.T) {
	raw, err := bson.Marshal(bson.M{"absorbed_into": bson.M{"topic_id": "topic-k", "run_id": "run-2", "share": 0.61}})
	if err != nil {
		t.Fatalf("marshal stored topic: %v", err)
	}
	var stored storedTopic
	if err := bson.Unmarshal(raw, &stored); err != nil {
		t.Fatalf("unmarshal stored topic: %v", err)
	}
	got := topicAbsorbed(stored.AbsorbedInto)
	if got == nil || *got != (TopicAbsorbed{TopicID: "topic-k", RunID: "run-2", Share: 0.61}) {
		t.Fatalf("absorbed mark = %+v, want topic-k/run-2/0.61", got)
	}
	encoded, err := json.Marshal(Topic{AbsorbedInto: topicAbsorbed(nil)})
	if err != nil {
		t.Fatalf("marshal topic: %v", err)
	}
	var view map[string]any
	if err := json.Unmarshal(encoded, &view); err != nil {
		t.Fatalf("unmarshal topic view: %v", err)
	}
	if value, ok := view["absorbed_into"]; !ok || value != nil {
		t.Fatalf("absorbed_into = %v (present %v), want null", value, ok)
	}
}
