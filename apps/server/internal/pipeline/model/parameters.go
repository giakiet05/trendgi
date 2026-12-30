package model

import (
	"fmt"
	"slices"
)

// MatchingParameters are the rules of MATCH_TOPICS: which clusters are kept and which topic they continue.
type MatchingParameters struct {
	VietnameseMinShare  float64 `bson:"vietnamese_min_share" json:"vietnamese_min_share"`
	LanguageSamplePosts int64   `bson:"language_sample_posts" json:"language_sample_posts"`
	CandidateTopics     int64   `bson:"candidate_topics" json:"candidate_topics"`
	LLMSamplePosts      int64   `bson:"llm_sample_posts" json:"llm_sample_posts"`
	LLMMinProbability   float64 `bson:"llm_min_probability" json:"llm_min_probability"`
	// MinClusterShare and MinTopicShare decide without the LLM, or when a call fails: both must hold.
	MinClusterShare float64 `bson:"min_cluster_share" json:"min_cluster_share"`
	MinTopicShare   float64 `bson:"min_topic_share" json:"min_topic_share"`
	// RegroupLeftovers is "on" or "off"; the worker default applies when an older snapshot has none.
	RegroupLeftovers      string `bson:"regroup_leftovers,omitempty" json:"regroup_leftovers,omitempty"`
	RegroupMinClusterSize int64  `bson:"regroup_min_cluster_size,omitempty" json:"regroup_min_cluster_size,omitempty"`
	// StickyMinClusterShare and StickyMinProbability keep a cluster with the topic its posts came from; both must hold.
	// The worker defaults apply when an older snapshot has none.
	StickyMinClusterShare float64 `bson:"sticky_min_cluster_share,omitempty" json:"sticky_min_cluster_share,omitempty"`
	StickyMinProbability  float64 `bson:"sticky_min_probability,omitempty" json:"sticky_min_probability,omitempty"`
}

// ReviewParameters are the rules of REVIEW_TOPICS: which topics and pairs the LLM checks again after matching.
type ReviewParameters struct {
	// CheckMatter and MergeDuplicates are "on" or "off".
	CheckMatter     string `bson:"check_matter" json:"check_matter"`
	MergeDuplicates string `bson:"merge_duplicates" json:"merge_duplicates"`
	NewTopicRuns    int64  `bson:"new_topic_runs" json:"new_topic_runs"`
	DroppedRuns     int64  `bson:"dropped_runs" json:"dropped_runs"`
	RecheckRuns     int64  `bson:"recheck_runs" json:"recheck_runs"`
	LLMSamplePosts  int64  `bson:"llm_sample_posts" json:"llm_sample_posts"`
	// LLMMinProbability is needed to take a topic down, to clear it and to merge a pair.
	LLMMinProbability float64 `bson:"llm_min_probability" json:"llm_min_probability"`
	PairMinSimilarity float64 `bson:"pair_min_similarity" json:"pair_min_similarity"`
	PairMinShared     float64 `bson:"pair_min_shared" json:"pair_min_shared"`
	// MergeSameNames ("on" or "off") and NameMinProbability merge topics whose names tell of one story, right after new
	// topics are named. The worker defaults apply when an older snapshot has none.
	MergeSameNames     string  `bson:"merge_same_names,omitempty" json:"merge_same_names,omitempty"`
	NameMinProbability float64 `bson:"name_min_probability,omitempty" json:"name_min_probability,omitempty"`
}

// FacetParameters are the rules for dividing large topics into parts, at the end of ANALYZE_TOPICS.
type FacetParameters struct {
	// Enabled is "on" or "off".
	Enabled       string `bson:"enabled" json:"enabled"`
	MinTopicPosts int64  `bson:"min_topic_posts" json:"min_topic_posts"`
	MaxFacets     int64  `bson:"max_facets" json:"max_facets"`
	// MaxOtherShare is the share of posts in no part above which the LLM is asked for more parts.
	MaxOtherShare float64 `bson:"max_other_share" json:"max_other_share"`
	PostsPerCall  int64   `bson:"posts_per_call" json:"posts_per_call"`
	// MinFacetPosts is what a part needs before it gets a summary and is shown, and before the summary is written again.
	MinFacetPosts int64 `bson:"min_facet_posts" json:"min_facet_posts"`
}

// WritingParameters say how much the model that writes may reason before it answers: "none", "low" or "medium".
type WritingParameters struct {
	// TopicEffort covers identities, content and representative posts of topics.
	TopicEffort string `bson:"topic_effort" json:"topic_effort"`
	// FacetEffort covers names and summaries of topic parts.
	FacetEffort string `bson:"facet_effort" json:"facet_effort"`
}

// DocumentParameters are the rules of BUILD_DOCUMENTS.
type DocumentParameters struct {
	// ChannelHistoryPosts is how many of a channel's newest posts decide which hashtags it puts on everything.
	ChannelHistoryPosts int64 `bson:"channel_history_posts" json:"channel_history_posts"`
	// MongoWaitMinutes is the longest MongoDB outage the step waits out; 0 fails at once.
	MongoWaitMinutes int64 `bson:"mongo_wait_minutes" json:"mongo_wait_minutes"`
}

// TrendParameters are the rules of DETECT_TRENDS and UPDATE_TRENDS; every count covers the 24 hours before T.
type TrendParameters struct {
	OpenMinPosts         int64   `bson:"open_min_posts" json:"open_min_posts"`
	OpenMinChannels      int64   `bson:"open_min_channels" json:"open_min_channels"`
	OpenMinSources       int64   `bson:"open_min_sources" json:"open_min_sources"`
	UnconfirmedMinGrowth float64 `bson:"unconfirmed_min_growth" json:"unconfirmed_min_growth"`
	GrowthBaselineDays   int64   `bson:"growth_baseline_days" json:"growth_baseline_days"`
	CloseBelowPosts      int64   `bson:"close_below_posts" json:"close_below_posts"`
	CloseAfterRuns       int64   `bson:"close_after_runs" json:"close_after_runs"`
	// EmergingRuns is how many runs a new trend stays EMERGING; the worker default applies when a snapshot has none.
	EmergingRuns          int64   `bson:"emerging_runs,omitempty" json:"emerging_runs,omitempty"`
	DirectionMinChange    float64 `bson:"direction_min_change" json:"direction_min_change"`
	OutageAfterHours      int64   `bson:"outage_after_hours" json:"outage_after_hours"`
	OutageMaxVolumeRatio  float64 `bson:"outage_max_volume_ratio" json:"outage_max_volume_ratio"`
	OutageBaselineDays    int64   `bson:"outage_baseline_days" json:"outage_baseline_days"`
	OutageIgnoreAfterDays int64   `bson:"outage_ignore_after_days" json:"outage_ignore_after_days"`
	OutagePostsDiscount   int64   `bson:"outage_posts_discount" json:"outage_posts_discount"`
	OutageMinOpenPosts    int64   `bson:"outage_min_open_posts" json:"outage_min_open_posts"`
}

// ProcessingParameters is the worker's closed `parameters` input (durations in whole hours).
//
// Its fields and defaults mirror `ProcessingParameters` in apps/processor/src/trend_processor/worker/schemas.py.
type ProcessingParameters struct {
	// ClusterWindowHours is the analysis window: older posts are not stored when crawled and leave the run later.
	ClusterWindowHours int64 `bson:"cluster_window_hours" json:"cluster_window_hours"`
	// AnalysisMode "none" turns every LLM call of a run off; the pipeline still completes.
	AnalysisMode string `bson:"analysis_mode" json:"analysis_mode"`
	// DataSources limits every analytical document population; nil includes all supported sources.
	DataSources []string `bson:"data_sources,omitempty" json:"data_sources,omitempty"`
	// DiscoveryScope selects all documents or seed discoveries only.
	DiscoveryScope string `bson:"discovery_scope" json:"discovery_scope"`
	// QueryRelevanceMin is the smallest centered cosine between a search result and its query; -1 keeps every result.
	QueryRelevanceMin      float64            `bson:"query_relevance_min" json:"query_relevance_min"`
	MinClusterSize         int64              `bson:"min_cluster_size" json:"min_cluster_size"`
	MinSamples             int64              `bson:"min_samples" json:"min_samples"`
	UMAPNeighbors          int64              `bson:"umap_neighbors" json:"umap_neighbors"`
	UMAPComponents         int64              `bson:"umap_components" json:"umap_components"`
	Seed                   int64              `bson:"seed" json:"seed"`
	ClusterSelectionMethod string             `bson:"cluster_selection_method" json:"cluster_selection_method"`
	Reduction              string             `bson:"reduction" json:"reduction"`
	BurstMode              string             `bson:"burst_mode" json:"burst_mode"`
	BurstAlpha             float64            `bson:"burst_alpha" json:"burst_alpha"`
	BurstWindowHours       int64              `bson:"burst_window_hours" json:"burst_window_hours"`
	Matching               MatchingParameters `bson:"matching" json:"matching"`
	// Review is left out of snapshots written before REVIEW_TOPICS existed; the worker then applies its defaults.
	Review ReviewParameters `bson:"review,omitempty" json:"review,omitzero"`
	Trend  TrendParameters  `bson:"trend" json:"trend"`
	// Facets is left out of snapshots written before topics had parts; the worker then applies its defaults.
	Facets FacetParameters `bson:"facets,omitempty" json:"facets,omitzero"`
	// Writing is left out of snapshots written before it existed; the worker then uses the effort of its environment.
	Writing WritingParameters `bson:"writing,omitempty" json:"writing,omitzero"`
	// Documents is left out of snapshots written before it existed; the worker then applies its defaults.
	Documents DocumentParameters `bson:"documents,omitempty" json:"documents,omitzero"`
	// TopicNamespace is set only on runs of a backtest series (ADR-0020): their topics and trends live apart from live ones.
	TopicNamespace string `bson:"topic_namespace,omitempty" json:"topic_namespace,omitempty"`
	// EmbeddingProfile names the encoder profile (plan v0.8 3.18); empty leaves the worker's default profile.
	EmbeddingProfile string `bson:"embedding_profile,omitempty" json:"embedding_profile,omitempty"`
	// ComposeRecipe names how the run composes its embedding text from document parts (ADR-0035); empty leaves the
	// worker's default recipe.
	ComposeRecipe string `bson:"compose_recipe,omitempty" json:"compose_recipe,omitempty"`
	// KeywordReviewMode is MANUAL or LLM_ASSISTED (ADR-0034).
	KeywordReviewMode string `bson:"keyword_review_mode" json:"keyword_review_mode"`
	// AutoRetryJobLost is how many times a run automatically retries after a processor restart (JOB_LOST); nil defaults to 1, 0 disables.
	AutoRetryJobLost *int64 `bson:"auto_retry_job_lost,omitempty" json:"auto_retry_job_lost,omitempty"`
}

// int64Ptr returns a pointer to value for optional numeric parameter defaults.
func int64Ptr(value int64) *int64 { return &value }

// AutoRetryJobLostLimit returns the configured automatic retry budget for JOB_LOST (defaults to 1 when unset).
func (p *ProcessingParameters) AutoRetryJobLostLimit() int64 {
	if p == nil || p.AutoRetryJobLost == nil {
		return 1
	}
	return *p.AutoRetryJobLost
}

// DefaultProcessingParameters returns the rules decided in docs/pipeline-overhaul-1; the first start stores them and
// the dashboard edits them from there.
func DefaultProcessingParameters() ProcessingParameters {
	return ProcessingParameters{
		ClusterWindowHours: 168, AnalysisMode: "full", DiscoveryScope: "all", QueryRelevanceMin: 0.21,
		MinClusterSize: 100, MinSamples: 5, UMAPNeighbors: 10, UMAPComponents: 5, Seed: 42,
		ClusterSelectionMethod: "eom", Reduction: "umap", BurstMode: "off", BurstAlpha: 0.01, BurstWindowHours: 48,
		Matching: MatchingParameters{VietnameseMinShare: 0.30, LanguageSamplePosts: 100, CandidateTopics: 3, LLMSamplePosts: 30,
			LLMMinProbability: 0.70, MinClusterShare: 0.70, MinTopicShare: 0.25,
			RegroupLeftovers: "on", RegroupMinClusterSize: 40, StickyMinClusterShare: 0.50, StickyMinProbability: 0.40},
		Review: ReviewParameters{CheckMatter: "on", MergeDuplicates: "on", NewTopicRuns: 4, DroppedRuns: 4, RecheckRuns: 1, LLMSamplePosts: 30,
			LLMMinProbability: 0.70, PairMinSimilarity: 0.70, PairMinShared: 0.30,
			MergeSameNames: "on", NameMinProbability: 0.70},
		Trend: TrendParameters{OpenMinPosts: 40, OpenMinChannels: 10, OpenMinSources: 3, UnconfirmedMinGrowth: 1.5,
			GrowthBaselineDays: 3, CloseBelowPosts: 20, CloseAfterRuns: 8, EmergingRuns: 4, DirectionMinChange: 0.10, OutageAfterHours: 12,
			OutageMaxVolumeRatio: 0.30, OutageBaselineDays: 6, OutageIgnoreAfterDays: 7, OutagePostsDiscount: 5, OutageMinOpenPosts: 30},
		Facets:            FacetParameters{Enabled: "on", MinTopicPosts: 200, MaxFacets: 8, MaxOtherShare: 0.20, PostsPerCall: 20, MinFacetPosts: 10},
		Writing:           WritingParameters{TopicEffort: "none", FacetEffort: "none"},
		Documents:         DocumentParameters{ChannelHistoryPosts: 500, MongoWaitMinutes: 10},
		KeywordReviewMode: "MANUAL",
		AutoRetryJobLost:  int64Ptr(1),
	}
}

// IsRetired reports a snapshot written before the pipeline overhaul; its remaining values describe rules that no
// longer exist, so it can neither run again nor be shown as current parameters.
func (p ProcessingParameters) IsRetired() bool { return p.Matching.CandidateTopics == 0 }

// WithReviewDefaults fills the rules added after a configuration was stored, so the form shows and saves real values.
func (p ProcessingParameters) WithReviewDefaults(defaults ProcessingParameters) ProcessingParameters {
	if p.Review == (ReviewParameters{}) {
		p.Review = defaults.Review
	}
	if p.Review.MergeSameNames == "" {
		p.Review.MergeSameNames = defaults.Review.MergeSameNames
	}
	if p.Review.NameMinProbability == 0 {
		p.Review.NameMinProbability = defaults.Review.NameMinProbability
	}
	if p.Matching.RegroupLeftovers == "" {
		p.Matching.RegroupLeftovers = defaults.Matching.RegroupLeftovers
	}
	if p.Matching.RegroupMinClusterSize == 0 {
		p.Matching.RegroupMinClusterSize = defaults.Matching.RegroupMinClusterSize
	}
	if p.Matching.StickyMinClusterShare == 0 {
		p.Matching.StickyMinClusterShare = defaults.Matching.StickyMinClusterShare
	}
	if p.Matching.StickyMinProbability == 0 {
		p.Matching.StickyMinProbability = defaults.Matching.StickyMinProbability
	}
	if p.Facets == (FacetParameters{}) {
		p.Facets = defaults.Facets
	}
	if p.Writing == (WritingParameters{}) {
		p.Writing = defaults.Writing
	}
	if p.Documents == (DocumentParameters{}) {
		p.Documents = defaults.Documents
	}
	if p.Trend.EmergingRuns == 0 {
		p.Trend.EmergingRuns = defaults.Trend.EmergingRuns
	}
	if p.AutoRetryJobLost == nil {
		p.AutoRetryJobLost = defaults.AutoRetryJobLost
	}
	return p
}

// UpgradeRetiredParameters replaces a pre-overhaul configuration with the current defaults, keeping the choices whose
// meaning did not change: sources, discovery scope, encoder, compose recipe and keyword review.
func UpgradeRetiredParameters(old, defaults ProcessingParameters) ProcessingParameters {
	next := defaults
	if len(old.DataSources) > 0 {
		next.DataSources = slices.Clone(old.DataSources)
	}
	if old.DiscoveryScope != "" {
		next.DiscoveryScope = old.DiscoveryScope
	}
	if old.EmbeddingProfile != "" {
		next.EmbeddingProfile = old.EmbeddingProfile
	}
	if old.ComposeRecipe != "" {
		next.ComposeRecipe = old.ComposeRecipe
	}
	if old.KeywordReviewMode != "" {
		next.KeywordReviewMode = old.KeywordReviewMode
	}
	if old.AnalysisMode == "none" {
		next.AnalysisMode = old.AnalysisMode
	}
	return next
}

// Validate checks the rules that span several fields, mirroring the worker, so a bad combination is refused when it
// is saved and not when the next run starts. It returns a ValidationError naming the field to change.
func (p ProcessingParameters) Validate() error {
	days := max(p.Trend.GrowthBaselineDays, p.Trend.OutageBaselineDays, 1)
	if (days+1)*24 > p.ClusterWindowHours {
		return NewValidationError("cluster_window_hours", fmt.Sprintf("must be at least %d to cover the %d baseline days of the trend rules", (days+1)*24, days))
	}
	if p.Trend.CloseBelowPosts >= p.Trend.OutageMinOpenPosts {
		return NewValidationError("trend.close_below_posts", "must be smaller than the lowest opening threshold during an outage")
	}
	if p.Trend.OutageMinOpenPosts > p.Trend.OpenMinPosts {
		return NewValidationError("trend.outage_min_open_posts", "must not exceed the posts needed to open a trend")
	}
	return nil
}
