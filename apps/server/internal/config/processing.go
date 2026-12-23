package config

import (
	"fmt"
	"slices"
	"strconv"
	"strings"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// ProcessingConfig says whether the Processing stage runs and which values seed its stored configuration.
//
// Only choices that depend on the deployment come from the environment. Every threshold starts at the default decided
// in docs/pipeline-overhaul-1 (model.DefaultProcessingParameters) and is edited in the dashboard afterwards.
type ProcessingConfig struct {
	Enabled bool
	// Defaults are the parameters stored on the first start, or when a pre-overhaul configuration is upgraded.
	Defaults model.ProcessingParameters
}

// loadProcessing reads PROCESSING_* settings; Processing stays disabled unless PROCESSING_ENABLED is true.
//
// PROCESSING_ANALYSIS_MODE, PROCESSING_EMBEDDING_PROFILE, PROCESSING_COMPOSE_RECIPE and PROCESSING_KEYWORD_REVIEW_MODE
// are optional and must be one of the values the dashboard offers.
func loadProcessing(lookup lookupFunc) (ProcessingConfig, error) {
	enabled, err := strconv.ParseBool(valueOrDefault(lookup, "PROCESSING_ENABLED", "false"))
	if err != nil {
		return ProcessingConfig{}, fmt.Errorf("PROCESSING_ENABLED must be true or false: %w", err)
	}
	if !enabled {
		return ProcessingConfig{}, nil
	}
	cfg := ProcessingConfig{Enabled: true, Defaults: model.DefaultProcessingParameters()}
	for _, seed := range []struct {
		name    string
		options []string
		target  *string
	}{
		{"PROCESSING_ANALYSIS_MODE", []string{"full", "none"}, &cfg.Defaults.AnalysisMode},
		{"PROCESSING_EMBEDDING_PROFILE", model.LoadEmbeddingProfiles().Names, &cfg.Defaults.EmbeddingProfile},
		{"PROCESSING_COMPOSE_RECIPE", model.LoadComposeRecipes().Names, &cfg.Defaults.ComposeRecipe},
		{"PROCESSING_KEYWORD_REVIEW_MODE", []string{"MANUAL", "LLM_ASSISTED"}, &cfg.Defaults.KeywordReviewMode},
	} {
		value := valueOrDefault(lookup, seed.name, "")
		if value == "" {
			continue
		}
		if !slices.Contains(seed.options, value) {
			return ProcessingConfig{}, fmt.Errorf("%s must be one of %s: %q", seed.name, strings.Join(seed.options, ", "), value)
		}
		*seed.target = value
	}
	return cfg, nil
}
