package model

import (
	"bytes"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"testing"
)

func TestComposeRecipesMatchContracts(t *testing.T) {
	source := filepath.Join("..", "..", "..", "..", "..", "packages", "contracts", "src", "trend_contracts", "compose_recipes.json")
	data, err := os.ReadFile(source)
	if errors.Is(err, fs.ErrNotExist) {
		t.Skipf("contracts package not in this checkout (%s)", source)
	}
	if err != nil {
		t.Fatalf("read contracts catalogue: %v", err)
	}
	if !bytes.Equal(data, composeRecipesJSON) {
		t.Fatal("internal/pipeline/model/compose_recipes.json differs from the contracts catalogue; copy it again")
	}
}

func TestLoadComposeRecipes(t *testing.T) {
	recipes := LoadComposeRecipes()
	if recipes.Default != "v3" || len(recipes.Names) < 2 {
		t.Fatalf("unexpected catalogue %+v", recipes)
	}
	for name, document := range map[string]string{
		"malformed": `{`, "empty": `{"default":"a","recipes":{}}`, "undefined default": `{"default":"b","recipes":{"a":{}}}`,
	} {
		if _, err := parseComposeRecipes([]byte(document)); err == nil {
			t.Errorf("%s: expected an error", name)
		}
	}
}
