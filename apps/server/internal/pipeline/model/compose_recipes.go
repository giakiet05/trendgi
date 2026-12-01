package model

import (
	_ "embed"
	"encoding/json"
	"fmt"
	"slices"
)

// composeRecipesJSON is a byte-identical copy of packages/contracts/src/trend_contracts/compose_recipes.json;
// TestComposeRecipesMatchContracts fails when the copies drift.
//
//go:embed compose_recipes.json
var composeRecipesJSON []byte

// ComposeRecipes lists the compose recipes a run may select (plan v0.8 section 3.19, ADR-0035).
type ComposeRecipes struct {
	// Default is the recipe the worker uses when a run selects none.
	Default string
	// Names are the recipe names in sorted order.
	Names []string
}

// parseComposeRecipes reads the recipe names and default from the catalogue document.
//
// It returns an error when the document is malformed, empty or names an undefined default.
func parseComposeRecipes(data []byte) (ComposeRecipes, error) {
	var document struct {
		Default string                     `json:"default"`
		Recipes map[string]json.RawMessage `json:"recipes"`
	}
	if err := json.Unmarshal(data, &document); err != nil {
		return ComposeRecipes{}, fmt.Errorf("decode compose recipes: %w", err)
	}
	if len(document.Recipes) == 0 {
		return ComposeRecipes{}, fmt.Errorf("compose recipes: no recipe defined")
	}
	names := make([]string, 0, len(document.Recipes))
	for name := range document.Recipes {
		names = append(names, name)
	}
	slices.Sort(names)
	if !slices.Contains(names, document.Default) {
		return ComposeRecipes{}, fmt.Errorf("compose recipes: default %q is not defined", document.Default)
	}
	return ComposeRecipes{Default: document.Default, Names: names}, nil
}

// LoadComposeRecipes returns the shipped catalogue.
//
// It panics when the embedded file is invalid: that is a build defect caught by the tests, not a runtime input.
func LoadComposeRecipes() ComposeRecipes {
	recipes, err := parseComposeRecipes(composeRecipesJSON)
	if err != nil {
		panic(err)
	}
	return recipes
}
