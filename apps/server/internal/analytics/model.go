// Package analytics serves the read-only topic and trend snapshot the user dashboard renders.
//
// The Processor writes topics, observations and trends; the Backend only reads them here.
package analytics

import "errors"

// ErrDatabaseUnavailable marks transient MongoDB failures.
var ErrDatabaseUnavailable = errors.New("database unavailable")

// ErrTopicNotFound marks a missing topic record.
var ErrTopicNotFound = errors.New("topic not found")

// ErrInvalidTopicCategory marks an unsupported manual category value.
var ErrInvalidTopicCategory = errors.New("invalid topic category")

// TopicCategory is a user-facing topic bucket used to separate events, general subjects, and noise.
type TopicCategory string

const (
	// TopicCategoryEvent marks a specific event or news story happening at a particular time.
	TopicCategoryEvent TopicCategory = "EVENT"
	// TopicCategoryGeneral marks an ongoing general subject without a specific event.
	TopicCategoryGeneral TopicCategory = "GENERAL"
	// TopicCategoryNoise marks incoherent, commercial, or chit-chat clusters hidden from main lists.
	TopicCategoryNoise TopicCategory = "NOISE"
)

// IsValid reports whether c is one of the allowed manual topic categories.
func (c TopicCategory) IsValid() bool {
	return c == TopicCategoryEvent || c == TopicCategoryGeneral || c == TopicCategoryNoise
}

// TopicCategoryOverride records a human review override of the LLM-derived topic category.
type TopicCategoryOverride struct {
	Value     TopicCategory `json:"value"`
	UpdatedAt string        `json:"updated_at"`
}

// TopicCategoryUpdate is returned by `PATCH /api/v1/analytics/topics/:id/category`.
type TopicCategoryUpdate struct {
	TopicID          string                 `json:"topic_id"`
	CategoryOverride *TopicCategoryOverride `json:"category_override"`
}

// Snapshot mirrors the dashboard's analytical contracts (apps/dashboard/src/data/contracts.ts).
type Snapshot struct {
	Topics    []Topic `json:"topics"`
	Trends    []Trend `json:"trends"`
	Items     []Item  `json:"items"`
	UpdatedAt *string `json:"updated_at"`
}

// Keyword is one c-TF-IDF term of a topic.
type Keyword struct {
	Term   string  `json:"term" bson:"term"`
	Weight float64 `json:"weight" bson:"weight"`
}

// Topic is a semantic cluster tracked across runs.
type Topic struct {
	ID        string    `json:"id"`
	Name      string    `json:"name"`
	CreatedAt string    `json:"created_at"`
	Keywords  []Keyword `json:"keywords"`
	Size      int64     `json:"size"`
	// Sources counts the topic's member documents per source in its latest clustering run.
	Sources map[string]int64 `json:"sources"`
	// Daily counts member documents per publication day (Asia/Ho_Chi_Minh), oldest first.
	Daily []DailyCount `json:"daily"`
	// RepresentativeIDs are items nearest the topic centre; SampleIDs are random members.
	RepresentativeIDs []string           `json:"representative_ids"`
	SampleIDs         []string           `json:"sample_ids"`
	Observations      []TopicObservation `json:"observations"`
	// Analysis is the ANALYZE_TOPICS result; null until the topic has been analyzed.
	Analysis *TopicAnalysis `json:"analysis"`
	// CategoryOverride is a human review override (EVENT, GENERAL, NOISE); null when following the LLM.
	CategoryOverride *TopicCategoryOverride `json:"category_override"`
}

// TopicAnalysis is the LLM view of a topic: a Vietnamese name, detailed summary and key points (Responses API)
// and coherence and scope judgements with per-choice probabilities (Decisions API).
type TopicAnalysis struct {
	// Name and Summary are null when the model refused or the output was incomplete.
	Name      *string  `json:"name"`
	Summary   *string  `json:"summary"`
	KeyPoints []string `json:"key_points"`
	// Coherence is COHERENT, MIXED or INCOHERENT; null when the question was refused.
	Coherence              *string            `json:"coherence"`
	CoherenceProbabilities map[string]float64 `json:"coherence_probabilities"`
	// Scope is EVENT, GENERAL or NOISE (COMMERCIAL or CHITCHAT on analyses before topic-analysis-v5); null when the question was refused.
	Scope *string `json:"scope"`
	// Flagged marks a likely incoherent cluster (P(INCOHERENT) above the worker threshold); null when unknown.
	Flagged    *bool  `json:"flagged"`
	Model      string `json:"model"`
	AnalyzedAt string `json:"analyzed_at"`
}

// DailyCount is the number of a topic's member documents published on one local day, per source.
type DailyCount struct {
	Date   string           `json:"date"`
	Counts map[string]int64 `json:"counts"`
}

// TopicObservation is one Evaluate Topic result.
type TopicObservation struct {
	ID               string   `json:"id"`
	At               string   `json:"at"`
	Status           string   `json:"status"`
	EnoughData       string   `json:"enough_data"`
	Direction        string   `json:"direction"`
	Items            int64    `json:"items"`
	Authors          *int64   `json:"authors"`
	Platforms        int64    `json:"platforms"`
	OutsideSeedRatio *float64 `json:"outside_seed_ratio"`
	Reasons          []string `json:"reasons"`
	Coverage         string   `json:"coverage"`
	// Detection is the v0.3 trend detection result; null on observations written before v0.3.
	Detection *Detection `json:"detection"`
}

// Detection is whether a topic drew unusual attention at T: its count against the same window on
// earlier days, as a Poisson z-score, plus the gates it had to pass.
type Detection struct {
	Decision        string            `json:"decision" bson:"decision"`
	Z               *float64          `json:"z" bson:"z"`
	Items           int64             `json:"items" bson:"items"`
	Expected        *float64          `json:"expected" bson:"expected"`
	BaselineWindows []*int64          `json:"baseline_windows" bson:"baseline_windows"`
	Channels        int64             `json:"channels" bson:"channels"`
	Spread          *float64          `json:"spread" bson:"spread"`
	Gates           map[string]string `json:"gates" bson:"gates"`
	Reasons         []string          `json:"reasons" bson:"reasons"`
	WindowHours     int64             `json:"window_hours" bson:"window_hours"`
}

// SentimentBreakdown holds the Decisions API probability distribution across sentiment classes.
type SentimentBreakdown struct {
	Positive float64 `json:"positive" bson:"positive"`
	Neutral  float64 `json:"neutral" bson:"neutral"`
	Negative float64 `json:"negative" bson:"negative"`
}

// TrendAnalysis is the ANALYZE_TRENDS LLM briefing: Vietnamese headline, summary, timeline,
// entities, actionable recommendations (Responses API) and sentiment/risk probabilities (Decisions API).
type TrendAnalysis struct {
	Title             *string             `json:"title"`
	Summary           *string             `json:"summary"`
	KeyEvents         []string            `json:"key_events"`
	Entities          []string            `json:"entities"`
	Sentiment         *SentimentBreakdown `json:"sentiment"`
	Risk              *string             `json:"risk"`
	RiskProbabilities map[string]float64  `json:"risk_probabilities"`
	Recommendations   []string            `json:"recommendations"`
	Model             string              `json:"model"`
	GeneratedAt       string              `json:"generated_at"`
}

// Trend is one attention episode of a topic.
type Trend struct {
	ID           string             `json:"id"`
	TopicID      string             `json:"topic_id"`
	Title        string             `json:"title"`
	Status       string             `json:"status"`
	CreatedAt    string             `json:"created_at"`
	UpdatedAt    string             `json:"updated_at"`
	Observations []TrendObservation `json:"observations"`
	EvidenceIDs  []string           `json:"evidence_ids"`
	// Analysis is the ANALYZE_TRENDS result; null until the trend has been analyzed.
	Analysis *TrendAnalysis `json:"analysis"`
	// Wave is the current attention wave (lifecycle v2, ADR-0019); 1 on trends written before v2.
	Wave int64 `json:"wave"`
	// Waves lists every wave oldest first; empty on trends written before v2.
	Waves []TrendWave `json:"waves"`
	// Share24h is the topic's 24h rolling share of collected documents at the latest evaluation;
	// null before v2 or when the share could not be computed.
	Share24h *float64 `json:"share_24h"`
}

// TrendWave is one heating-up episode of a trend: when it started, when and how high it peaked.
type TrendWave struct {
	Wave      int64   `json:"wave"`
	StartedAt string  `json:"started_at"`
	PeakAt    *string `json:"peak_at"`
	PeakShare float64 `json:"peak_share"`
}

// TrendObservation is the detection snapshot and lifecycle status of a trend at one evaluation time.
type TrendObservation struct {
	At        string           `json:"at"`
	Status    string           `json:"status"`
	Detection *Detection       `json:"detection"`
	Items     int64            `json:"items"`
	Sources   map[string]int64 `json:"sources"`
	Reasons   []string         `json:"reasons"`
	// Wave is the trend's wave at this evaluation; 1 on observations written before lifecycle v2.
	Wave int64 `json:"wave"`
	// Share24h is the topic's 24h rolling share at this evaluation; null before lifecycle v2.
	Share24h *float64 `json:"share_24h"`
}

// Metrics is the dashboard's subset of an observed metrics snapshot.
type Metrics struct {
	Views    *int64 `json:"views" bson:"views"`
	Likes    *int64 `json:"likes" bson:"likes"`
	Comments *int64 `json:"comments" bson:"comments"`
	Shares   *int64 `json:"shares" bson:"shares"`
}

// MetricPoint is one observed metrics snapshot.
type MetricPoint struct {
	At      string  `json:"at"`
	Metrics Metrics `json:"metrics"`
}

// Discovery tells how an item was found.
type Discovery struct {
	Method string  `json:"method"`
	Target *string `json:"target"`
	Query  *string `json:"query"`
}

// Item is evidence content shown on trend and topic pages.
type Item struct {
	ID           string        `json:"id"`
	Source       string        `json:"source"`
	Title        *string       `json:"title"`
	Text         *string       `json:"text"`
	URL          string        `json:"url"`
	Author       string        `json:"author"`
	PublishedAt  *string       `json:"published_at"`
	CollectedAt  string        `json:"collected_at"`
	TopicID      *string       `json:"topic_id"`
	Observations []MetricPoint `json:"observations"`
	Discovery    Discovery     `json:"discovery"`
	Language     *string       `json:"language"`
}
