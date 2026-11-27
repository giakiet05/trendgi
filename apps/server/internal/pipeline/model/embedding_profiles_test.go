package model

import (
	"bytes"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"testing"
)

func TestEmbeddingProfilesMatchContracts(t *testing.T) {
	source := filepath.Join("..", "..", "..", "..", "..", "packages", "contracts", "src", "trend_contracts", "embedding_profiles.json")
	data, err := os.ReadFile(source)
	if errors.Is(err, fs.ErrNotExist) {
		t.Skipf("contracts package not in this checkout (%s)", source)
	}
	if err != nil {
		t.Fatalf("read contracts catalogue: %v", err)
	}
	if !bytes.Equal(data, embeddingProfilesJSON) {
		t.Fatal("internal/pipeline/model/embedding_profiles.json differs from the contracts catalogue; copy it again")
	}
}

func TestLoadEmbeddingProfiles(t *testing.T) {
	profiles := LoadEmbeddingProfiles()
	if profiles.Default != "e5-large" || len(profiles.Names) == 0 {
		t.Fatalf("unexpected catalogue %+v", profiles)
	}
}

func TestParseEmbeddingProfilesRejectsBadDocuments(t *testing.T) {
	for name, document := range map[string]string{
		"malformed":         `{`,
		"empty":             `{"default":"a","profiles":{}}`,
		"undefined default": `{"default":"b","profiles":{"a":{}}}`,
	} {
		if _, err := parseEmbeddingProfiles([]byte(document)); err == nil {
			t.Errorf("%s: expected an error", name)
		}
	}
}
