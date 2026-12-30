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
// Key is the parameter's path in the run snapshot, e.g. `trend.open_min_posts`. VisibleWhen maps other keys to
// the value they must hold for the form to show this field (ADR-0048); a hidden field keeps its stored value and
// PUT still accepts it, so switching an option back and forth loses nothing.
type ConfigField struct {
	Key         string            `json:"key"`
	Group       string            `json:"group"`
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

// Form groups, in the order the dashboard shows them.
const (
	groupAnalysis   = "analysis"
	groupData       = "data"
	groupDocuments  = "documents"
	groupKeywords   = "keywords"
	groupEmbedding  = "embedding"
	groupClustering = "clustering"
	groupMatching   = "matching"
	groupReview     = "review"
	groupFacets     = "facets"
	groupTrendOpen  = "trend_open"
	groupTrendClose = "trend_close"
	groupOutage     = "outage"
)

// shownWhen shows a field only while another field holds a value.
func shownWhen(f ConfigField, key, value string) ConfigField {
	f.VisibleWhen = map[string]string{key: value}
	return f
}

// ConfigFields lists the editable parameters with their accepted ranges, grouped as the form shows them.
//
// The encoder is chosen by embedding profile: vectors are keyed by encoder identity, so switching profiles never
// invalidates cached vectors of another profile. LLM providers and models stay in the Processor environment.
var ConfigFields = []ConfigField{
	choice("analysis_mode", groupAnalysis, "LLM", "full: the LLM filters clusters, recognises topics and writes them. none: no LLM call at all; topics continue by shared posts and keep a provisional name.", "full", "none"),
	shownWhen(choice("writing.topic_effort", groupAnalysis, "Reasoning: topics", "How much the LLM reasons before it names and writes a topic. More costs more tokens and time. A change writes every current topic again in the next run.", "none", "low", "medium"), "analysis_mode", "full"),
	shownWhen(choice("writing.facet_effort", groupAnalysis, "Reasoning: topic parts", "How much the LLM reasons before it names and summarizes the parts of a topic.", "none", "low", "medium"), "analysis_mode", "full"),
	{Key: "data_sources", Group: groupData, Label: "Sources", Description: "Sources a run analyses. Select at least one.", Kind: "multiselect", Options: []string{"threads", "tiktok", "youtube", "news", "facebook"}},
	choice("discovery_scope", groupData, "Discovery scope", "all includes every discovery; seed_only leaves out posts found only through keyword search.", "all", "seed_only"),
	field("cluster_window_hours", groupData, "Analysis window (hours)", "integer", "Posts published within this many hours are analysed; older ones are not stored when crawled.", 48, 336),
	field("query_relevance_min", groupData, "Search relevance", "number", "Smallest similarity between a search result and its keyword, after removing what all posts share. -1 keeps every result.", -1, 1),
	field("documents.channel_history_posts", groupDocuments, "Channel posts to compare", "integer", "Newest posts of a channel that are read to find the hashtags it puts on most of them. Those hashtags are removed from its posts. More posts load the database more.", 5, 10000),
	field("documents.mongo_wait_minutes", groupDocuments, "Wait for the database (minutes)", "integer", "How long building documents waits when the database stops answering, before the run fails. 0 fails at once.", 0, 60),
	field("auto_retry_job_lost", groupDocuments, "Auto-retry on processor restart", "integer", "How many times a run automatically retries an interrupted step when the processor restarts (JOB_LOST). 0 turns automatic retry off.", 0, 3),
	choice("keyword_review_mode", groupKeywords, "Keyword review", "MANUAL: admins decide proposals alone. LLM_ASSISTED: the LLM scores each new proposal and admins still decide (ADR-0034).", "MANUAL", "LLM_ASSISTED"),
	choice("compose_recipe", groupEmbedding, "Compose recipe", "Which document parts are joined into the embedded text and how long each may be (ADR-0035). A new recipe encodes the window again under its own vectors.", LoadComposeRecipes().Names...),
	choice("embedding_profile", groupEmbedding, "Embedding profile", "Encoder of the run. A new profile encodes the window again; existing topics are not continued unless rekey-topics moves them.", LoadEmbeddingProfiles().Names...),
	field("min_cluster_size", groupClustering, "Minimum cluster size", "integer", "Smaller groups of posts become outliers.", 2, 5000),
	field("min_samples", groupClustering, "Minimum samples", "integer", "HDBSCAN min_samples: higher leaves more posts out.", 1, 500),
	choice("cluster_selection_method", groupClustering, "Cluster selection", "eom keeps large stable clusters; leaf splits them into the smallest ones.", "eom", "leaf"),
	choice("reduction", groupClustering, "Dimension reduction", "Space HDBSCAN clusters in: UMAP, PCA to the same number of dimensions, or the centered vectors themselves.", "umap", "pca", "none"),
	shownWhen(field("umap_neighbors", groupClustering, "UMAP neighbours", "integer", "Local neighbourhood size of the projection.", 2, 200), "reduction", "umap"),
	field("umap_components", groupClustering, "Components", "integer", "Dimensions after UMAP or PCA.", 2, 100),
	field("seed", groupClustering, "Random seed", "integer", "Keeps clustering reproducible between runs.", 0, math.MaxInt32),
	choice("burst_mode", groupClustering, "Burst pass", "A second HDBSCAN over outliers and recent posts with a small minimum size (ADR-0036).", "off", "on"),
	shownWhen(field("burst_alpha", groupClustering, "Burst pass size factor", "number", "Burst minimum size = this x posts in the burst window, kept between 15 and 40.", 0.001, 0.2), "burst_mode", "on"),
	shownWhen(field("burst_window_hours", groupClustering, "Burst window (hours)", "integer", "Recent posts the burst pass adds to the outliers.", 6, 168), "burst_mode", "on"),
	field("matching.vietnamese_min_share", groupMatching, "Vietnamese share", "number", "A cluster is dropped as foreign when fewer of its sampled posts contain Vietnamese letters.", 0, 1),
	field("matching.language_sample_posts", groupMatching, "Language sample", "integer", "Posts read per cluster for the language check.", 1, 1000),
	field("matching.candidate_topics", groupMatching, "Candidate topics", "integer", "Existing topics compared with each cluster.", 1, 5),
	field("matching.llm_sample_posts", groupMatching, "Posts sent to the LLM", "integer", "Posts of a cluster the LLM reads.", 5, 100),
	field("matching.llm_min_probability", groupMatching, "LLM probability", "number", "Probability needed to call a cluster one story, an advertisement, or the same story as a topic.", 0.51, 1),
	field("matching.min_cluster_share", groupMatching, "Shared posts of the cluster", "number", "Without the LLM: share of the cluster that must already belong to the topic.", 0.01, 1),
	field("matching.min_topic_share", groupMatching, "Shared posts of the topic", "number", "Without the LLM: share of the topic's posts in the window the cluster must hold.", 0, 1),
	field("matching.sticky_min_cluster_share", groupMatching, "Keep with topic: shared posts", "number", "A cluster about to become a new topic joins an existing one when at least this share of its posts already belongs there and the LLM finds the same story possible. 1 almost turns the rule off.", 0.01, 1),
	field("matching.sticky_min_probability", groupMatching, "Keep with topic: LLM probability", "number", "The probability of being the same story that is enough in that case.", 0.01, 1),
	choice("matching.regroup_leftovers", groupMatching, "Regroup leftovers", "Cluster outliers and dropped clusters once more and ask the LLM about those hot enough to open a trend. Needs the LLM.", "off", "on"),
	shownWhen(field("matching.regroup_min_cluster_size", groupMatching, "Regroup cluster size", "integer", "Minimum cluster size of that second pass.", 10, 1000), "matching.regroup_leftovers", "on"),
	choice("review.check_matter", groupReview, "Check topics", "Ask the LLM whether a topic still is about the matter it was created for, and take it down when it is not.", "on", "off"),
	choice("review.merge_duplicates", groupReview, "Merge duplicates", "Ask the LLM whether two topics are one story or one is part of the other, and merge them when they are. The wider topic stays; when neither is wider, the older one stays.", "on", "off"),
	field("review.new_topic_runs", groupReview, "New topic (runs)", "integer", "A topic seen in fewer runs than this is checked as soon as its main cluster is dropped.", 1, 100),
	field("review.dropped_runs", groupReview, "Dropped runs", "integer", "An older topic is checked after its main cluster was dropped in this many runs in a row.", 1, 100),
	field("review.recheck_runs", groupReview, "Check every (runs)", "integer", "Every topic is checked in the run that creates it and then once per this many runs; 1 checks it in every run. A trend only opens when the latest check passed.", 1, 1000),
	field("review.llm_sample_posts", groupReview, "Posts sent to the LLM", "integer", "Posts of a topic the LLM reads in a check.", 5, 100),
	field("review.llm_min_probability", groupReview, "LLM probability", "number", "Probability needed to take a topic down or to merge two topics.", 0.51, 1),
	field("review.pair_min_similarity", groupReview, "Compare from similarity", "number", "Two topics are compared when their posts are this alike.", 0.01, 1),
	field("review.pair_min_shared", groupReview, "Compare from shared posts", "number", "Two topics are also compared when they held this share of posts in common.", 0.01, 1),
	choice("review.merge_same_names", groupReview, "Merge topics with one name", "Right after new topics are named, let the LLM find names that tell of one story and merge those topics in the same run. Needs the LLM.", "on", "off"),
	shownWhen(field("review.name_min_probability", groupReview, "One name: LLM probability", "number", "Probability needed to merge two topics because of their names. The same name merges without a question.", 0.51, 1), "review.merge_same_names", "on"),
	choice("facets.enabled", groupFacets, "Divide large topics", "Let the LLM name the parts of a large event and sort its posts into them. Needs the LLM.", "on", "off"),
	shownWhen(field("facets.min_topic_posts", groupFacets, "Posts to divide", "integer", "A topic with fewer posts has no parts.", 20, 100000), "facets.enabled", "on"),
	shownWhen(field("facets.max_facets", groupFacets, "Most parts", "integer", "Most parts one topic can have.", 2, 12), "facets.enabled", "on"),
	shownWhen(field("facets.max_other_share", groupFacets, "Posts in no part", "number", "Above this share of posts in no part, the LLM is asked for more parts.", 0.01, 1), "facets.enabled", "on"),
	shownWhen(field("facets.posts_per_call", groupFacets, "Posts per call", "integer", "Posts the LLM sorts in one call.", 1, 50), "facets.enabled", "on"),
	shownWhen(field("facets.min_facet_posts", groupFacets, "Posts to show a part", "integer", "A part is summarized and shown from this many posts, and summarized again after this many new ones.", 1, 100000), "facets.enabled", "on"),
	field("trend.open_min_posts", groupTrendOpen, "Posts to open", "integer", "Posts in 24 hours a topic needs to open a trend.", 1, 100000),
	field("trend.open_min_channels", groupTrendOpen, "Channels to open", "integer", "Different channels in the same 24 hours.", 1, 1000),
	field("trend.open_min_sources", groupTrendOpen, "Sources to open", "integer", "Different platforms in the same 24 hours.", 1, 5),
	field("trend.unconfirmed_min_growth", groupTrendOpen, "Growth without the LLM", "number", "Topics the LLM has not confirmed must also grow this many times over their recent daily mean.", 1, 100),
	field("trend.growth_baseline_days", groupTrendOpen, "Growth baseline (days)", "integer", "Days before today the growth is compared with.", 1, 6),
	field("trend.close_below_posts", groupTrendClose, "Quiet below", "integer", "A run is quiet when the topic has fewer posts than this in 24 hours.", 1, 100000),
	field("trend.close_after_runs", groupTrendClose, "Quiet runs to end", "integer", "Quiet runs in a row that end a trend.", 1, 100),
	field("trend.emerging_runs", groupTrendClose, "Emerging (runs)", "integer", "A new trend is Emerging for this many runs before it is called rising. It is falling at once when it loses posts.", 1, 100),
	field("trend.direction_min_change", groupTrendClose, "Rise or fall", "number", "Change against the 24 hours before that switches the label; a smaller one keeps it.", 0, 0.99),
	field("trend.outage_after_hours", groupOutage, "No crawl for (hours)", "integer", "A source without a successful crawl for this long counts as down.", 1, 168),
	field("trend.outage_max_volume_ratio", groupOutage, "Volume drop", "number", "A source also counts as down when its 24-hour volume is below this share of its usual volume.", 0, 0.99),
	field("trend.outage_baseline_days", groupOutage, "Usual volume (days)", "integer", "Days before today that define the usual volume.", 1, 6),
	field("trend.outage_ignore_after_days", groupOutage, "Retired after (days)", "integer", "A source silent for longer is no longer waited for.", 1, 90),
	field("trend.outage_posts_discount", groupOutage, "Discount per source", "integer", "Posts taken off the opening threshold per source that is down.", 0, 1000),
	field("trend.outage_min_open_posts", groupOutage, "Lowest opening threshold", "integer", "The opening threshold never goes below this during an outage.", 1, 100000),
}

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
	if err := next.Validate(); err != nil {
		return ProcessingParameters{}, nil, err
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
