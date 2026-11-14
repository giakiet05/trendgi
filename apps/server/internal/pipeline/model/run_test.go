package model

import (
	"encoding/json"
	"strings"
	"testing"

	"go.mongodb.org/mongo-driver/v2/bson"
)

// TestProcessingParametersOmitUnsetQueryGate keeps the worker input unchanged when the query gate is off,
// so a worker that predates the field still accepts the snapshot.
func TestProcessingParametersOmitUnsetQueryGate(t *testing.T) {
	params := ProcessingParameters{MinClusterSize: 200, TopicMatchThreshold: 0.75}
	encoded, err := json.Marshal(params)
	if err != nil {
		t.Fatalf("marshal json: %v", err)
	}
	if strings.Contains(string(encoded), "query_relevance_min") {
		t.Fatalf("unset gate must be omitted: %s", encoded)
	}
	stored, err := bson.Marshal(params)
	if err != nil {
		t.Fatalf("marshal bson: %v", err)
	}
	if _, lookupErr := bson.Raw(stored).LookupErr("query_relevance_min"); lookupErr == nil {
		t.Fatalf("unset gate must be omitted from the stored snapshot")
	}

	threshold := 0.21
	params.QueryRelevanceMin = &threshold
	encoded, err = json.Marshal(params)
	if err != nil {
		t.Fatalf("marshal json: %v", err)
	}
	if !strings.Contains(string(encoded), `"query_relevance_min":0.21`) {
		t.Fatalf("set gate must be sent: %s", encoded)
	}
}
