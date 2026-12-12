package config

import (
	"encoding/json"
	"fmt"
	"maps"
	"math"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// ProcessingConfig holds the Processing-stage parameters snapshotted into every run.
//
// Nothing has an implicit default: when PROCESSING_ENABLED is true every value except the
// optional TrendScore parameters must be set explicitly (trial values live in .env.example).
type ProcessingConfig struct {
	Enabled             bool
	MaxItemAge          time.Duration
	ClusterWindow       time.Duration
	TrendWindow         time.Duration
	BaselineWindows     int64
	CoverageStart       *time.Time
	MinClusterSize      int64
	MinSamples          int64
	UMAPNeighbors       int64
	UMAPComponents      int64
	Seed                int64
	TopicMatchThreshold float64
	// TopicMatchMode is how MATCH_TOPICS links clusters to topics: centroid (cosine of centroids,
	// TopicMatchThreshold) or shared_items (share of a cluster's items that were the topic's members).
	TopicMatchMode string
	// TopicMatchMinOverlap is the minimum share of a cluster's items from a topic in shared_items mode.
	TopicMatchMinOverlap float64
	// TopicMatchMinTopicShare requires a continuing cluster to hold at least this share of the topic's previous
	// items (ADR-0042); nil or 0 disables the two-sided continuation floor.
	TopicMatchMinTopicShare *float64
	// TopicJoinMinOverlap lets split parts join their topic (optional; nil or 0 = one-to-one matching).
	TopicJoinMinOverlap *float64
	// TopicJoinMinCos is the optional cosine guard of the join; nil leaves the worker default.
	TopicJoinMinCos *float64
	// TopicJoinMinLexCos is the optional lexical top-term cosine guard of the join (ADR-0042); nil disables it.
	TopicJoinMinLexCos *float64
	// TopicGuardMinItems turns on the merge guard (v0.7 T5, ADR-0026): a cluster holding at least this many
	// items, and TopicGuardMinShare of the cluster, from each of two or more topics hands their items back.
	// nil or 0 leaves the guard off; nil TopicGuardMinShare leaves the worker default (0.3).
	TopicGuardMinItems *int64
	TopicGuardMinShare *float64
	// TopicGuardTrendMinItems lets a topic with an open trend reclaim at least this many of its items from a
	// cluster another topic took, whatever their share (plan v0.9 3.5); nil or 0 leaves the rule off.
	TopicGuardTrendMinItems *int64
	// TopicGuardDropRemnantBelow drops unmoved remnants of a guarded cluster below this count to outliers (ADR-0042).
	TopicGuardDropRemnantBelow *int64
	// SourceMaxShare seeds the per-source share cap of SELECT_DOCUMENTS (ADR-0045); nil leaves the worker
	// default (no cap). Later changes are made in the dashboard form.
	SourceMaxShare *float64
	// QueryRelevanceMin is the optional minimum centered cosine between a keyword-search result and
	// its query; nil disables the gate.
	QueryRelevanceMin *float64
	// EmbeddingProfile is the encoder profile of the seeded configuration (plan v0.8 3.18); empty leaves
	// the worker's default profile. Later changes are made in the dashboard form.
	EmbeddingProfile string
	// ClusteringMethod selects "hdbscan" (default) or "valley_carve" (ADR-0042); empty leaves the worker default.
	ClusteringMethod string
	// Reduction, BurstMode, BurstAlpha and BurstWindowHours seed the clustering options of plan v0.8 3.3 and 3.4;
	// empty or nil leaves the worker defaults (UMAP, burst pass off, 0.01, 48 hours).
	Reduction        string
	BurstMode        string
	BurstAlpha       *float64
	BurstWindowHours *int64
	// ComposeRecipe is the compose recipe of the seeded configuration (plan v0.8 3.19); empty leaves the worker default.
	ComposeRecipe string
	// KeywordReviewMode is MANUAL or LLM_ASSISTED (plan v0.8 3.7, ADR-0034); empty leaves the worker default (MANUAL).
	KeywordReviewMode string
	// ValleyCarve seeds the valley_carve parameters (ADR-0048) from PROCESSING_VALLEY_CARVE_<KEY>; a missing variable
	// takes the worker default (model.DefaultValleyCarveParameters). Later changes are made in the dashboard form.
	ValleyCarve model.ValleyCarveParameters
	// Score holds optional TrendScore parameters keyed n_star, k_b, k_v, rho, w_b, w_v, w_s; missing keys make scores null.
	Score               map[string]float64
	MinItemsEnoughData  int64
	MinChannelsSpread   int64
	ChangeRatio         float64
	StableObservations  int64
	FallingWindowsToEnd int64
	// LifecycleV2 holds the share-based lifecycle parameters (ADR-0019).
	LifecycleV2 LifecycleV2Config
	Detection   DetectionConfig
}

// LifecycleV2Config holds the lifecycle mode and the share-based (v2) status thresholds (ADR-0019).
//
// The v2 thresholds are read in both modes so a switch between v1 and v2 is a single env change.
type LifecycleV2Config struct {
	// Mode selects the lifecycle algorithm: v1 (window counts) or v2 (24h rolling share).
	Mode string
	// DipRatio is the share drop, relative to the wave peak, that moves a trend from STABLE to FALLING.
	DipRatio float64
	// RiseRatio is the share growth, relative to the frozen pre-trend share, that confirms RISING.
	RiseRatio float64
	// EndFactor ends a trend once its share falls below EndFactor times the pre-trend share.
	EndFactor float64
	// EndPeakFraction ends a trend once its share falls below this fraction of the wave peak.
	EndPeakFraction float64
	// EndConfirmRuns is the optional consecutive FALLING runs below end_level required before ENDED; 0 = worker default (2).
	EndConfirmRuns int64
	// CandidateMaxHours dismisses a CANDIDATE that is not confirmed within this many hours.
	CandidateMaxHours int64
	// ReviveDays is how long after ENDED a re-detected topic continues the trend as a new wave; at least 1
	// because the snapshot omits zero values and the worker would read 0 as "use the default".
	ReviveDays int64
	// Anti-greedy smoothing, dwell time, grace period and wave hysteresis (plan v0.9.14 Phase 1); 0 = worker defaults.
	ShareEMAAlpha       float64
	MinActiveDwellHours int64
	MinFallingHours     int64
	WaveCooldownHours   int64
	WaveMinPeakFraction float64
}

// DetectionConfig holds the trend detection parameters (seasonal baseline and Poisson z-score).
type DetectionConfig struct {
	ZThreshold       float64
	MinItems         int64
	MinChannels      int64
	BaselineDays     int64
	MinBaselineTotal int64
	BaselineMode     string
	// GeneralScope decides what happens to topics scoped GENERAL by the LLM: allow, block or raise.
	GeneralScope string
	// GeneralZThreshold is the z threshold of GENERAL topics when GeneralScope is raise.
	GeneralZThreshold float64
	// GeneralEndAnalyses is the optional number of GENERAL analyses in a row that end an open trend; 0 = worker default.
	GeneralEndAnalyses int64
	// ContainerRule, ContainerMinProbability and ContainerMinStreak decide when a topic counts as a container
	// before its trend opens (plan v0.8 V8); optional, defaulting to latest, 0.7 and 2.
	ContainerRule           string
	ContainerMinProbability float64
	ContainerMinStreak      int64
	// SustainedEventMinItems24h and SustainedEventMinChannels24h open large multi-day EVENT topics
	// whose seasonal baseline was inflated by sustained activity; 0 = worker defaults (40, 10).
	SustainedEventMinItems24h    int64
	SustainedEventMinChannels24h int64
	// Soft cross-platform source gate (plan v0.9.14 Phase 2); 0 = worker defaults.
	SingleSourceDominance   float64
	SingleSourceMinChannels int64
	SingleSourceZBonus      float64
	// News syndication dampening / social resonance gate (plan v0.9.15 Phase 2, ADR-0055); 0 = worker defaults.
	NewsDominantShare          float64
	NewsDominantMinSocialItems int64
	NewsDominantZBonus         float64
}

// containerRules are the accepted PROCESSING_DETECTION_CONTAINER_RULE values.
var containerRules = map[string]bool{"latest": true, "confident": true}

// detectionModes are the accepted PROCESSING_DETECTION_BASELINE_MODE values.
var detectionModes = map[string]bool{"count": true, "share": true}

// generalScopes are the accepted PROCESSING_DETECTION_GENERAL_SCOPE values.
var generalScopes = map[string]bool{"allow": true, "block": true, "raise": true}

// topicMatchModes are the accepted PROCESSING_TOPIC_MATCH_MODE values.
var topicMatchModes = map[string]bool{"centroid": true, "shared_items": true}

// keywordReviewModes are the accepted PROCESSING_KEYWORD_REVIEW_MODE values.
var keywordReviewModes = map[string]bool{"MANUAL": true, "LLM_ASSISTED": true}

// lifecycleModes are the accepted PROCESSING_LIFECYCLE_MODE values.
var lifecycleModes = map[string]bool{"v1": true, "v2": true}

// ScoreKeys lists the optional TrendScore parameters in docs/trend.md order.
// k_e, w_c and w_e add engagement and platform coverage (plan v0.8 3.5); without them the v0.2 score is kept.
var ScoreKeys = []string{"n_star", "k_b", "k_v", "rho", "w_b", "w_v", "w_s", "k_e", "w_c", "w_e"}

// loadProcessing reads PROCESSING_* settings; Processing stays disabled unless PROCESSING_ENABLED is true.
func loadProcessing(lookup lookupFunc) (ProcessingConfig, error) {
	enabled, err := strconv.ParseBool(valueOrDefault(lookup, "PROCESSING_ENABLED", "false"))
	if err != nil {
		return ProcessingConfig{}, fmt.Errorf("PROCESSING_ENABLED must be true or false")
	}
	if !enabled {
		return ProcessingConfig{}, nil
	}
	p := &parser{lookup: lookup}
	cfg := ProcessingConfig{
		Enabled:              true,
		MaxItemAge:           p.hours("PROCESSING_MAX_ITEM_AGE"),
		ClusterWindow:        p.hours("PROCESSING_CLUSTER_WINDOW"),
		TrendWindow:          p.hours("PROCESSING_TREND_WINDOW"),
		BaselineWindows:      p.integer("PROCESSING_BASELINE_WINDOWS", 1),
		MinClusterSize:       p.integer("PROCESSING_MIN_CLUSTER_SIZE", 2),
		MinSamples:           p.integer("PROCESSING_MIN_SAMPLES", 1),
		UMAPNeighbors:        p.integer("PROCESSING_UMAP_NEIGHBORS", 2),
		UMAPComponents:       p.integer("PROCESSING_UMAP_COMPONENTS", 2),
		Seed:                 p.integer("PROCESSING_SEED", 0),
		TopicMatchThreshold:  p.number("PROCESSING_TOPIC_MATCH_THRESHOLD", 0, 1),
		TopicMatchMode:       valueOrDefault(lookup, "PROCESSING_TOPIC_MATCH_MODE", ""),
		TopicMatchMinOverlap: p.number("PROCESSING_TOPIC_MATCH_MIN_OVERLAP", 0, 1),
		Score:                map[string]float64{},
		MinItemsEnoughData:   p.integer("PROCESSING_MIN_ITEMS_ENOUGH_DATA", 1),
		MinChannelsSpread:    p.integer("PROCESSING_MIN_CHANNELS_SPREAD", 1),
		ChangeRatio:          p.number("PROCESSING_CHANGE_RATIO", 1, math.Inf(1)),
		StableObservations:   p.integer("PROCESSING_STABLE_OBSERVATIONS", 2),
		FallingWindowsToEnd:  p.integer("PROCESSING_FALLING_WINDOWS_TO_END", 1),
		LifecycleV2: LifecycleV2Config{
			Mode:              valueOrDefault(lookup, "PROCESSING_LIFECYCLE_MODE", ""),
			DipRatio:          p.number("PROCESSING_LIFECYCLE_DIP_RATIO", 0, 1),
			RiseRatio:         p.number("PROCESSING_LIFECYCLE_RISE_RATIO", 1, math.Inf(1)),
			EndFactor:         p.number("PROCESSING_LIFECYCLE_END_FACTOR", 0, math.Inf(1)),
			EndPeakFraction:   p.number("PROCESSING_LIFECYCLE_END_PEAK_FRACTION", 0, 1),
			EndConfirmRuns:      p.optionalInteger("PROCESSING_LIFECYCLE_END_CONFIRM_RUNS", 1),
			CandidateMaxHours:   p.integer("PROCESSING_LIFECYCLE_CANDIDATE_MAX_HOURS", 1),
			ReviveDays:          p.integer("PROCESSING_LIFECYCLE_REVIVE_DAYS", 1),
			ShareEMAAlpha:       p.optionalNumber("PROCESSING_LIFECYCLE_SHARE_EMA_ALPHA", 0, 1),
			MinActiveDwellHours: p.optionalInteger("PROCESSING_LIFECYCLE_MIN_ACTIVE_DWELL_HOURS", 0),
			MinFallingHours:     p.optionalInteger("PROCESSING_LIFECYCLE_MIN_FALLING_HOURS", 0),
			WaveCooldownHours:   p.optionalInteger("PROCESSING_LIFECYCLE_WAVE_COOLDOWN_HOURS", 0),
			WaveMinPeakFraction: p.optionalNumber("PROCESSING_LIFECYCLE_WAVE_MIN_PEAK_FRACTION", 0, 1),
		},
		Detection: DetectionConfig{
			ZThreshold:                   p.number("PROCESSING_DETECTION_Z_THRESHOLD", 0, math.Inf(1)),
			MinItems:                     p.integer("PROCESSING_DETECTION_MIN_ITEMS", 1),
			MinChannels:                  p.integer("PROCESSING_DETECTION_MIN_CHANNELS", 1),
			BaselineDays:                 p.integer("PROCESSING_DETECTION_BASELINE_DAYS", 1),
			MinBaselineTotal:             p.integer("PROCESSING_DETECTION_MIN_BASELINE_TOTAL", 1),
			BaselineMode:                 valueOrDefault(lookup, "PROCESSING_DETECTION_BASELINE_MODE", ""),
			GeneralScope:                 valueOrDefault(lookup, "PROCESSING_DETECTION_GENERAL_SCOPE", ""),
			GeneralZThreshold:            p.number("PROCESSING_DETECTION_GENERAL_Z_THRESHOLD", 0, math.Inf(1)),
			SustainedEventMinItems24h:    p.optionalInteger("PROCESSING_DETECTION_SUSTAINED_EVENT_MIN_ITEMS_24H", 1),
			SustainedEventMinChannels24h: p.optionalInteger("PROCESSING_DETECTION_SUSTAINED_EVENT_MIN_CHANNELS_24H", 1),
			SingleSourceDominance:        p.optionalNumber("PROCESSING_DETECTION_SINGLE_SOURCE_DOMINANCE", 0.5, 1),
			SingleSourceMinChannels:      p.optionalInteger("PROCESSING_DETECTION_SINGLE_SOURCE_MIN_CHANNELS", 0),
			SingleSourceZBonus:           p.optionalNumber("PROCESSING_DETECTION_SINGLE_SOURCE_Z_BONUS", 0, math.Inf(1)),
			NewsDominantShare:            p.optionalNumber("PROCESSING_DETECTION_NEWS_DOMINANT_SHARE", 0.5, 1),
			NewsDominantMinSocialItems:   p.optionalInteger("PROCESSING_DETECTION_NEWS_DOMINANT_MIN_SOCIAL_ITEMS", 0),
			NewsDominantZBonus:           p.optionalNumber("PROCESSING_DETECTION_NEWS_DOMINANT_Z_BONUS", 0, math.Inf(1)),
		},
	}
	if !detectionModes[cfg.Detection.BaselineMode] {
		p.fail(fmt.Errorf("PROCESSING_DETECTION_BASELINE_MODE must be count or share: %q", cfg.Detection.BaselineMode))
	}
	if !generalScopes[cfg.Detection.GeneralScope] {
		p.fail(fmt.Errorf("PROCESSING_DETECTION_GENERAL_SCOPE must be allow, block or raise: %q", cfg.Detection.GeneralScope))
	}
	if !topicMatchModes[cfg.TopicMatchMode] {
		p.fail(fmt.Errorf("PROCESSING_TOPIC_MATCH_MODE must be centroid or shared_items: %q", cfg.TopicMatchMode))
	}
	if !lifecycleModes[cfg.LifecycleV2.Mode] {
		p.fail(fmt.Errorf("PROCESSING_LIFECYCLE_MODE must be v1 or v2: %q", cfg.LifecycleV2.Mode))
	}
	if raw := valueOrDefault(lookup, "PROCESSING_COVERAGE_START", ""); raw != "" {
		start, parseErr := time.Parse(time.RFC3339, raw)
		if parseErr != nil {
			p.fail(fmt.Errorf("PROCESSING_COVERAGE_START must be an RFC 3339 time"))
		} else {
			start = start.UTC()
			cfg.CoverageStart = &start
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_TOPIC_MATCH_MIN_TOPIC_SHARE", ""); raw != "" {
		value, parseErr := strconv.ParseFloat(raw, 64)
		if parseErr != nil || math.IsNaN(value) || value < 0 || value > 1 {
			p.fail(fmt.Errorf("PROCESSING_TOPIC_MATCH_MIN_TOPIC_SHARE must be a number in [0, 1]: %q", raw))
		} else {
			cfg.TopicMatchMinTopicShare = &value
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_TOPIC_JOIN_MIN_OVERLAP", ""); raw != "" {
		value, parseErr := strconv.ParseFloat(raw, 64)
		if parseErr != nil || math.IsNaN(value) || value < 0 || value > 1 {
			p.fail(fmt.Errorf("PROCESSING_TOPIC_JOIN_MIN_OVERLAP must be a number in [0, 1]: %q", raw))
		} else {
			cfg.TopicJoinMinOverlap = &value
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_TOPIC_JOIN_MIN_COS", ""); raw != "" {
		value, parseErr := strconv.ParseFloat(raw, 64)
		if parseErr != nil || math.IsNaN(value) || value < -1 || value > 1 {
			p.fail(fmt.Errorf("PROCESSING_TOPIC_JOIN_MIN_COS must be a number in [-1, 1]: %q", raw))
		} else {
			cfg.TopicJoinMinCos = &value
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_TOPIC_JOIN_MIN_LEX_COS", ""); raw != "" {
		value, parseErr := strconv.ParseFloat(raw, 64)
		if parseErr != nil || math.IsNaN(value) || value < 0 || value > 1 {
			p.fail(fmt.Errorf("PROCESSING_TOPIC_JOIN_MIN_LEX_COS must be a number in [0, 1]: %q", raw))
		} else {
			cfg.TopicJoinMinLexCos = &value
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_CLUSTERING_METHOD", ""); raw != "" {
		if raw != "hdbscan" && raw != "valley_carve" {
			p.fail(fmt.Errorf("PROCESSING_CLUSTERING_METHOD must be hdbscan or valley_carve: %q", raw))
		} else {
			cfg.ClusteringMethod = raw
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_EMBEDDING_PROFILE", ""); raw != "" {
		if !slices.Contains(model.LoadEmbeddingProfiles().Names, raw) {
			p.fail(fmt.Errorf("PROCESSING_EMBEDDING_PROFILE must be one of %s: %q",
				strings.Join(model.LoadEmbeddingProfiles().Names, ", "), raw))
		} else {
			cfg.EmbeddingProfile = raw
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_REDUCTION", ""); raw != "" {
		if raw != "umap" && raw != "pca" && raw != "none" {
			p.fail(fmt.Errorf("PROCESSING_REDUCTION must be umap, pca or none: %q", raw))
		} else {
			cfg.Reduction = raw
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_BURST_MODE", ""); raw != "" {
		if raw != "off" && raw != "on" {
			p.fail(fmt.Errorf("PROCESSING_BURST_MODE must be off or on: %q", raw))
		} else {
			cfg.BurstMode = raw
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_BURST_ALPHA", ""); raw != "" {
		value, parseErr := strconv.ParseFloat(raw, 64)
		if parseErr != nil || math.IsNaN(value) || value <= 0 || value > 1 {
			p.fail(fmt.Errorf("PROCESSING_BURST_ALPHA must be a number in (0, 1]: %q", raw))
		} else {
			cfg.BurstAlpha = &value
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_SOURCE_MAX_SHARE", ""); raw != "" {
		value, parseErr := strconv.ParseFloat(raw, 64)
		if parseErr != nil || math.IsNaN(value) || value < 0.2 || value > 1 {
			p.fail(fmt.Errorf("PROCESSING_SOURCE_MAX_SHARE must be a number in [0.2, 1]: %q", raw))
		} else {
			cfg.SourceMaxShare = &value
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_BURST_WINDOW_HOURS", ""); raw != "" {
		value, parseErr := strconv.ParseInt(raw, 10, 64)
		if parseErr != nil || value < 1 || value > 168 {
			p.fail(fmt.Errorf("PROCESSING_BURST_WINDOW_HOURS must be an integer in [1, 168]: %q", raw))
		} else {
			cfg.BurstWindowHours = &value
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_COMPOSE_RECIPE", ""); raw != "" {
		if !slices.Contains(model.LoadComposeRecipes().Names, raw) {
			p.fail(fmt.Errorf("PROCESSING_COMPOSE_RECIPE must be one of %s: %q", strings.Join(model.LoadComposeRecipes().Names, ", "), raw))
		} else {
			cfg.ComposeRecipe = raw
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_KEYWORD_REVIEW_MODE", ""); raw != "" {
		if !keywordReviewModes[raw] {
			p.fail(fmt.Errorf("PROCESSING_KEYWORD_REVIEW_MODE must be MANUAL or LLM_ASSISTED: %q", raw))
		} else {
			cfg.KeywordReviewMode = raw
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_TOPIC_GUARD_MIN_ITEMS", ""); raw != "" {
		value, parseErr := strconv.ParseInt(raw, 10, 64)
		if parseErr != nil || value < 0 || value > 5000 {
			p.fail(fmt.Errorf("PROCESSING_TOPIC_GUARD_MIN_ITEMS must be a whole number in [0, 5000]: %q", raw))
		} else {
			cfg.TopicGuardMinItems = &value
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_TOPIC_GUARD_MIN_SHARE", ""); raw != "" {
		value, parseErr := strconv.ParseFloat(raw, 64)
		if parseErr != nil || math.IsNaN(value) || value <= 0 || value > 1 {
			p.fail(fmt.Errorf("PROCESSING_TOPIC_GUARD_MIN_SHARE must be a number in (0, 1]: %q", raw))
		} else {
			cfg.TopicGuardMinShare = &value
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_TOPIC_GUARD_TREND_MIN_ITEMS", ""); raw != "" {
		value, parseErr := strconv.ParseInt(raw, 10, 64)
		if parseErr != nil || value < 0 || value > 5000 {
			p.fail(fmt.Errorf("PROCESSING_TOPIC_GUARD_TREND_MIN_ITEMS must be a whole number in [0, 5000]: %q", raw))
		} else {
			cfg.TopicGuardTrendMinItems = &value
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_TOPIC_GUARD_DROP_REMNANT_BELOW", ""); raw != "" {
		value, parseErr := strconv.ParseInt(raw, 10, 64)
		if parseErr != nil || value < 0 || value > 5000 {
			p.fail(fmt.Errorf("PROCESSING_TOPIC_GUARD_DROP_REMNANT_BELOW must be a whole number in [0, 5000]: %q", raw))
		} else {
			cfg.TopicGuardDropRemnantBelow = &value
		}
	}
	if raw := valueOrDefault(lookup, "PROCESSING_DETECTION_GENERAL_END_ANALYSES", ""); raw != "" {
		value, parseErr := strconv.ParseInt(raw, 10, 64)
		if parseErr != nil || value < 1 || value > 10 {
			p.fail(fmt.Errorf("PROCESSING_DETECTION_GENERAL_END_ANALYSES must be a whole number in [1, 10]: %q", raw))
		} else {
			cfg.Detection.GeneralEndAnalyses = value
		}
	}
	cfg.Detection.ContainerRule = valueOrDefault(lookup, "PROCESSING_DETECTION_CONTAINER_RULE", "latest")
	if !containerRules[cfg.Detection.ContainerRule] {
		p.fail(fmt.Errorf("PROCESSING_DETECTION_CONTAINER_RULE must be latest or confident: %q", cfg.Detection.ContainerRule))
	}
	raw := valueOrDefault(lookup, "PROCESSING_DETECTION_CONTAINER_MIN_PROBABILITY", "0.7")
	if value, parseErr := strconv.ParseFloat(raw, 64); parseErr != nil || math.IsNaN(value) || value < 0.5 || value > 1 {
		p.fail(fmt.Errorf("PROCESSING_DETECTION_CONTAINER_MIN_PROBABILITY must be a number in [0.5, 1]: %q", raw))
	} else {
		cfg.Detection.ContainerMinProbability = value
	}
	raw = valueOrDefault(lookup, "PROCESSING_DETECTION_CONTAINER_MIN_STREAK", "2")
	if value, parseErr := strconv.ParseInt(raw, 10, 64); parseErr != nil || value < 1 || value > 10 {
		p.fail(fmt.Errorf("PROCESSING_DETECTION_CONTAINER_MIN_STREAK must be a whole number in [1, 10]: %q", raw))
	} else {
		cfg.Detection.ContainerMinStreak = value
	}
	if raw := valueOrDefault(lookup, "PROCESSING_QUERY_RELEVANCE_MIN", ""); raw != "" {
		value, parseErr := strconv.ParseFloat(raw, 64)
		if parseErr != nil || math.IsNaN(value) || value < -1 || value > 1 {
			p.fail(fmt.Errorf("PROCESSING_QUERY_RELEVANCE_MIN must be a number in [-1, 1]: %q", raw))
		} else {
			cfg.QueryRelevanceMin = &value
		}
	}
	cfg.ValleyCarve = p.valleyCarve()
	for _, key := range ScoreKeys {
		name := "PROCESSING_SCORE_" + strings.ToUpper(key)
		if raw := valueOrDefault(lookup, name, ""); raw != "" {
			value, parseErr := strconv.ParseFloat(raw, 64)
			if parseErr != nil || math.IsNaN(value) || math.IsInf(value, 0) || value < 0 {
				p.fail(fmt.Errorf("%s must be a non-negative number", name))
				continue
			}
			cfg.Score[key] = value
		}
	}
	if p.err != nil {
		return ProcessingConfig{}, p.err
	}
	return cfg, cfg.validate()
}

// validate mirrors the worker's ProcessingParameters rules so bad values fail at startup, not mid-run.
func (c ProcessingConfig) validate() error {
	if c.ClusterWindow > c.MaxItemAge {
		return fmt.Errorf("PROCESSING_CLUSTER_WINDOW must not exceed PROCESSING_MAX_ITEM_AGE")
	}
	if c.TrendWindow*time.Duration(c.BaselineWindows+1) > c.ClusterWindow {
		return fmt.Errorf("PROCESSING_TREND_WINDOW * (PROCESSING_BASELINE_WINDOWS + 1) must fit in PROCESSING_CLUSTER_WINDOW")
	}
	// Detection compares a window with the same slot on earlier days, so windows must tile a day.
	if c.TrendWindow <= 0 || (24*time.Hour)%c.TrendWindow != 0 {
		return fmt.Errorf("PROCESSING_TREND_WINDOW must divide 24h")
	}
	if time.Duration(c.Detection.BaselineDays)*24*time.Hour+c.TrendWindow > c.ClusterWindow {
		return fmt.Errorf("PROCESSING_DETECTION_BASELINE_DAYS * 24h + PROCESSING_TREND_WINDOW must fit in PROCESSING_CLUSTER_WINDOW")
	}
	for _, key := range []string{"n_star", "k_b", "k_v", "k_e"} {
		if value, ok := c.Score[key]; ok && value <= 0 {
			return fmt.Errorf("PROCESSING_SCORE_%s must be positive", strings.ToUpper(key))
		}
	}
	if rho, ok := c.Score["rho"]; ok && rho > 1 {
		return fmt.Errorf("PROCESSING_SCORE_RHO must be between 0 and 1")
	}
	wb, okB := c.Score["w_b"]
	wv, okV := c.Score["w_v"]
	ws, okS := c.Score["w_s"]
	wc, okC := c.Score["w_c"]
	we, okE := c.Score["w_e"]
	switch {
	case okB && okV && okS && okC && okE:
		if math.Abs(wb+wv+ws+wc+we-1) > 1e-6 {
			return fmt.Errorf("PROCESSING_SCORE_W_B + W_V + W_S + W_C + W_E must equal 1")
		}
	case okB && okV && okS && !okC && !okE && math.Abs(wb+wv+ws-1) > 1e-6:
		return fmt.Errorf("PROCESSING_SCORE_W_B + W_V + W_S must equal 1")
	}
	return nil
}

// parser collects the first error while reading required values.
type parser struct {
	lookup lookupFunc
	err    error
}

// fail records the first error.
func (p *parser) fail(err error) {
	if p.err == nil {
		p.err = err
	}
}

// valleyCarve reads PROCESSING_VALLEY_CARVE_<KEY> for every model.ValleyCarveFields entry, validated against the
// field's range or options; a missing variable keeps the default.
func (p *parser) valleyCarve() model.ValleyCarveParameters {
	defaults := model.DefaultValleyCarveParameters()
	values := make(map[string]any, len(model.ValleyCarveFields))
	for _, f := range model.ValleyCarveFields {
		name := ValleyCarveEnvName(f.Key)
		raw := valueOrDefault(p.lookup, name, "")
		if raw == "" {
			continue
		}
		var value any = raw
		if f.Kind != "enum" {
			number, err := strconv.ParseFloat(raw, 64)
			if err != nil {
				p.fail(fmt.Errorf("%s must be a number: %q", name, raw))
				continue
			}
			value = number
		}
		checked, err := model.ValidateConfigValue(f, value)
		if err != nil {
			p.fail(fmt.Errorf("%s %s: %q", name, err, raw))
			continue
		}
		values[f.Key] = checked
	}
	if len(values) == 0 {
		return defaults
	}
	base, err := json.Marshal(defaults)
	if err != nil {
		p.fail(fmt.Errorf("encode valley_carve defaults: %w", err))
		return defaults
	}
	merged := map[string]any{}
	if err := json.Unmarshal(base, &merged); err != nil {
		p.fail(fmt.Errorf("decode valley_carve defaults: %w", err))
		return defaults
	}
	flat := make(map[string]any, len(merged))
	for key, value := range merged {
		flat["valley_carve."+key] = value
	}
	maps.Copy(flat, values)
	parameters, err := model.ValleyCarveFromValues(flat)
	if err != nil {
		p.fail(err)
		return defaults
	}
	return parameters
}

// ValleyCarveEnvName returns the environment variable of a `valley_carve.<key>` field, e.g.
// PROCESSING_VALLEY_CARVE_MIN_TOPIC_SIZE.
func ValleyCarveEnvName(key string) string {
	return "PROCESSING_" + strings.ToUpper(strings.ReplaceAll(key, ".", "_"))
}

// hours reads a required positive duration made of whole hours.
func (p *parser) hours(key string) time.Duration {
	raw, err := parseRequiredString(p.lookup, key)
	if err != nil {
		p.fail(err)
		return 0
	}
	value, err := time.ParseDuration(raw)
	if err != nil || value <= 0 || value%time.Hour != 0 {
		p.fail(fmt.Errorf("%s must be a positive whole number of hours, e.g. 6h: %q", key, raw))
		return 0
	}
	return value
}

// integer reads a required integer of at least minimum.
func (p *parser) integer(key string, minimum int64) int64 {
	raw, err := parseRequiredString(p.lookup, key)
	if err != nil {
		p.fail(err)
		return 0
	}
	value, err := strconv.ParseInt(raw, 10, 64)
	if err != nil || value < minimum {
		p.fail(fmt.Errorf("%s must be an integer >= %d: %q", key, minimum, raw))
		return 0
	}
	return value
}

// optionalInteger reads an optional integer of at least minimum, returning 0 when unset.
func (p *parser) optionalInteger(key string, minimum int64) int64 {
	raw := valueOrDefault(p.lookup, key, "")
	if raw == "" {
		return 0
	}
	value, err := strconv.ParseInt(raw, 10, 64)
	if err != nil || value < minimum {
		p.fail(fmt.Errorf("%s must be an integer >= %d: %q", key, minimum, raw))
		return 0
	}
	return value
}

// optionalNumber reads an optional number in [low, high], returning 0 when unset.
func (p *parser) optionalNumber(key string, low, high float64) float64 {
	raw := valueOrDefault(p.lookup, key, "")
	if raw == "" {
		return 0
	}
	value, err := strconv.ParseFloat(raw, 64)
	if err != nil || math.IsNaN(value) || value < low || value > high {
		p.fail(fmt.Errorf("%s must be between %g and %g: %q", key, low, high, raw))
		return 0
	}
	return value
}

// number reads a required number in (low, high] (high may be +Inf).
func (p *parser) number(key string, low, high float64) float64 {
	raw, err := parseRequiredString(p.lookup, key)
	if err != nil {
		p.fail(err)
		return 0
	}
	value, err := strconv.ParseFloat(raw, 64)
	if err != nil || math.IsNaN(value) || value <= low || value > high {
		p.fail(fmt.Errorf("%s must be a number in (%g, %g]: %q", key, low, high, raw))
		return 0
	}
	return value
}
