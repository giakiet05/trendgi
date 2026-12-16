package model

import (
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"reflect"
	"slices"
	"strings"
	"time"
)

// ErrConfigRevisionConflict reports a processing config update based on a stale revision.
var ErrConfigRevisionConflict = errors.New("processing config revision conflict")

// ConfigField describes one processing parameter the dashboard may edit (v0.5 plan Q3).
//
// Key is the parameter's path in the run snapshot, e.g. `detection.z_threshold`. VisibleWhen maps other keys to
// the value they must hold for the form to show this field (ADR-0048); a hidden field keeps its stored value and
// PUT still accepts it, so switching the clustering method back and forth loses nothing. Subgroup names a
// collapsible section inside the group.
type ConfigField struct {
	Key         string            `json:"key"`
	Group       string            `json:"group"`
	Subgroup    string            `json:"subgroup,omitempty"`
	Label       string            `json:"label"`
	Description string            `json:"description"`
	Kind        string            `json:"kind"` // integer, number, enum or multiselect
	Min         *float64          `json:"min,omitempty"`
	Max         *float64          `json:"max,omitempty"`
	Options     []string          `json:"options,omitempty"`
	VisibleWhen map[string]string `json:"visible_when,omitempty"`
}

// ProcessingConfig is the current processing configuration new runs snapshot.
type ProcessingConfig struct {
	Revision   int64                `bson:"revision" json:"revision"`
	Parameters ProcessingParameters `bson:"parameters" json:"parameters"`
	UpdatedAt  time.Time            `bson:"updated_at" json:"updated_at"`
	// Note is the reason given with the last change; empty for the version seeded from the environment.
	Note string `bson:"note" json:"note"`
}

// ConfigChange is one changed parameter of a config revision.
type ConfigChange struct {
	Key    string `bson:"key" json:"key"`
	Before any    `bson:"before" json:"before"`
	After  any    `bson:"after" json:"after"`
}

// ConfigRevision is one entry of the processing config history.
type ConfigRevision struct {
	ID       string         `bson:"_id" json:"id"`
	Revision int64          `bson:"revision" json:"revision"`
	Changes  []ConfigChange `bson:"changes" json:"changes"`
	Note     string         `bson:"note" json:"note"`
	At       time.Time      `bson:"at" json:"at"`
}

// rangeOf returns pointers for a field's bounds.
func rangeOf(min, max float64) (*float64, *float64) { return &min, &max }

// field builds a numeric field description.
func field(key, group, label, kind, description string, min, max float64) ConfigField {
	lo, hi := rangeOf(min, max)
	return ConfigField{Key: key, Group: group, Label: label, Kind: kind, Description: description, Min: lo, Max: hi}
}

// choice builds an enum field description.
func choice(key, group, label, description string, options ...string) ConfigField {
	return ConfigField{Key: key, Group: group, Label: label, Kind: "enum", Description: description, Options: options}
}

// ConfigFields lists the editable parameters with their accepted ranges, grouped as the form shows them.
//
// The encoder is chosen by embedding profile: vectors are keyed by encoder identity, so switching profiles
// never invalidates cached vectors of another profile. LLM provider settings stay in the Processor environment and
// the v0.2 TrendScore weights are retired, so neither is listed.
var ConfigFields = slices.Concat([]ConfigField{
	choice("analysis_mode", "analysis", "LLM analysis", "none skips topic and trend analysis; topics_only analyzes topics; full analyzes both. Trend detection still runs in every mode.", "none", "topics_only", "full"),
	{Key: "data_sources", Group: "data", Label: "Sources", Description: "Sources included in discovery and trend statistics. Omitted means every source; select at least one.", Kind: "multiselect", Options: []string{"threads", "tiktok", "youtube", "news", "facebook"}},
	choice("discovery_scope", "data", "Discovery scope", "all includes every discovery; seed_only excludes items discovered only through keywords.", "all", "seed_only"),
	field("source_max_share", "data", "Source share cap", "number", "Largest share of a run's documents one source may keep; the excess of the largest sources is dropped by a stable per-post hash so clustering is not dominated by one platform. 1 turns the cap off (ADR-0045).", 0.2, 1),
	choice("keyword_review_mode", "keywords", "Keyword review", "MANUAL: admins decide proposals alone. LLM_ASSISTED: the LLM scores each new proposal with a reason, the Proposals page sorts by that score, and admins still decide (ADR-0034).", "MANUAL", "LLM_ASSISTED"),
	choice("compose_recipe", "embedding", "Compose recipe", "Which document parts are joined into the embedded text and how long each may be (trend_contracts/compose_recipes.json, ADR-0035). A new recipe encodes the cluster window again under its own vectors.", LoadComposeRecipes().Names...),
	choice("embedding_profile", "embedding", "Embedding profile", "Encoder of the run (trend_contracts/embedding_profiles.json). A new profile encodes the cluster window again; existing topics are not continued unless rekey-topics moves them.", LoadEmbeddingProfiles().Names...),
	field("max_item_age_hours", "clustering", "Item age limit (hours)", "integer", "Items older than this are not clustered.", 1, 2160),
	field("cluster_window_hours", "clustering", "Cluster window (hours)", "integer", "How far back each run clusters documents.", 1, 2160),
	choice("clustering_method", "clustering", "Clustering method", "hdbscan: UMAP + HDBSCAN (legacy). valley_carve: two-scale density-valley graph clustering on centered 1024-D embeddings + TF-IDF SNN graph (ADR-0042). The fields below follow the chosen method; the other method's values are kept.", "hdbscan", "valley_carve"),
	hdbscanOnly(field("min_cluster_size", "clustering", "Minimum cluster size", "integer", "HDBSCAN min_cluster_size: smaller groups become outliers.", 2, 5000)),
	hdbscanOnly(choice("reduction", "clustering", "Dimension reduction", "Space HDBSCAN clusters in: UMAP to the components below (default), PCA to the same number of dimensions, or the raw embeddings.", "umap", "pca", "none")),
	hdbscanOnly(choice("burst_mode", "clustering", "Burst pass", "A second HDBSCAN over outliers and the recent window with a small, volume-scaled minimum size, so a small event that bursts within a day gets its own cluster (ADR-0036).", "off", "on")),
	hdbscanOnly(field("burst_alpha", "clustering", "Burst pass size factor", "number", "Burst min_cluster_size = this x documents in the burst window, kept between 15 and 40.", 0.001, 0.2)),
	hdbscanOnly(field("burst_window_hours", "clustering", "Burst window (hours)", "integer", "Recent documents the burst pass adds to the outliers.", 6, 168)),
	hdbscanOnly(field("min_samples", "clustering", "Minimum samples", "integer", "HDBSCAN min_samples: higher is more conservative.", 1, 500)),
	hdbscanOnly(field("umap_neighbors", "clustering", "UMAP neighbours", "integer", "Local neighbourhood size of the projection.", 2, 200)),
	hdbscanOnly(field("umap_components", "clustering", "UMAP components", "integer", "Dimensions after projection.", 2, 100)),
	field("seed", "clustering", "Random seed", "integer", "Keeps clustering reproducible between runs.", 0, math.MaxInt32),
}, ValleyCarveFields, []ConfigField{
	choice("topic_match_mode", "matching", "Match mode", "shared_items links clusters to topics by shared posts (ADR-0018); centroid uses cosine of centres.", "shared_items", "centroid"),
	field("topic_match_min_overlap", "matching", "Minimum shared posts", "number", "Share of a cluster's posts that must have been the topic's members (shared_items).", 0.01, 1),
	field("topic_match_min_topic_share", "matching", "Minimum topic share", "number", "Share of a topic's previous posts a cluster must keep to inherit its ID; 0 disables it (ADR-0042).", 0, 1),
	field("topic_join_min_overlap", "matching", "Split join overlap", "number", "A split part joins its topic when this share of its posts were the topic's members; 0 keeps matching one-to-one (v0.7 round 3).", 0, 1),
	field("topic_join_min_cos", "matching", "Split join cosine", "number", "Minimum centred cosine between a joining part and the part that kept the topic.", -1, 1),
	field("topic_join_min_lex_cos", "matching", "Split join lexical cosine", "number", "Minimum lexical top-term cosine between a joining part and the kept cluster (ADR-0042).", 0, 1),
	field("topic_guard_min_items", "matching", "Merge guard posts", "integer", "A cluster holding at least this many posts of each of two or more topics hands them back instead of merging the topics; 0 turns the guard off (v0.7 T5).", 0, 5000),
	field("topic_guard_min_share", "matching", "Merge guard share", "number", "Each merged topic must also hold this share of the cluster.", 0.01, 1),
	field("topic_guard_trend_min_items", "matching", "Merge guard trend posts", "integer", "A topic with an open trend that holds at least this many posts of a cluster another topic took gets them back, whatever its share; 0 turns the rule off (v0.9 3.5).", 0, 5000),
	field("topic_guard_drop_remnant_below", "matching", "Merge guard drop remnant", "integer", "Drop unmoved remnants of a guarded cluster below this many posts to outliers; 0 keeps remnants (ADR-0042).", 0, 5000),
	field("topic_match_threshold", "matching", "Centroid threshold", "number", "Minimum cosine between centres (centroid mode).", 0, 1),
	field("trend_window_hours", "detection", "Observation window (hours)", "integer", "Width of each counted window.", 1, 168),
	field("baseline_windows", "detection", "Baseline windows", "integer", "Earlier windows kept for comparison.", 1, 120),
	field("detection.z_threshold", "detection", "z threshold", "number", "How far above its seasonal baseline a topic must be to open a trend.", 0.5, 50),
	field("detection.min_items", "detection", "Minimum posts", "integer", "Posts a window needs before it can open a trend.", 1, 100000),
	field("detection.min_channels", "detection", "Minimum channels", "integer", "Independent channels a window needs.", 1, 100),
	field("detection.baseline_days", "detection", "Baseline days", "integer", "Days of the same hour used as the seasonal baseline.", 1, 60),
	field("detection.min_baseline_total", "detection", "Minimum baseline total", "integer", "Posts the baseline needs before z is trusted.", 0, 1000000),
	choice("detection.baseline_mode", "detection", "Baseline signal", "share compares each topic's share of all posts; count compares raw counts.", "share", "count"),
	choice("detection.general_scope", "detection", "GENERAL topics", "block: never open trends for topics the LLM scoped GENERAL; raise: use the higher threshold below; allow: treat like events.", "block", "raise", "allow"),
	field("detection.general_end_analyses", "detection", "GENERAL analyses to end", "integer", "Under block, an open trend ends after this many GENERAL analyses of its topic in a row.", 1, 10),
	field("detection.general_z_threshold", "detection", "GENERAL z threshold", "number", "z threshold for GENERAL topics when the setting above is raise.", 0.5, 50),
	choice("detection.container_rule", "detection", "Container topics", "When a topic counts as GENERAL before its trend opened, so the trend ends at the first GENERAL again. latest: the newest analysis decides; confident: it also needs the probability or streak below.", "latest", "confident"),
	field("detection.container_min_probability", "detection", "Container GENERAL probability", "number", "Under confident, one GENERAL analysis with at least this probability makes a container.", 0.5, 1),
	field("detection.container_min_streak", "detection", "Container GENERAL streak", "integer", "Under confident, this many GENERAL analyses in a row make a container.", 1, 10),
	field("detection.sustained_event_min_items_24h", "detection", "Sustained EVENT min posts (24h)", "integer", "Minimum 24h posts for an LLM-confirmed EVENT to open even when multi-day activity inflated its baseline.", 1, 100000),
	field("detection.sustained_event_min_channels_24h", "detection", "Sustained EVENT min channels (24h)", "integer", "Minimum independent 24h channels for an LLM-confirmed EVENT to open via the sustained-event gate.", 1, 1000),
	field("detection.single_source_dominance", "detection", "Single-source dominance share", "number", "Share of posts from one platform above which stricter single-source gates apply (plan v0.9.14).", 0.51, 1),
	field("detection.single_source_min_channels", "detection", "Single-source min channels", "integer", "Minimum independent channels required when a topic is dominated by one platform; 0 disables.", 0, 100),
	field("detection.single_source_z_bonus", "detection", "Single-source z bonus", "number", "Additional z-score margin required when a topic is dominated by one platform; 0 disables.", 0, 20),
	field("detection.news_dominant_share", "detection", "News-dominant share", "number", "Share of news posts above which the social resonance gate applies (plan v0.9.15, ADR-0055).", 0.51, 1),
	field("detection.news_dominant_min_social_items", "detection", "News-dominant min social posts", "integer", "Minimum non-news social posts in the window to exempt a news-dominated topic from the extra z margin.", 0, 100),
	field("detection.news_dominant_z_bonus", "detection", "News-dominant z bonus", "number", "Additional z-score margin when news dominates without social resonance; 0 disables.", 0, 20),
	choice("lifecycle.mode", "lifecycle", "Lifecycle", "v2: 24-hour share with waves (ADR-0019); v1: window counts.", "v2", "v1"),
	field("lifecycle.rise_ratio", "lifecycle", "Rise ratio", "number", "Share growth over the pre-trend share that confirms RISING.", 1, 20),
	field("lifecycle.dip_ratio", "lifecycle", "Dip ratio", "number", "Share relative to the wave peak that moves STABLE to FALLING.", 0.05, 0.99),
	field("lifecycle.end_factor", "lifecycle", "End factor", "number", "Ends a trend once its share is below this multiple of the pre-trend share.", 1, 50),
	field("lifecycle.end_peak_fraction", "lifecycle", "End peak fraction", "number", "Ends a trend once its share is below this fraction of the wave peak.", 0.01, 0.9),
	field("lifecycle.end_confirm_runs", "lifecycle", "End confirmation runs", "integer", "Consecutive FALLING evaluations below end_level required before ENDED.", 1, 20),
	field("lifecycle.candidate_max_hours", "lifecycle", "Candidate limit (hours)", "integer", "Dismisses a CANDIDATE not confirmed within this time.", 1, 336),
	field("lifecycle.revive_days", "lifecycle", "Revive window (days)", "integer", "A topic detected again within this many days after ENDED continues as a new wave.", 1, 90),
	field("lifecycle.share_ema_alpha", "lifecycle", "Share EMA alpha", "number", "EMA smoothing factor on 24h share (1.0 disables smoothing; 0.6 dampens diurnal noise).", 0.05, 1),
	field("lifecycle.min_active_dwell_hours", "lifecycle", "Min active dwell (hours)", "integer", "Minimum hours in RISING/STABLE before allowed to transition to FALLING; 0 disables.", 0, 168),
	field("lifecycle.min_falling_hours", "lifecycle", "Min falling grace (hours)", "integer", "Minimum hours in FALLING before ENDED is allowed (grace period); 0 disables.", 0, 168),
	field("lifecycle.wave_cooldown_hours", "lifecycle", "Wave cooldown (hours)", "integer", "Minimum hours since the previous wave peak before a new wave can start; 0 disables.", 0, 336),
	field("lifecycle.wave_min_peak_fraction", "lifecycle", "Wave min peak fraction", "number", "Minimum share relative to the historical peak required to start a new wave; 0 disables.", 0, 0.99),
	field("lifecycle.max_waves", "lifecycle", "Max waves", "integer", "Maximum number of waves a trend may open before further revivals stop; 0 disables.", 0, 20),
	field("lifecycle.min_items_enough_data", "lifecycle", "Minimum posts (v1)", "integer", "v1 only: posts a window needs to count.", 1, 100000),
	field("lifecycle.min_channels_spread", "lifecycle", "Minimum channels (v1)", "integer", "v1 only: channels a window needs to count.", 1, 100),
	field("lifecycle.change_ratio", "lifecycle", "Change ratio (v1)", "number", "v1 only: window-over-window change for RISING or FALLING.", 1, 20),
	field("lifecycle.stable_observations", "lifecycle", "Stable observations (v1)", "integer", "v1 only: windows without change before STABLE.", 1, 100),
	field("lifecycle.falling_windows_to_end", "lifecycle", "Falling windows to end (v1)", "integer", "v1 only: falling windows before ENDED.", 1, 100),
})

// configField finds a field by key.
func configField(key string) (ConfigField, bool) {
	index := slices.IndexFunc(ConfigFields, func(f ConfigField) bool { return f.Key == key })
	if index < 0 {
		return ConfigField{}, false
	}
	return ConfigFields[index], true
}

// parametersMap renders parameters as nested JSON maps so dotted keys can be read and written.
func parametersMap(parameters ProcessingParameters) (map[string]any, error) {
	if parameters.AnalysisMode == "" {
		parameters.AnalysisMode = "full"
	}
	if parameters.DiscoveryScope == "" {
		parameters.DiscoveryScope = "all"
	}
	if parameters.Detection == nil {
		parameters.Detection = &DetectionParameters{}
	}
	if parameters.Detection.SustainedEventMinItems24h == 0 {
		parameters.Detection.SustainedEventMinItems24h = 40
	}
	if parameters.Detection.SustainedEventMinChannels24h == 0 {
		parameters.Detection.SustainedEventMinChannels24h = 10
	}
	if parameters.Detection.SingleSourceDominance == 0 {
		parameters.Detection.SingleSourceDominance = 0.90
	}
	if parameters.Detection.NewsDominantShare == 0 {
		parameters.Detection.NewsDominantShare = 0.70
	}
	if parameters.Lifecycle.EndConfirmRuns == 0 {
		parameters.Lifecycle.EndConfirmRuns = 2
	}
	if parameters.Lifecycle.ShareEMAAlpha == 0 {
		parameters.Lifecycle.ShareEMAAlpha = 1.0
	}
	if parameters.ClusteringMethod == "" {
		// The worker's default; the form needs a concrete method to decide which fields to show.
		parameters.ClusteringMethod = clusteringHDBSCAN
	}
	if parameters.ValleyCarve == nil {
		// Snapshots made before v0.9.7 ran with these values; a partial block would zero the rest.
		defaults := DefaultValleyCarveParameters()
		parameters.ValleyCarve = &defaults
	}
	data, err := json.Marshal(parameters)
	if err != nil {
		return nil, fmt.Errorf("encode processing parameters: %w", err)
	}
	var values map[string]any
	if err := json.Unmarshal(data, &values); err != nil {
		return nil, fmt.Errorf("decode processing parameters: %w", err)
	}
	return values, nil
}

// lookup reads a dotted key from nested maps; a missing key (omitted zero value) reads as nil.
func lookup(values map[string]any, key string) any {
	parts := strings.Split(key, ".")
	current := values
	for _, part := range parts[:len(parts)-1] {
		next, _ := current[part].(map[string]any)
		if next == nil {
			return nil
		}
		current = next
	}
	return current[parts[len(parts)-1]]
}

// assign writes a dotted key into nested maps, creating intermediate maps.
func assign(values map[string]any, key string, value any) {
	parts := strings.Split(key, ".")
	current := values
	for _, part := range parts[:len(parts)-1] {
		next, _ := current[part].(map[string]any)
		if next == nil {
			next = map[string]any{}
			current[part] = next
		}
		current = next
	}
	current[parts[len(parts)-1]] = value
}

// ConfigValues returns the editable parameters as a flat key → value map.
func ConfigValues(parameters ProcessingParameters) (map[string]any, error) {
	values, err := parametersMap(parameters)
	if err != nil {
		return nil, err
	}
	flat := make(map[string]any, len(ConfigFields))
	for _, f := range ConfigFields {
		flat[f.Key] = lookup(values, f.Key)
		if f.Kind == "multiselect" && flat[f.Key] == nil {
			flat[f.Key] = slices.Clone(f.Options)
		}
	}
	return flat, nil
}

// checkValue validates a field value and returns a number, enum or sorted unique string list.
func checkValue(f ConfigField, value any) (any, error) {
	switch f.Kind {
	case "multiselect":
		list := reflect.ValueOf(value)
		if !list.IsValid() || list.Kind() != reflect.Slice || list.Len() == 0 {
			return nil, errors.New("must select at least one source")
		}
		selected := make([]string, 0, list.Len())
		for index := range list.Len() {
			text, ok := list.Index(index).Interface().(string)
			if !ok || !slices.Contains(f.Options, text) {
				return nil, fmt.Errorf("must contain only %s", strings.Join(f.Options, ", "))
			}
			selected = append(selected, text)
		}
		slices.Sort(selected)
		for index := 1; index < len(selected); index++ {
			if selected[index] == selected[index-1] {
				return nil, errors.New("must not contain duplicate sources")
			}
		}
		return selected, nil
	case "enum":
		text, ok := value.(string)
		if !ok || !slices.Contains(f.Options, text) {
			return nil, fmt.Errorf("must be one of %s", strings.Join(f.Options, ", "))
		}
		return text, nil
	default:
		number, ok := value.(float64)
		if !ok || math.IsNaN(number) || math.IsInf(number, 0) {
			return nil, errors.New("must be a number")
		}
		if f.Kind == "integer" && number != math.Trunc(number) {
			return nil, errors.New("must be a whole number")
		}
		if number < *f.Min || number > *f.Max {
			return nil, fmt.Errorf("must be between %g and %g", *f.Min, *f.Max)
		}
		return number, nil
	}
}

// ApplyConfigChanges returns the parameters with the given flat changes applied, and the changes that differ.
//
// Unknown keys and out-of-range values are rejected with a ValidationError naming the first invalid key
// in key order, so the same request always reports the same field.
func ApplyConfigChanges(current ProcessingParameters, changes map[string]any) (ProcessingParameters, []ConfigChange, error) {
	values, err := parametersMap(current)
	if err != nil {
		return ProcessingParameters{}, nil, err
	}
	keys := make([]string, 0, len(changes))
	for key := range changes {
		keys = append(keys, key)
	}
	slices.Sort(keys)
	var applied []ConfigChange
	for _, key := range keys {
		f, known := configField(key)
		if !known {
			return ProcessingParameters{}, nil, &ValidationError{Field: key, Message: "is not an editable processing parameter"}
		}
		value, err := checkValue(f, changes[key])
		if err != nil {
			return ProcessingParameters{}, nil, &ValidationError{Field: key, Message: err.Error()}
		}
		before := lookup(values, key)
		comparison := before
		if f.Kind == "multiselect" {
			if comparison == nil {
				comparison = f.Options
			}
			comparison, err = checkValue(f, comparison)
			if err != nil {
				return ProcessingParameters{}, nil, fmt.Errorf("read stored parameter %s: %w", key, err)
			}
		}
		if reflect.DeepEqual(comparison, value) {
			continue
		}
		assign(values, key, value)
		applied = append(applied, ConfigChange{Key: key, Before: before, After: value})
	}
	data, err := json.Marshal(values)
	if err != nil {
		return ProcessingParameters{}, nil, fmt.Errorf("encode changed parameters: %w", err)
	}
	var next ProcessingParameters
	if err := json.Unmarshal(data, &next); err != nil {
		return ProcessingParameters{}, nil, fmt.Errorf("decode changed parameters: %w", err)
	}
	return next, applied, nil
}

// NormalizeConfigValues copies BSON numbers and arrays into the JSON shapes expected by config validation.
func NormalizeConfigValues(values map[string]any) map[string]any {
	normalized := make(map[string]any, len(values))
	for key, value := range values {
		normalized[key] = normalizeConfigValue(value)
	}
	return normalized
}

// normalizeConfigValue copies a scalar or array without retaining caller-owned slice storage.
func normalizeConfigValue(value any) any {
	switch number := value.(type) {
	case int32:
		return float64(number)
	case int64:
		return float64(number)
	case int:
		return float64(number)
	}
	list := reflect.ValueOf(value)
	if list.IsValid() && list.Kind() == reflect.Slice {
		next := make([]any, list.Len())
		for index := range list.Len() {
			next[index] = normalizeConfigValue(list.Index(index).Interface())
		}
		return next
	}
	return value
}

// CloneProcessingParameters returns an independent snapshot, including nested pointers and source slices.
// Encoding errors are returned to the caller without modifying parameters.
func CloneProcessingParameters(parameters ProcessingParameters) (ProcessingParameters, error) {
	data, err := json.Marshal(parameters)
	if err != nil {
		return ProcessingParameters{}, fmt.Errorf("encode processing snapshot: %w", err)
	}
	var snapshot ProcessingParameters
	if err := json.Unmarshal(data, &snapshot); err != nil {
		return ProcessingParameters{}, fmt.Errorf("decode processing snapshot: %w", err)
	}
	return snapshot, nil
}

// CloneConfigChanges copies parameter differences, including lists in their before and after values.
func CloneConfigChanges(changes []ConfigChange) []ConfigChange {
	cloned := slices.Clone(changes)
	for index := range cloned {
		cloned[index].Before = normalizeConfigValue(cloned[index].Before)
		cloned[index].After = normalizeConfigValue(cloned[index].After)
	}
	return cloned
}
