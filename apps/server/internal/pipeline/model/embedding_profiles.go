package model

import (
	_ "embed"
	"encoding/json"
	"fmt"
	"slices"
)

// embeddingProfilesJSON is a byte-identical copy of packages/contracts/src/trend_contracts/embedding_profiles.json.
// The server image is built from apps/server only, so the catalogue is copied rather than read across modules;
// TestEmbeddingProfilesMatchContracts fails when the copies drift.
//
//go:embed embedding_profiles.json
var embeddingProfilesJSON []byte

// EmbeddingProfiles lists the encoder profiles a run may select (plan v0.8 section 3.18).
type EmbeddingProfiles struct {
	// Default is the profile the worker uses when a run selects none.
	Default string
	// Names are the profile names in sorted order.
	Names []string
}

// parseEmbeddingProfiles reads the profile names and default from the catalogue document.
//
// It returns an error when the document is malformed, empty or names an undefined default.
func parseEmbeddingProfiles(data []byte) (EmbeddingProfiles, error) {
	var document struct {
		Default  string                     `json:"default"`
		Profiles map[string]json.RawMessage `json:"profiles"`
	}
	if err := json.Unmarshal(data, &document); err != nil {
		return EmbeddingProfiles{}, fmt.Errorf("decode embedding profiles: %w", err)
	}
	if len(document.Profiles) == 0 {
		return EmbeddingProfiles{}, fmt.Errorf("embedding profiles: no profile defined")
	}
	names := make([]string, 0, len(document.Profiles))
	for name := range document.Profiles {
		names = append(names, name)
	}
	slices.Sort(names)
	if !slices.Contains(names, document.Default) {
		return EmbeddingProfiles{}, fmt.Errorf("embedding profiles: default %q is not defined", document.Default)
	}
	return EmbeddingProfiles{Default: document.Default, Names: names}, nil
}

// LoadEmbeddingProfiles returns the shipped catalogue.
//
// It panics when the embedded file is invalid: that is a build defect caught by the tests, not a runtime input.
func LoadEmbeddingProfiles() EmbeddingProfiles {
	profiles, err := parseEmbeddingProfiles(embeddingProfilesJSON)
	if err != nil {
		panic(err)
	}
	return profiles
}
