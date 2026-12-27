package config

import (
	"reflect"
	"strings"
	"testing"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

func lookupFrom(values map[string]string) lookupFunc {
	return func(key string) (string, bool) { value, ok := values[key]; return value, ok }
}

func TestProcessingDisabledByDefault(t *testing.T) {
	cfg, err := loadProcessing(lookupFrom(map[string]string{}))
	if err != nil || cfg.Enabled {
		t.Fatalf("cfg = %+v err = %v", cfg, err)
	}
}

func TestProcessingSeedsOnlyDeploymentChoices(t *testing.T) {
	cfg, err := loadProcessing(lookupFrom(map[string]string{"PROCESSING_ENABLED": "true"}))
	if err != nil || !cfg.Enabled || !reflect.DeepEqual(cfg.Defaults, model.DefaultProcessingParameters()) {
		t.Fatalf("defaults = %+v err = %v", cfg.Defaults, err)
	}
	cfg, err = loadProcessing(lookupFrom(map[string]string{"PROCESSING_ENABLED": "true", "PROCESSING_ANALYSIS_MODE": "none",
		"PROCESSING_EMBEDDING_PROFILE": "e5-large", "PROCESSING_COMPOSE_RECIPE": "v3", "PROCESSING_KEYWORD_REVIEW_MODE": "LLM_ASSISTED",
		"PROCESSING_MIN_CLUSTER_SIZE": "7"}))
	if err != nil {
		t.Fatal(err)
	}
	want := model.DefaultProcessingParameters()
	want.AnalysisMode, want.EmbeddingProfile, want.ComposeRecipe, want.KeywordReviewMode = "none", "e5-large", "v3", "LLM_ASSISTED"
	if !reflect.DeepEqual(cfg.Defaults, want) {
		t.Fatalf("seeded = %+v, want %+v", cfg.Defaults, want)
	}
}

func TestProcessingRejectsUnknownValues(t *testing.T) {
	for name, value := range map[string]string{"PROCESSING_ENABLED": "maybe", "PROCESSING_ANALYSIS_MODE": "topics_only",
		"PROCESSING_EMBEDDING_PROFILE": "unknown", "PROCESSING_COMPOSE_RECIPE": "unknown", "PROCESSING_KEYWORD_REVIEW_MODE": "AUTO"} {
		env := map[string]string{"PROCESSING_ENABLED": "true"}
		env[name] = value
		if _, err := loadProcessing(lookupFrom(env)); err == nil || !strings.Contains(err.Error(), name) {
			t.Fatalf("%s=%s: err = %v", name, value, err)
		}
	}
}
