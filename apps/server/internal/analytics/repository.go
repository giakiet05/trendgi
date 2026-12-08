package analytics

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"time"
	"unicode/utf8"

	"github.com/google/uuid"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Bounds keep the snapshot small enough for one dashboard request.
const (
	maxTopics               = 300
	maxObservationsPerTopic = 24
	maxMetricPoints         = 20
	maxTextRunes            = 1500
	maxCommentsPerTrend     = 10
	evidencePerTopic        = 3
	samplesPerTopic         = 10
	// displayTimezone buckets publication days the way the dashboard displays dates.
	displayTimezone = "Asia/Ho_Chi_Minh"
)

// Repository reads Processor-written collections.
type Repository struct {
	topics            *mongo.Collection
	topicObservations *mongo.Collection
	assignments       *mongo.Collection
	trends            *mongo.Collection
	trendObservations *mongo.Collection
	documents         *mongo.Collection
	items             *mongo.Collection
	observations      *mongo.Collection
	comments          *mongo.Collection
	actions           *mongo.Collection
	analyses          *mongo.Collection
	trendAnalyses     *mongo.Collection
	// now is the clock for manual actions; tests replace it.
	now func() time.Time
	// newID generates manual action IDs (UUID v7).
	newID func() (string, error)
}

// NewRepository binds the repository to a database without I/O.
func NewRepository(database *mongo.Database) (*Repository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &Repository{
		topics: database.Collection("topics"), topicObservations: database.Collection("topic_observations"),
		assignments: database.Collection("topic_assignments"),
		trends:      database.Collection("trends"), trendObservations: database.Collection("trend_observations"),
		documents: database.Collection("item_documents"), items: database.Collection("content_items"),
		observations: database.Collection("item_observations"), comments: database.Collection("item_comments"), actions: database.Collection(ManualActionsCollection),
		analyses:      database.Collection(TopicAnalysesCollection),
		trendAnalyses: database.Collection(TrendAnalysesCollection),
		now:           func() time.Time { return time.Now().UTC().Truncate(time.Millisecond) },
		newID:         newActionID,
	}, nil
}

// storedOverride is a human `{value, updated_at}` override of a topic field (`category_override`, `domain_override`).
type storedOverride struct {
	Value     string    `bson:"value"`
	UpdatedAt time.Time `bson:"updated_at"`
}

type storedTopic struct {
	ID                        string            `bson:"_id"`
	Name                      string            `bson:"name"`
	CreatedAt                 time.Time         `bson:"created_at"`
	Keywords                  []Keyword         `bson:"keywords"`
	Size                      int64             `bson:"size"`
	Sources                   map[string]int64  `bson:"sources"`
	LastRunID                 string            `bson:"last_run_id"`
	RepresentativeDocumentIDs []string          `bson:"representative_document_ids"`
	SampleDocumentIDs         []string          `bson:"sample_document_ids"`
	Analysis                  *storedAnalysis   `bson:"analysis"`
	CategoryOverride          *storedOverride   `bson:"category_override"`
	DomainOverride            *storedOverride   `bson:"domain_override"`
	Hidden                    *storedHidden     `bson:"hidden"`
	NameOverride              *string           `bson:"name_override"`
	ReanalyzeRequestedAt      *time.Time        `bson:"reanalyze_requested_at"`
	LastSeenAt                time.Time         `bson:"last_seen_at"`
	LifecycleStatus           *string           `bson:"lifecycle_status"`
	AbsorbedInto              *storedAbsorbed   `bson:"absorbed_into"`
	JoinedClusters            int64             `bson:"joined_clusters"`
	EmbeddingModel            *string           `bson:"embedding_model"`
	Engagement                *storedEngagement `bson:"engagement"`
}

// storedEngagement is the Processor's precomputed engagement summary on `topics` and `trends` (plan v0.9.8 3.1).
type storedEngagement struct {
	ViewsTotal        *int64                      `bson:"views_total"`
	InteractionsTotal *int64                      `bson:"interactions_total"`
	PostsTotal        int64                       `bson:"posts_total"`
	PostsWithMetrics  int64                       `bson:"posts_with_metrics"`
	BySource          map[string]SourceEngagement `bson:"by_source"`
	TopDocumentIDs    []string                    `bson:"top_document_ids"`
}

// engagementSummary maps the Processor's stored engagement summary to the API shape, resolving
// `top_document_ids` to deduplicated content item IDs so the dashboard can look them up in `Snapshot.Items`.
//
// Parameters:
//   - stored: Stored engagement document from MongoDB, or nil when not computed yet.
//   - itemOf: Mapping from `item_documents._id` to `content_item_id`.
//
// Returns:
//   - The API EngagementSummary, or nil when `stored` is nil.
func engagementSummary(stored *storedEngagement, itemOf map[string]string) *EngagementSummary {
	if stored == nil {
		return nil
	}
	bySource := stored.BySource
	if bySource == nil {
		bySource = map[string]SourceEngagement{}
	}
	topItems := make([]string, 0, len(stored.TopDocumentIDs))
	for _, docID := range stored.TopDocumentIDs {
		if itemID, ok := itemOf[docID]; ok && !slices.Contains(topItems, itemID) {
			topItems = append(topItems, itemID)
		}
	}
	return &EngagementSummary{
		ViewsTotal:        stored.ViewsTotal,
		InteractionsTotal: stored.InteractionsTotal,
		PostsTotal:        stored.PostsTotal,
		PostsWithMetrics:  stored.PostsWithMetrics,
		BySource:          bySource,
		TopItemIDs:        topItems,
	}
}

// storedAbsorbed is the processor's `topics.absorbed_into` mark (ADR-0044).
type storedAbsorbed struct {
	TopicID string  `bson:"topic_id"`
	RunID   string  `bson:"run_id"`
	Share   float64 `bson:"share"`
}

// topicAbsorbed maps the stored absorbed mark to the API view; nil stays nil.
//
// @param stored the stored mark, or nil when the topic is not absorbed.
// @returns the API view, or nil.
func topicAbsorbed(stored *storedAbsorbed) *TopicAbsorbed {
	if stored == nil {
		return nil
	}
	return &TopicAbsorbed{TopicID: stored.TopicID, RunID: stored.RunID, Share: stored.Share}
}

type storedAnalysis struct {
	Name                   *string            `bson:"name"`
	Summary                *string            `bson:"summary"`
	KeyPoints              []string           `bson:"key_points"`
	Coherence              *string            `bson:"coherence"`
	CoherenceProbabilities map[string]float64 `bson:"coherence_probabilities"`
	Scope                  *string            `bson:"scope"`
	Domain                 *string            `bson:"domain"`
	DomainProbabilities    map[string]float64 `bson:"domain_probabilities"`
	Flagged                *bool              `bson:"flagged"`
	Model                  string             `bson:"model"`
	AnalyzedAt             time.Time          `bson:"analyzed_at"`
}

type storedTopicObservation struct {
	ID         string    `bson:"_id"`
	TopicID    string    `bson:"topic_id"`
	ObservedAt time.Time `bson:"observed_at"`
	Status     string    `bson:"status"`
	Conditions struct {
		EnoughData string `bson:"enough_data"`
	} `bson:"conditions"`
	Direction        string     `bson:"direction"`
	Items            int64      `bson:"items"`
	Channels         int64      `bson:"channels"`
	UnknownItems     int64      `bson:"unknown_channel_items"`
	Platforms        int64      `bson:"platforms"`
	OutsideSeedRatio *float64   `bson:"outside_seed_ratio"`
	Reasons          []string   `bson:"reasons"`
	CoverageStart    *time.Time `bson:"coverage_start"`
	Share24h         *float64   `bson:"share_24h"`
	Detection        *Detection `bson:"detection"`
}

type storedTrendAnalysis struct {
	Title                *string             `bson:"title"`
	Development          *string             `bson:"development"`
	Summary              *string             `bson:"summary"`
	KeyEvents            []string            `bson:"key_events"`
	Entities             []string            `bson:"entities"`
	Sentiment            *SentimentBreakdown `bson:"sentiment"`
	SentimentChoice      *string             `bson:"sentiment_choice"`
	Risk                 *string             `bson:"risk"`
	RiskProbabilities    map[string]float64  `bson:"risk_probabilities"`
	OnStory              *string             `bson:"on_story"`
	OnStoryProbabilities map[string]float64  `bson:"on_story_probabilities"`
	Recommendations      []string            `bson:"recommendations"`
	Guidance             *TrendGuidance      `bson:"guidance"`
	Model                string              `bson:"model"`
	GeneratedAt          time.Time           `bson:"generated_at"`
}

type storedTrend struct {
	ID                  string               `bson:"_id"`
	TopicID             string               `bson:"topic_id"`
	Title               string               `bson:"title"`
	Status              string               `bson:"status"`
	CreatedAt           time.Time            `bson:"created_at"`
	UpdatedAt           time.Time            `bson:"updated_at"`
	EvidenceDocumentIDs []string             `bson:"evidence_document_ids"`
	Analysis            *storedTrendAnalysis `bson:"analysis"`
	// Wave, Waves and Share24h are absent on trends written before lifecycle v2 (ADR-0019).
	Wave     *int64            `bson:"wave"`
	Waves    []storedTrendWave `bson:"waves"`
	Share24h *float64          `bson:"share_24h"`
	// PreTrendShare and Dynamics are written by lifecycle v2 and v0.5 respectively; absent on older trends.
	PreTrendShare *float64       `bson:"pre_trend_share"`
	EndLevel      *float64       `bson:"end_level"`
	DipThreshold  *float64       `bson:"dip_threshold"`
	Dynamics      map[string]any `bson:"dynamics"`
	// TitleOverride and ReanalyzeRequestedAt are written by manual edits (v0.5 round 4).
	TitleOverride        *string    `bson:"title_override"`
	ReanalyzeRequestedAt *time.Time `bson:"reanalyze_requested_at"`
	// DismissedBy, Dismissal and Label are written by manual actions only.
	DismissedBy *string          `bson:"dismissed_by"`
	Dismissal   *storedDismissal `bson:"dismissal"`
	Label       *storedLabel     `bson:"label"`
	// TopicAtOpen is written when the trend opens (plan v0.7 T3); absent on older trends.
	TopicAtOpen *TopicAtOpen `bson:"topic_at_open"`
	// LatestScore is written by EVALUATE_TRENDS since v0.8 (plan 3.5).
	LatestScore *TrendScore `bson:"latest_score"`
	// Episode is written by EVALUATE_TRENDS since 01/12/2026; absent on older trends.
	Episode *TrendEpisode `bson:"episode"`
	// StoryEvents is written by ANALYZE_TRENDS since plan v0.9.1 3.18; absent on older trends.
	StoryEvents []storedStoryEvent `bson:"story_events"`
	// Engagement is written by EVALUATE_TRENDS since plan v0.9.8 3.1; absent on older trends.
	Engagement *storedEngagement `bson:"engagement"`
}

// storedStoryEvent is one element of a trend's `story_events` array as the Processor writes it.
type storedStoryEvent struct {
	Date           *string   `bson:"date"`
	Text           string    `bson:"text"`
	FirstSeenRunID string    `bson:"first_seen_run_id"`
	FirstSeenAt    time.Time `bson:"first_seen_at"`
}

// storyEvents converts stored story events, keeping their order; never nil, so the JSON is always an array.
func storyEvents(stored []storedStoryEvent) []StoryEvent {
	events := make([]StoryEvent, 0, len(stored))
	for _, event := range stored {
		events = append(events, StoryEvent{Date: event.Date, Text: event.Text, FirstSeenRunID: event.FirstSeenRunID, FirstSeenAt: format(event.FirstSeenAt)})
	}
	return events
}

// storedTrendWave is one element of a trend's `waves` array as the Processor writes it.
type storedTrendWave struct {
	Wave      int64      `bson:"wave"`
	StartedAt time.Time  `bson:"started_at"`
	PeakAt    *time.Time `bson:"peak_at"`
	PeakShare float64    `bson:"peak_share"`
}

type storedTrendObservation struct {
	TrendID    string           `bson:"trend_id"`
	ObservedAt time.Time        `bson:"observed_at"`
	Status     string           `bson:"status"`
	Detection  *Detection       `bson:"detection"`
	Items      int64            `bson:"items"`
	Sources    map[string]int64 `bson:"sources"`
	Reasons    []string         `bson:"reasons"`
	Wave       *int64           `bson:"wave"`
	Share24h   *float64         `bson:"share_24h"`
	// Score fields are written inline since v0.8 (plan 3.5); Weights since v0.9.8 (plan 3.3).
	Score      *float64      `bson:"score"`
	Burst      *float64      `bson:"burst"`
	Velocity   *float64      `bson:"velocity"`
	Spread     *float64      `bson:"spread"`
	Coverage   *float64      `bson:"coverage"`
	Engagement *float64      `bson:"engagement"`
	Weights    *ScoreWeights `bson:"weights"`
}

// Snapshot reads the most recently seen topics with their observations, trends and evidence items.
//
// Parameters:
//   - namespace: "" for live data (topics and trends without a namespace), or a backtest series name.
func (r *Repository) Snapshot(ctx context.Context, namespace string) (Snapshot, error) {
	return r.snapshot(ctx, namespace, "", "")
}

// snapshot loads an optionally ID-scoped detail, retaining the legacy snapshot contract.
func (r *Repository) snapshot(ctx context.Context, namespace, topicID, requestedTrend string) (Snapshot, error) {
	snapshot := Snapshot{Topics: []Topic{}, Trends: []Trend{}, Items: []Item{}}
	var scope any
	if namespace != "" {
		scope = namespace
	}
	filter := bson.M{"namespace": scope}
	if topicID != "" {
		filter["_id"] = topicID
	}
	var topics []storedTopic
	if err := r.find(ctx, r.topics, filter, options.Find().SetSort(bson.D{{Key: "last_seen_at", Value: -1}, {Key: "_id", Value: 1}}).SetLimit(maxTopics), &topics, "topics"); err != nil {
		return snapshot, err
	}
	if topicID != "" && len(topics) == 0 {
		return snapshot, ErrTopicNotFound
	}
	topicIDs := make([]string, 0, len(topics))
	for _, topic := range topics {
		topicIDs = append(topicIDs, topic.ID)
	}
	var topicObservations []storedTopicObservation
	if err := r.latestPerSubject(ctx, r.topicObservations, "topic_id", topicIDs, &topicObservations); err != nil {
		return snapshot, err
	}
	var trends []storedTrend
	trendOptions := options.Find().SetSort(bson.D{{Key: "updated_at", Value: -1}, {Key: "_id", Value: 1}})
	if topicID != "" {
		trendOptions.SetLimit(50).SetProjection(bson.M{"evidence_document_ids": bson.M{"$slice": 5}})
	}
	if err := r.find(ctx, r.trends, bson.M{"topic_id": bson.M{"$in": topicIDs}, "namespace": scope}, trendOptions, &trends, "trends"); err != nil {
		return snapshot, err
	}
	if requestedTrend != "" && !slices.ContainsFunc(trends, func(trend storedTrend) bool { return trend.ID == requestedTrend }) {
		var requested storedTrend
		if err := r.trends.FindOne(ctx, bson.M{"_id": requestedTrend, "namespace": scope, "topic_id": topicID}, options.FindOne().SetProjection(bson.M{"evidence_document_ids": bson.M{"$slice": 5}})).Decode(&requested); err != nil {
			return snapshot, classify(ctx, "read requested episode", err)
		}
		trends = append(trends[:min(49, len(trends))], requested)
	}
	trendIDs := make([]string, 0, len(trends))
	for _, trend := range trends {
		trendIDs = append(trendIDs, trend.ID)
	}
	var trendObservations []storedTrendObservation
	if err := r.latestPerSubject(ctx, r.trendObservations, "trend_id", trendIDs, &trendObservations); err != nil {
		return snapshot, err
	}
	daily, err := r.dailyCounts(ctx, topics)
	if err != nil {
		return snapshot, err
	}
	documentIDs := []string{}
	for _, topic := range topics {
		documentIDs = append(documentIDs, topic.RepresentativeDocumentIDs[:min(evidencePerTopic, len(topic.RepresentativeDocumentIDs))]...)
		documentIDs = append(documentIDs, topic.SampleDocumentIDs[:min(samplesPerTopic, len(topic.SampleDocumentIDs))]...)
		if topic.Engagement != nil {
			documentIDs = append(documentIDs, topic.Engagement.TopDocumentIDs...)
		}
	}
	for _, trend := range trends {
		documentIDs = append(documentIDs, trend.EvidenceDocumentIDs...)
		if trend.Engagement != nil {
			documentIDs = append(documentIDs, trend.Engagement.TopDocumentIDs...)
		}
	}
	itemOf, err := r.documentItems(ctx, documentIDs)
	if err != nil {
		return snapshot, err
	}
	items, err := r.evidenceItems(ctx, itemOf)
	if err != nil {
		return snapshot, err
	}
	snapshot.Items = items
	urlByItem := make(map[string]string, len(items))
	allItemIDs := make([]string, 0, len(items))
	for _, item := range items {
		urlByItem[item.ID] = item.URL
		allItemIDs = append(allItemIDs, item.ID)
	}
	commentsByItem, err := r.itemComments(ctx, allItemIDs)
	if err != nil {
		return snapshot, err
	}
	byTopic := map[string][]TopicObservation{}
	var latest time.Time
	for _, o := range topicObservations {
		byTopic[o.TopicID] = append(byTopic[o.TopicID], topicObservation(o))
		if o.ObservedAt.After(latest) {
			latest = o.ObservedAt
		}
	}
	for _, topic := range topics {
		keywords := topic.Keywords
		if keywords == nil {
			keywords = []Keyword{}
		}
		observations := byTopic[topic.ID]
		if observations == nil {
			observations = []TopicObservation{}
		}
		sources := topic.Sources
		if sources == nil {
			sources = map[string]int64{}
		}
		days := daily[topic.ID]
		if days == nil {
			days = []DailyCount{}
		}
		snapshot.Topics = append(snapshot.Topics, Topic{ID: topic.ID, Name: topic.Name, CreatedAt: format(topic.CreatedAt),
			Keywords: keywords, Size: topic.Size, Sources: sources, Daily: days,
			RepresentativeIDs: memberItems(topic.RepresentativeDocumentIDs, evidencePerTopic, itemOf),
			SampleIDs:         memberItems(topic.SampleDocumentIDs, samplesPerTopic, itemOf), Observations: observations,
			Analysis: topicAnalysis(topic.Analysis), CategoryOverride: topicCategoryOverride(topic.CategoryOverride),
			DomainOverride: topicDomainOverride(topic.DomainOverride),
			Hidden:         topicHidden(topic.Hidden), NameOverride: topic.NameOverride, ReanalyzeRequestedAt: optionalTime(topic.ReanalyzeRequestedAt),
			LastSeenAt: format(topic.LastSeenAt), LifecycleStatus: topic.LifecycleStatus, AbsorbedInto: topicAbsorbed(topic.AbsorbedInto),
			JoinedClusters: topic.JoinedClusters,
			EmbeddingModel: topic.EmbeddingModel,
			Engagement:     engagementSummary(topic.Engagement, itemOf)})
	}
	byTrend := map[string][]TrendObservation{}
	for _, o := range trendObservations {
		sources, reasons := o.Sources, o.Reasons
		if sources == nil {
			sources = map[string]int64{}
		}
		if reasons == nil {
			reasons = []string{}
		}
		byTrend[o.TrendID] = append(byTrend[o.TrendID], TrendObservation{At: format(o.ObservedAt), Status: normalizeTrendStatus(o.Status),
			Detection: o.Detection, Items: o.Items, Sources: sources, Reasons: reasons, Wave: waveNumber(o.Wave), Share24h: o.Share24h,
			Score: observationScore(o)})
	}
	for _, trend := range trends {
		evidence := []string{}
		for _, id := range trend.EvidenceDocumentIDs {
			if item, ok := itemOf[id]; ok && !slices.Contains(evidence, item) {
				evidence = append(evidence, item)
			}
		}
		observations := byTrend[trend.ID]
		if observations == nil {
			observations = []TrendObservation{}
		}
		eng := engagementSummary(trend.Engagement, itemOf)
		commentItemIDs := append([]string{}, evidence...)
		if eng != nil {
			for _, id := range eng.TopItemIDs {
				if !slices.Contains(commentItemIDs, id) {
					commentItemIDs = append(commentItemIDs, id)
				}
			}
		}
		snapshot.Trends = append(snapshot.Trends, Trend{ID: trend.ID, TopicID: trend.TopicID, Title: trend.Title, Status: normalizeTrendStatus(trend.Status),
			CreatedAt: format(trend.CreatedAt), UpdatedAt: format(trend.UpdatedAt), Observations: observations, EvidenceIDs: evidence,
			Analysis: trendAnalysis(trend.Analysis), Wave: waveNumber(trend.Wave), Waves: trendWaves(trend.Waves), Share24h: trend.Share24h,
			PreTrendShare: trend.PreTrendShare, EndLevel: trend.EndLevel, DipThreshold: trend.DipThreshold, Dynamics: trendDynamics(trend.Dynamics),
			TitleOverride: trend.TitleOverride, ReanalyzeRequestedAt: optionalTime(trend.ReanalyzeRequestedAt),
			DismissedBy: trend.DismissedBy, Dismissal: trendDismissal(trend.Dismissal), Label: trendLabel(trend.Label),
			TopicAtOpen: trend.TopicAtOpen, LatestScore: trend.LatestScore, Episode: trend.Episode, StoryEvents: storyEvents(trend.StoryEvents),
			Engagement: eng, TopComments: topTrendComments(commentItemIDs, commentsByItem, urlByItem, maxCommentsPerTrend)})
	}
	if !latest.IsZero() {
		value := format(latest)
		snapshot.UpdatedAt = &value
	}
	return snapshot, nil
}

// waveNumber returns the stored wave, or 1 when it is missing or invalid (records written before lifecycle v2).
//
// @param stored the `wave` field as read from MongoDB; nil when absent or null.
// @returns the wave number, at least 1.
func waveNumber(stored *int64) int64 {
	if stored == nil || *stored < 1 {
		return 1
	}
	return *stored
}

// trendWaves maps the stored `waves` array to the API shape, keeping the Processor's order.
//
// @param stored the stored waves; nil on trends written before lifecycle v2.
// @returns the waves with RFC 3339 times, never nil so the API always sends an array.
func trendWaves(stored []storedTrendWave) []TrendWave {
	waves := make([]TrendWave, 0, len(stored))
	for _, wave := range stored {
		var peakAt *string
		if wave.PeakAt != nil {
			value := format(*wave.PeakAt)
			peakAt = &value
		}
		waves = append(waves, TrendWave{Wave: wave.Wave, StartedAt: format(wave.StartedAt), PeakAt: peakAt, PeakShare: wave.PeakShare})
	}
	return waves
}

// topicObservation maps a stored observation; authors are unknown when no channel could be identified.
func topicObservation(o storedTopicObservation) TopicObservation {
	var authors *int64
	if o.Channels > 0 || o.UnknownItems == 0 {
		value := o.Channels
		authors = &value
	}
	coverage := "Collection coverage unknown."
	if o.CoverageStart != nil {
		coverage = fmt.Sprintf("Collection coverage since %s; earlier windows are not observed.", format(*o.CoverageStart))
	}
	reasons := o.Reasons
	if reasons == nil {
		reasons = []string{}
	}
	return TopicObservation{ID: o.ID, At: format(o.ObservedAt), Status: o.Status, EnoughData: o.Conditions.EnoughData, Direction: o.Direction,
		Items: o.Items, Authors: authors, Platforms: o.Platforms, OutsideSeedRatio: o.OutsideSeedRatio, Reasons: reasons, Coverage: coverage,
		Share24h: o.Share24h, Detection: o.Detection}
}

// normalizeTrendStatus maps legacy trend status names (PEAKED) to their canonical value (STABLE).
func normalizeTrendStatus(status string) string {
	if status == "PEAKED" {
		return "STABLE"
	}
	return status
}

// dailyCounts groups each topic's member documents of its latest clustering run by local publication day and source.
//
// Assignments are written per run, so only rows of the topic's own `last_run_id` describe its current membership.
// Returns a map from topic ID to days in ascending order; topics without assignments are absent.
func (r *Repository) dailyCounts(ctx context.Context, topics []storedTopic) (map[string][]DailyCount, error) {
	runOf := make(map[string]string, len(topics))
	runIDs, topicIDs := []string{}, make([]string, 0, len(topics))
	for _, topic := range topics {
		topicIDs = append(topicIDs, topic.ID)
		if topic.LastRunID == "" {
			continue
		}
		runOf[topic.ID] = topic.LastRunID
		if !slices.Contains(runIDs, topic.LastRunID) {
			runIDs = append(runIDs, topic.LastRunID)
		}
	}
	result := map[string][]DailyCount{}
	if len(runIDs) == 0 {
		return result, nil
	}
	pipeline := mongo.Pipeline{
		{{Key: "$match", Value: bson.M{"run_id": bson.M{"$in": runIDs}, "topic_id": bson.M{"$in": topicIDs}, "published_at": bson.M{"$type": "date"}}}},
		{{Key: "$group", Value: bson.M{
			"_id": bson.M{"topic": "$topic_id", "run": "$run_id", "source": "$source",
				"day": bson.M{"$dateToString": bson.M{"format": "%Y-%m-%d", "date": "$published_at", "timezone": displayTimezone}}},
			"count": bson.M{"$sum": 1},
		}}},
		{{Key: "$sort", Value: bson.D{{Key: "_id.topic", Value: 1}, {Key: "_id.day", Value: 1}, {Key: "_id.source", Value: 1}}}},
	}
	cursor, err := r.assignments.Aggregate(ctx, pipeline)
	if err != nil {
		return nil, classify(ctx, "aggregate topic assignments", err)
	}
	var rows []struct {
		Key struct {
			Topic  string `bson:"topic"`
			Run    string `bson:"run"`
			Source string `bson:"source"`
			Day    string `bson:"day"`
		} `bson:"_id"`
		Count int64 `bson:"count"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, classify(ctx, "decode topic assignments", err)
	}
	for _, row := range rows {
		if runOf[row.Key.Topic] != row.Key.Run {
			continue
		}
		days := result[row.Key.Topic]
		if len(days) == 0 || days[len(days)-1].Date != row.Key.Day {
			days = append(days, DailyCount{Date: row.Key.Day, Counts: map[string]int64{}})
		}
		days[len(days)-1].Counts[row.Key.Source] += row.Count
		result[row.Key.Topic] = days
	}
	return result, nil
}

// memberItems maps up to `limit` document IDs to distinct content item IDs, keeping order and skipping unknown documents.
func memberItems(documentIDs []string, limit int, itemOf map[string]string) []string {
	items := []string{}
	for _, id := range documentIDs[:min(limit, len(documentIDs))] {
		if item, ok := itemOf[id]; ok && !slices.Contains(items, item) {
			items = append(items, item)
		}
	}
	return items
}

// latestPerSubject loads the newest observations per subject, returned oldest first within each subject.
func (r *Repository) latestPerSubject(ctx context.Context, collection *mongo.Collection, field string, ids []string, target any) error {
	pipeline := mongo.Pipeline{
		stage("$match", bson.M{field: bson.M{"$in": ids}}),
		stage("$group", bson.M{"_id": "$" + field, "rows": bson.M{"$topN": bson.M{
			"n": maxObservationsPerTopic, "sortBy": bson.D{{Key: "observed_at", Value: -1}, {Key: "_id", Value: -1}}, "output": "$$ROOT",
		}}}),
		stage("$project", bson.M{"rows": bson.M{"$reverseArray": "$rows"}}),
		stage("$unwind", "$rows"), stage("$replaceRoot", bson.M{"newRoot": "$rows"}),
	}

	cursor, err := collection.Aggregate(ctx, pipeline)
	if err != nil {
		return classify(ctx, "aggregate "+collection.Name(), err)
	}
	if err := cursor.All(ctx, target); err != nil {
		return classify(ctx, "decode "+collection.Name(), err)
	}
	return nil
}

// documentItems maps document IDs to their content item IDs.
func (r *Repository) documentItems(ctx context.Context, documentIDs []string) (map[string]string, error) {
	var rows []struct {
		ID     string `bson:"_id"`
		ItemID string `bson:"content_item_id"`
	}
	if err := r.find(ctx, r.documents, bson.M{"_id": bson.M{"$in": documentIDs}}, options.Find().SetProjection(bson.M{"content_item_id": 1}), &rows, "item documents"); err != nil {
		return nil, err
	}
	items := make(map[string]string, len(rows))
	for _, row := range rows {
		items[row.ID] = row.ItemID
	}
	return items, nil
}

// evidenceItems builds dashboard items from each item's observations, newest content last.
func (r *Repository) evidenceItems(ctx context.Context, itemOf map[string]string) ([]Item, error) {
	ids := []string{}
	for _, id := range itemOf {
		if !slices.Contains(ids, id) {
			ids = append(ids, id)
		}
	}
	slices.Sort(ids)
	membership := map[string]*string{}
	var memberships []struct {
		ID         string `bson:"_id"`
		Membership *struct {
			TopicID *string `bson:"topic_id"`
		} `bson:"topic_membership"`
	}
	if err := r.find(ctx, r.items, bson.M{"_id": bson.M{"$in": ids}}, options.Find().SetProjection(bson.M{"topic_membership": 1}), &memberships, "content items"); err != nil {
		return nil, err
	}
	for _, row := range memberships {
		if row.Membership != nil {
			membership[row.ID] = row.Membership.TopicID
		}
	}
	var observations []struct {
		ItemID      string  `bson:"content_item_id"`
		Source      string  `bson:"source"`
		URL         string  `bson:"url"`
		PublishedAt *string `bson:"published_at"`
		CollectedAt string  `bson:"collected_at"`
		Content     struct {
			Title    *string `bson:"title"`
			Text     *string `bson:"text"`
			Language *string `bson:"language"`
		} `bson:"content"`
		Author struct {
			ExternalID  *string `bson:"external_id"`
			Username    *string `bson:"username"`
			DisplayName *string `bson:"display_name"`
		} `bson:"author"`
		Metrics *struct {
			ObservedAt string `bson:"observed_at"`
			Metrics    `bson:",inline"`
		} `bson:"metrics"`
		Discovery Discovery `bson:"discovery"`
	}
	projection := bson.M{"content_item_id": 1, "source": 1, "url": 1, "published_at": 1, "collected_at": 1, "content.title": 1,
		"content.text": 1, "content.language": 1, "author": 1, "metrics": 1, "discovery": 1}
	cursor, err := r.observations.Aggregate(ctx, mongo.Pipeline{
		stage("$match", bson.M{"content_item_id": bson.M{"$in": ids}}),
		stage("$project", projection),
		stage("$group", bson.M{"_id": "$content_item_id", "rows": bson.M{"$topN": bson.M{"n": maxMetricPoints, "sortBy": bson.D{{Key: "collected_at", Value: -1}, {Key: "_id", Value: -1}}, "output": "$$ROOT"}}}),
		stage("$unwind", "$rows"), stage("$replaceRoot", bson.M{"newRoot": "$rows"}),
		stage("$sort", bson.D{{Key: "content_item_id", Value: 1}, {Key: "collected_at", Value: 1}, {Key: "_id", Value: 1}}),
	})
	if err != nil {
		return nil, classify(ctx, "read bounded evidence observations", err)
	}
	if err := cursor.All(ctx, &observations); err != nil {
		return nil, err
	}
	items := []Item{}
	index := map[string]int{}
	for _, o := range observations {
		position, seen := index[o.ItemID]
		if !seen {
			position = len(items)
			index[o.ItemID] = position
			items = append(items, Item{ID: o.ItemID, Observations: []MetricPoint{}, TopicID: membership[o.ItemID]})
		}
		item := &items[position]
		item.Source, item.URL, item.CollectedAt, item.PublishedAt = o.Source, o.URL, o.CollectedAt, o.PublishedAt
		item.Title, item.Text, item.Language = o.Content.Title, truncate(o.Content.Text), o.Content.Language
		item.Author = firstNonEmpty(o.Author.DisplayName, o.Author.Username, o.Author.ExternalID)
		item.Discovery = o.Discovery
		if o.Metrics != nil {
			item.Observations = append(item.Observations, MetricPoint{At: o.Metrics.ObservedAt, Metrics: o.Metrics.Metrics})
			if len(item.Observations) > maxMetricPoints {
				item.Observations = item.Observations[1:]
			}
		}
	}
	return items, nil
}

// find decodes every matching document.
func (r *Repository) find(ctx context.Context, collection *mongo.Collection, filter bson.M, opts *options.FindOptionsBuilder, target any, name string) error {
	cursor, err := collection.Find(ctx, filter, opts)
	if err != nil {
		return classify(ctx, "find "+name, err)
	}
	if err := cursor.All(ctx, target); err != nil {
		return classify(ctx, "decode "+name, err)
	}
	return nil
}

// truncate bounds long texts (transcripts) in the snapshot.
func truncate(text *string) *string {
	if text == nil {
		return nil
	}
	runes := []rune(*text)
	if len(runes) <= maxTextRunes {
		return text
	}
	value := string(runes[:maxTextRunes]) + "…"
	return &value
}

// firstNonEmpty returns the first set author label, or "Unknown author".
func firstNonEmpty(values ...*string) string {
	for _, value := range values {
		if value != nil && *value != "" {
			return *value
		}
	}
	return "Unknown author"
}

// format renders a UTC RFC 3339 timestamp.
func format(value time.Time) string { return value.UTC().Format(time.RFC3339Nano) }

// classify keeps context errors and maps transient driver failures to ErrDatabaseUnavailable.
func classify(ctx context.Context, operation string, err error) error {
	switch {
	case ctx.Err() != nil:
		return fmt.Errorf("%s: %w", operation, ctx.Err())
	case mongo.IsNetworkError(err), mongo.IsTimeout(err):
		return fmt.Errorf("%s: %w", operation, errors.Join(ErrDatabaseUnavailable, err))
	default:
		return fmt.Errorf("%s: %w", operation, err)
	}
}

// SetTopicCategory persists or clears a human review category override on one topic without modifying `analysis`,
// and records a `set_category` manual action with the previous and new override values.
//
// @returns the new override (nil when cleared); ErrTopicNotFound, ErrInvalidTopicCategory or a storage error.
func (r *Repository) SetTopicCategory(ctx context.Context, topicID string, category *TopicCategory) (*TopicCategoryOverride, error) {
	if category != nil && !category.IsValid() {
		return nil, ErrInvalidTopicCategory
	}
	var value *string
	if category != nil {
		text := string(*category)
		value = &text
	}
	now, err := r.setTopicOverride(ctx, topicID, "category_override", value, ActionSetCategory)
	if err != nil || category == nil {
		return nil, err
	}
	return &TopicCategoryOverride{Value: *category, UpdatedAt: format(now)}, nil
}

// SetTopicDomain persists or clears a human domain override on one topic (plan v0.9.1 3.13, ADR-0047) and records
// a `set_domain` manual action. Only `domain_override` changes: identity, membership, `analysis` (so the category)
// and trends are untouched.
//
// @returns the new override (nil when cleared); ErrTopicNotFound, ErrInvalidTopicDomain or a storage error.
func (r *Repository) SetTopicDomain(ctx context.Context, topicID string, domain *TopicDomain) (*TopicDomainOverride, error) {
	if domain != nil && !domain.IsValid() {
		return nil, ErrInvalidTopicDomain
	}
	var value *string
	if domain != nil {
		text := string(*domain)
		value = &text
	}
	now, err := r.setTopicOverride(ctx, topicID, "domain_override", value, ActionSetDomain)
	if err != nil || domain == nil {
		return nil, err
	}
	return &TopicDomainOverride{Value: *domain, UpdatedAt: format(now)}, nil
}

// setTopicOverride sets (value non-nil) or unsets one `{value, updated_at}` override field of a topic and records
// the manual action with the previous and new values.
//
// @param field the topic field, `category_override` or `domain_override`.
// @returns the write time; ErrTopicNotFound or a storage error.
func (r *Repository) setTopicOverride(ctx context.Context, topicID, field string, value *string, action ActionKind) (time.Time, error) {
	if topicID == "" {
		return time.Time{}, ErrTopicNotFound
	}
	now := r.now()
	update := bson.M{"$unset": bson.M{field: ""}}
	var after any
	if value != nil {
		update = bson.M{"$set": bson.M{field: storedOverride{Value: *value, UpdatedAt: now}}}
		after = *value
	}
	var previous storedTopic
	err := r.topics.FindOneAndUpdate(ctx, bson.M{"_id": topicID}, update,
		options.FindOneAndUpdate().SetProjection(bson.M{field: 1}).SetReturnDocument(options.Before)).Decode(&previous)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return time.Time{}, ErrTopicNotFound
	}
	if err != nil {
		return time.Time{}, classify(ctx, "set topic "+field, err)
	}
	stored := previous.CategoryOverride
	if field == "domain_override" {
		stored = previous.DomainOverride
	}
	var before any
	if stored != nil {
		before = stored.Value
	}
	if err := r.recordAction(ctx, storedAction{Subject: ActionSubjectTopic, SubjectID: topicID, Action: action,
		Before: bson.M{field: before}, After: bson.M{field: after}, At: now}); err != nil {
		return time.Time{}, err
	}
	return now, nil
}

// topicCategoryOverride converts a stored human category override for the API; nil stays nil.
func topicCategoryOverride(stored *storedOverride) *TopicCategoryOverride {
	if stored == nil {
		return nil
	}
	category := TopicCategory(stored.Value)
	if !category.IsValid() {
		return nil
	}
	return &TopicCategoryOverride{Value: category, UpdatedAt: format(stored.UpdatedAt)}
}

// topicDomainOverride converts a stored human domain override for the API; nil and unknown values become nil.
func topicDomainOverride(stored *storedOverride) *TopicDomainOverride {
	if stored == nil {
		return nil
	}
	domain := TopicDomain(stored.Value)
	if !domain.IsValid() {
		return nil
	}
	return &TopicDomainOverride{Value: domain, UpdatedAt: format(stored.UpdatedAt)}
}

// topicAnalysis converts a stored analysis for the API; nil stays nil.
func topicAnalysis(stored *storedAnalysis) *TopicAnalysis {
	if stored == nil {
		return nil
	}
	probabilities := stored.CoherenceProbabilities
	if probabilities == nil {
		probabilities = map[string]float64{}
	}
	keyPoints := stored.KeyPoints
	if keyPoints == nil {
		keyPoints = []string{}
	}
	domainProbabilities := stored.DomainProbabilities
	if domainProbabilities == nil {
		domainProbabilities = map[string]float64{}
	}
	return &TopicAnalysis{Name: stored.Name, Summary: stored.Summary, KeyPoints: keyPoints, Coherence: stored.Coherence,
		CoherenceProbabilities: probabilities, Scope: stored.Scope, Domain: stored.Domain, DomainProbabilities: domainProbabilities,
		Flagged: stored.Flagged, Model: stored.Model,
		AnalyzedAt: format(stored.AnalyzedAt)}
}

// normalizeAudienceGuidance ensures empty slices/maps serialize as []/{} instead of null.
func normalizeAudienceGuidance(stored *AudienceGuidance) *AudienceGuidance {
	if stored == nil {
		return nil
	}
	probs := stored.Probabilities
	if probs == nil {
		probs = map[string]float64{}
	}
	actions := stored.Actions
	if actions == nil {
		actions = []string{}
	}
	return &AudienceGuidance{
		Stance: stored.Stance, Probabilities: probs, Rationale: stored.Rationale, Actions: actions,
	}
}

// normalizeTrendGuidance converts stored guidance for the API; nil stays nil for older analyses.
func normalizeTrendGuidance(stored *TrendGuidance) *TrendGuidance {
	if stored == nil || (stored.Marketing == nil && stored.SocialManagement == nil) {
		return nil
	}
	return &TrendGuidance{
		Marketing:        normalizeAudienceGuidance(stored.Marketing),
		SocialManagement: normalizeAudienceGuidance(stored.SocialManagement),
	}
}

// trendAnalysis converts a stored trend analysis for the API; nil stays nil and empty slices serialize as [].
func trendAnalysis(stored *storedTrendAnalysis) *TrendAnalysis {
	if stored == nil {
		return nil
	}
	keyEvents := stored.KeyEvents
	if keyEvents == nil {
		keyEvents = []string{}
	}
	entities := stored.Entities
	if entities == nil {
		entities = []string{}
	}
	recommendations := stored.Recommendations
	if recommendations == nil {
		recommendations = []string{}
	}
	riskProbs := stored.RiskProbabilities
	if riskProbs == nil {
		riskProbs = map[string]float64{}
	}
	onStoryProbs := stored.OnStoryProbabilities
	if onStoryProbs == nil {
		onStoryProbs = map[string]float64{}
	}
	return &TrendAnalysis{
		Title: stored.Title, Development: stored.Development, Summary: stored.Summary, KeyEvents: keyEvents, Entities: entities,
		Sentiment: stored.Sentiment, SentimentChoice: stored.SentimentChoice, Risk: stored.Risk, RiskProbabilities: riskProbs,
		OnStory: stored.OnStory, OnStoryProbabilities: onStoryProbs,
		Recommendations: recommendations, Guidance: normalizeTrendGuidance(stored.Guidance),
		Model: stored.Model, GeneratedAt: format(stored.GeneratedAt),
	}
}

// ManualActionsCollection stores the history of human topic and trend actions.
const ManualActionsCollection = "manual_actions"

// maxActions bounds `GET /actions`.
const maxActions = 50

// storedHidden is `topics.hidden` as the Backend writes it and the Processor reads it.
type storedHidden struct {
	Reason string    `bson:"reason"`
	Note   string    `bson:"note"`
	At     time.Time `bson:"at"`
}

// storedDismissal is `trends.dismissal`.
type storedDismissal struct {
	Reason       string    `bson:"reason"`
	Note         string    `bson:"note"`
	At           time.Time `bson:"at"`
	StatusBefore string    `bson:"status_before"`
}

// storedLabel is `trends.label`.
type storedLabel struct {
	Value string    `bson:"value"`
	Note  string    `bson:"note"`
	At    time.Time `bson:"at"`
}

// storedAction is one `manual_actions` document; Before and After hold only the fields the action changed.
type storedAction struct {
	ID        string        `bson:"_id"`
	Subject   ActionSubject `bson:"subject"`
	SubjectID string        `bson:"subject_id"`
	Action    ActionKind    `bson:"action"`
	Reason    *string       `bson:"reason"`
	Note      string        `bson:"note"`
	Before    bson.M        `bson:"before"`
	After     bson.M        `bson:"after"`
	At        time.Time     `bson:"at"`
}

// EnsureIndexes creates the `manual_actions (subject_id, at)` index used by the action history.
//
// @param database the application database.
// @returns a wrapped ErrDatabaseUnavailable when the index could not be created.
func EnsureIndexes(ctx context.Context, database *mongo.Database) error {
	// These indexes serve latest-observation lookups and current-membership aggregates in bounded API reads.
	for _, spec := range []struct {
		name  string
		keys  bson.D
		index string
	}{
		{"topics", bson.D{{Key: "namespace", Value: 1}, {Key: "last_seen_at", Value: -1}, {Key: "_id", Value: 1}}, "api_topics_namespace_recent"},
		{"trends", bson.D{{Key: "topic_id", Value: 1}, {Key: "namespace", Value: 1}, {Key: "status", Value: 1}, {Key: "updated_at", Value: -1}, {Key: "_id", Value: 1}}, "api_trends_topic_open"},
		{"topic_observations", bson.D{{Key: "topic_id", Value: 1}, {Key: "observed_at", Value: -1}, {Key: "_id", Value: -1}}, "api_topic_latest"},
		{"trend_observations", bson.D{{Key: "trend_id", Value: 1}, {Key: "observed_at", Value: -1}, {Key: "_id", Value: -1}}, "api_trend_latest"},
		{"topic_assignments", bson.D{{Key: "topic_id", Value: 1}, {Key: "run_id", Value: 1}, {Key: "published_at", Value: 1}, {Key: "source", Value: 1}}, "api_current_membership_days"},
	} {
		if _, err := database.Collection(spec.name).Indexes().CreateOne(ctx, mongo.IndexModel{Keys: spec.keys, Options: options.Index().SetName(spec.index).SetCollation(&options.Collation{Locale: "vi", Strength: 2})}); err != nil {
			return classify(ctx, "create API read index", err)
		}
	}

	_, err := database.Collection(ManualActionsCollection).Indexes().CreateOne(ctx, mongo.IndexModel{
		Keys: bson.D{{Key: "subject_id", Value: 1}, {Key: "at", Value: -1}}, Options: options.Index().SetName("manual_action_subject_at"),
	})
	if err != nil {
		return fmt.Errorf("create manual action indexes: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	return nil
}

// newActionID returns a time-ordered UUID v7 string.
func newActionID() (string, error) {
	id, err := uuid.NewV7()
	if err != nil {
		return "", fmt.Errorf("generate manual action id: %w", err)
	}
	return id.String(), nil
}

// recordAction assigns an ID and inserts one history entry.
//
// The subject's state change is written first; without a replica set there is no transaction, so a failed
// insert leaves the change in place and is reported to the caller as an error.
func (r *Repository) recordAction(ctx context.Context, action storedAction) error {
	id, err := r.newID()
	if err != nil {
		return err
	}
	action.ID = id
	if _, err := r.actions.InsertOne(ctx, action); err != nil {
		return classify(ctx, "insert manual action", err)
	}
	return nil
}

// validNote reports whether a note fits MaxActionNoteRunes.
func validNote(note string) bool { return utf8.RuneCountInString(note) <= MaxActionNoteRunes }

// HideTopic marks a topic hidden (replacing an earlier hide) and records a `hide` action.
//
// @param reason one of SPAM, DUPLICATE, OUT_OF_SCOPE, OTHER.
// @param note optional free text, at most MaxActionNoteRunes.
// @returns the stored hide state; ErrTopicNotFound, ErrInvalidActionValue or a storage error.
func (r *Repository) HideTopic(ctx context.Context, topicID string, reason HideReason, note string) (*TopicHidden, error) {
	if !reason.IsValid() || !validNote(note) {
		return nil, ErrInvalidActionValue
	}
	now := r.now()
	hidden := storedHidden{Reason: string(reason), Note: note, At: now}
	var previous storedTopic
	err := r.topics.FindOneAndUpdate(ctx, bson.M{"_id": topicID}, bson.M{"$set": bson.M{"hidden": hidden}},
		options.FindOneAndUpdate().SetProjection(bson.M{"hidden": 1}).SetReturnDocument(options.Before)).Decode(&previous)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return nil, ErrTopicNotFound
	}
	if err != nil {
		return nil, classify(ctx, "hide topic", err)
	}
	reasonText := string(reason)
	if err := r.recordAction(ctx, storedAction{Subject: ActionSubjectTopic, SubjectID: topicID, Action: ActionHide, Reason: &reasonText,
		Note: note, Before: bson.M{"hidden": optional(previous.Hidden)}, After: bson.M{"hidden": hidden}, At: now}); err != nil {
		return nil, err
	}
	return topicHidden(&hidden), nil
}

// UnhideTopic removes a topic's hide state and records an `unhide` action.
//
// @returns ErrTopicNotFound, ErrActionConflict when the topic is not hidden, or a storage error.
func (r *Repository) UnhideTopic(ctx context.Context, topicID string) error {
	var previous storedTopic
	err := r.topics.FindOneAndUpdate(ctx, bson.M{"_id": topicID, "hidden": bson.M{"$type": "object"}}, bson.M{"$unset": bson.M{"hidden": ""}},
		options.FindOneAndUpdate().SetProjection(bson.M{"hidden": 1}).SetReturnDocument(options.Before)).Decode(&previous)
	if errors.Is(err, mongo.ErrNoDocuments) {
		if exists, existsErr := r.exists(ctx, r.topics, topicID); existsErr != nil {
			return existsErr
		} else if !exists {
			return ErrTopicNotFound
		}
		return ErrActionConflict
	}
	if err != nil {
		return classify(ctx, "unhide topic", err)
	}
	return r.recordAction(ctx, storedAction{Subject: ActionSubjectTopic, SubjectID: topicID, Action: ActionUnhide,
		Before: bson.M{"hidden": optional(previous.Hidden)}, After: bson.M{"hidden": nil}, At: r.now()})
}

// DismissTrend sets a trend to DISMISSED by the user, blocks new trends of its topic for TrendBlockDuration,
// and records a `dismiss` action.
//
// @param reason one of FALSE_ALARM, NOT_AN_EVENT, DUPLICATE, OTHER.
// @returns the new trend state; ErrTrendNotFound, ErrInvalidActionValue, ErrActionConflict when the trend is
// ENDED, ARCHIVED or already DISMISSED (or changed concurrently), or a storage error.
func (r *Repository) DismissTrend(ctx context.Context, trendID string, reason DismissReason, note string) (TrendDismissalUpdate, error) {
	if !reason.IsValid() || !validNote(note) {
		return TrendDismissalUpdate{}, ErrInvalidActionValue
	}
	trend, err := r.findTrend(ctx, trendID)
	if err != nil {
		return TrendDismissalUpdate{}, err
	}
	if trend.Status == TrendStatusEnded || trend.Status == TrendStatusArchived || trend.Status == TrendStatusDismissed ||
		(trend.DismissedBy != nil && *trend.DismissedBy == DismissedByUser) {
		return TrendDismissalUpdate{}, ErrActionConflict
	}
	now := r.now()
	dismissal := storedDismissal{Reason: string(reason), Note: note, At: now, StatusBefore: trend.Status}
	// Matching the read status keeps the dismissal atomic against a concurrent Processor status change.
	result, err := r.trends.UpdateOne(ctx, bson.M{"_id": trendID, "status": trend.Status, "dismissed_by": bson.M{"$ne": DismissedByUser}},
		bson.M{"$set": bson.M{"status": TrendStatusDismissed, "dismissed_by": DismissedByUser, "dismissal": dismissal}})
	if err != nil {
		return TrendDismissalUpdate{}, classify(ctx, "dismiss trend", err)
	}
	if result.MatchedCount == 0 {
		return TrendDismissalUpdate{}, ErrActionConflict
	}
	blockedUntil := now.Add(TrendBlockDuration)
	previousBlock, err := r.setTrendBlock(ctx, trend.TopicID, &blockedUntil)
	if err != nil {
		return TrendDismissalUpdate{}, err
	}
	reasonText := string(reason)
	if err := r.recordAction(ctx, storedAction{Subject: ActionSubjectTrend, SubjectID: trendID, Action: ActionDismiss, Reason: &reasonText, Note: note,
		Before: bson.M{"status": trend.Status, "dismissed_by": trend.DismissedBy, "dismissal": nil, "trend_blocked_until": previousBlock},
		After:  bson.M{"status": TrendStatusDismissed, "dismissed_by": DismissedByUser, "dismissal": dismissal, "trend_blocked_until": blockedUntil},
		At:     now}); err != nil {
		return TrendDismissalUpdate{}, err
	}
	by, until := DismissedByUser, format(blockedUntil)
	return TrendDismissalUpdate{TrendID: trendID, TopicID: trend.TopicID, Status: TrendStatusDismissed, DismissedBy: &by,
		Dismissal: trendDismissal(&dismissal), TrendBlockedUntil: &until}, nil
}

// RestoreTrend reverses a user dismissal: the trend gets its status_before back, the dismissal is cleared and the
// topic's trend_blocked_until is removed; records a `restore` action.
//
// @returns the restored trend state; ErrTrendNotFound, ErrActionConflict unless the user dismissed the trend, or a storage error.
func (r *Repository) RestoreTrend(ctx context.Context, trendID string) (TrendDismissalUpdate, error) {
	trend, err := r.findTrend(ctx, trendID)
	if err != nil {
		return TrendDismissalUpdate{}, err
	}
	if trend.DismissedBy == nil || *trend.DismissedBy != DismissedByUser || trend.Dismissal == nil || trend.Dismissal.StatusBefore == "" {
		return TrendDismissalUpdate{}, ErrActionConflict
	}
	now := r.now()
	result, err := r.trends.UpdateOne(ctx, bson.M{"_id": trendID, "dismissed_by": DismissedByUser},
		bson.M{"$set": bson.M{"status": trend.Dismissal.StatusBefore}, "$unset": bson.M{"dismissed_by": "", "dismissal": ""}})
	if err != nil {
		return TrendDismissalUpdate{}, classify(ctx, "restore trend", err)
	}
	if result.MatchedCount == 0 {
		return TrendDismissalUpdate{}, ErrActionConflict
	}
	previousBlock, err := r.setTrendBlock(ctx, trend.TopicID, nil)
	if err != nil {
		return TrendDismissalUpdate{}, err
	}
	if err := r.recordAction(ctx, storedAction{Subject: ActionSubjectTrend, SubjectID: trendID, Action: ActionRestore,
		Before: bson.M{"status": trend.Status, "dismissed_by": DismissedByUser, "dismissal": trend.Dismissal, "trend_blocked_until": previousBlock},
		After:  bson.M{"status": trend.Dismissal.StatusBefore, "dismissed_by": nil, "dismissal": nil, "trend_blocked_until": nil},
		At:     now}); err != nil {
		return TrendDismissalUpdate{}, err
	}
	return TrendDismissalUpdate{TrendID: trendID, TopicID: trend.TopicID, Status: trend.Dismissal.StatusBefore}, nil
}

// SetTrendLabel sets (or clears with nil) a trend's evaluation label and records a `label` action.
//
// @param value CONFIRMED, FALSE_ALARM, or nil to clear.
// @returns the new label (nil when cleared); ErrTrendNotFound, ErrInvalidActionValue or a storage error.
func (r *Repository) SetTrendLabel(ctx context.Context, trendID string, value *TrendLabelValue, note string) (*TrendLabel, error) {
	if (value != nil && !value.IsValid()) || !validNote(note) {
		return nil, ErrInvalidActionValue
	}
	now := r.now()
	var label *storedLabel
	if value != nil {
		label = &storedLabel{Value: string(*value), Note: note, At: now}
	}
	var previous storedTrend
	err := r.trends.FindOneAndUpdate(ctx, bson.M{"_id": trendID}, bson.M{"$set": bson.M{"label": label}},
		options.FindOneAndUpdate().SetProjection(bson.M{"label": 1}).SetReturnDocument(options.Before)).Decode(&previous)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return nil, ErrTrendNotFound
	}
	if err != nil {
		return nil, classify(ctx, "set trend label", err)
	}
	if err := r.recordAction(ctx, storedAction{Subject: ActionSubjectTrend, SubjectID: trendID, Action: ActionLabel, Note: note,
		Before: bson.M{"label": optional(previous.Label)}, After: bson.M{"label": optional(label)}, At: now}); err != nil {
		return nil, err
	}
	return trendLabel(label), nil
}

// ListActions returns the newest manual actions first, at most maxActions.
//
// @param subjectID a topic or trend ID; "" lists actions on every subject.
func (r *Repository) ListActions(ctx context.Context, subjectID string) ([]ManualAction, error) {
	filter := bson.M{}
	if subjectID != "" {
		filter["subject_id"] = subjectID
	}
	cursor, err := r.actions.Find(ctx, filter, options.Find().SetSort(bson.D{{Key: "at", Value: -1}, {Key: "_id", Value: -1}}).SetLimit(maxActions))
	if err != nil {
		return nil, classify(ctx, "find manual actions", err)
	}
	defer func() { _ = cursor.Close(ctx) }()
	actions := []ManualAction{}
	for cursor.Next(ctx) {
		var stored storedAction
		if err := cursor.Decode(&stored); err != nil {
			return nil, classify(ctx, "decode manual action", err)
		}
		actions = append(actions, ManualAction{ID: stored.ID, Subject: stored.Subject, SubjectID: stored.SubjectID, Action: stored.Action,
			Reason: stored.Reason, Note: stored.Note, Before: actionFields(stored.Before), After: actionFields(stored.After), At: format(stored.At)})
	}
	if err := cursor.Err(); err != nil {
		return nil, classify(ctx, "iterate manual actions", err)
	}
	return actions, nil
}

// TopicAnalysesCollection holds one record per LLM analysis of a topic; the Processor writes it.
const TopicAnalysesCollection = "topic_analyses"

// TrendAnalysesCollection holds one record per LLM analysis of a trend; the Processor writes it.
const TrendAnalysesCollection = "trend_analyses"

// maxTopicAnalyses bounds `GET /topics/:id/analyses` and `GET /trends/:id/analyses`; a subject analyzed every 6-hour run for 30 days has 120.
const maxTopicAnalyses = 200

// ListTopicAnalyses returns the analysis history of one topic, oldest first.
//
// @param topicID the topic.
// @returns the analyses (empty when the topic has none or does not exist), or a classified database error.
func (r *Repository) ListTopicAnalyses(ctx context.Context, topicID string) ([]TopicAnalysisRecord, error) {
	cursor, err := r.analyses.Find(ctx, bson.M{"topic_id": topicID},
		options.Find().SetSort(bson.D{{Key: "evaluated_at", Value: 1}, {Key: "_id", Value: 1}}).SetLimit(maxTopicAnalyses))
	if err != nil {
		return nil, classify(ctx, "find topic analyses", err)
	}
	defer func() { _ = cursor.Close(ctx) }()
	analyses := []TopicAnalysisRecord{}
	for cursor.Next(ctx) {
		var stored struct {
			TopicAnalysisRecord `bson:",inline"`
			EvaluatedAt         time.Time `bson:"evaluated_at"`
		}
		if err := cursor.Decode(&stored); err != nil {
			return nil, classify(ctx, "decode topic analysis", err)
		}
		analysis := stored.TopicAnalysisRecord
		analysis.EvaluatedAt = format(stored.EvaluatedAt)
		analyses = append(analyses, analysis)
	}
	if err := cursor.Err(); err != nil {
		return nil, classify(ctx, "iterate topic analyses", err)
	}
	return analyses, nil
}

// ListTrendAnalyses returns the analysis history of one trend, oldest first.
//
// @param trendID the trend.
// @returns the analyses (empty when the trend has none or does not exist), or a classified database error.
func (r *Repository) ListTrendAnalyses(ctx context.Context, trendID string) ([]TrendAnalysisRecord, error) {
	cursor, err := r.trendAnalyses.Find(ctx, bson.M{"trend_id": trendID},
		options.Find().SetSort(bson.D{{Key: "evaluated_at", Value: 1}, {Key: "_id", Value: 1}}).SetLimit(maxTopicAnalyses))
	if err != nil {
		return nil, classify(ctx, "find trend analyses", err)
	}
	defer func() { _ = cursor.Close(ctx) }()
	analyses := []TrendAnalysisRecord{}
	for cursor.Next(ctx) {
		var stored struct {
			TrendAnalysisRecord `bson:",inline"`
			EvaluatedAt         time.Time `bson:"evaluated_at"`
		}
		if err := cursor.Decode(&stored); err != nil {
			return nil, classify(ctx, "decode trend analysis", err)
		}
		analysis := stored.TrendAnalysisRecord
		analysis.Status = normalizeTrendStatus(analysis.Status)
		analysis.EvaluatedAt = format(stored.EvaluatedAt)
		if analysis.KeyEvents == nil {
			analysis.KeyEvents = []string{}
		}
		analyses = append(analyses, analysis)
	}
	if err := cursor.Err(); err != nil {
		return nil, classify(ctx, "iterate trend analyses", err)
	}
	return analyses, nil
}

// TrendLabels returns every labelled trend of every namespace, oldest label first.
func (r *Repository) TrendLabels(ctx context.Context) ([]TrendLabelRow, error) {
	var rows []struct {
		ID        string       `bson:"_id"`
		TopicID   string       `bson:"topic_id"`
		Title     string       `bson:"title"`
		Status    string       `bson:"status"`
		Label     *storedLabel `bson:"label"`
		Namespace *string      `bson:"namespace"`
	}
	projection := bson.M{"topic_id": 1, "title": 1, "status": 1, "label": 1, "namespace": 1}
	if err := r.find(ctx, r.trends, bson.M{"label.value": bson.M{"$in": bson.A{string(TrendLabelConfirmed), string(TrendLabelFalseAlarm)}}},
		options.Find().SetProjection(projection).SetSort(bson.D{{Key: "label.at", Value: 1}, {Key: "_id", Value: 1}}), &rows, "labelled trends"); err != nil {
		return nil, err
	}
	result := make([]TrendLabelRow, 0, len(rows))
	for _, row := range rows {
		if row.Label == nil {
			continue
		}
		namespace := ""
		if row.Namespace != nil {
			namespace = *row.Namespace
		}
		result = append(result, TrendLabelRow{TrendID: row.ID, TopicID: row.TopicID, Title: row.Title, Status: row.Status,
			Label: TrendLabelValue(row.Label.Value), Note: row.Label.Note, LabelledAt: format(row.Label.At), Namespace: namespace})
	}
	return result, nil
}

// findTrend reads the fields manual trend actions need; ErrTrendNotFound when the trend is missing.
func (r *Repository) findTrend(ctx context.Context, trendID string) (storedTrend, error) {
	var trend storedTrend
	err := r.trends.FindOne(ctx, bson.M{"_id": trendID},
		options.FindOne().SetProjection(bson.M{"topic_id": 1, "status": 1, "dismissed_by": 1, "dismissal": 1})).Decode(&trend)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return trend, ErrTrendNotFound
	}
	if err != nil {
		return trend, classify(ctx, "find trend", err)
	}
	return trend, nil
}

// setTrendBlock sets (or removes with nil) a topic's trend_blocked_until and returns the previous value.
//
// A missing topic is not an error: the trend action already applied and there is nothing to block.
func (r *Repository) setTrendBlock(ctx context.Context, topicID string, until *time.Time) (*time.Time, error) {
	update := bson.M{"$unset": bson.M{"trend_blocked_until": ""}}
	if until != nil {
		update = bson.M{"$set": bson.M{"trend_blocked_until": *until}}
	}
	var previous struct {
		BlockedUntil *time.Time `bson:"trend_blocked_until"`
	}
	err := r.topics.FindOneAndUpdate(ctx, bson.M{"_id": topicID}, update,
		options.FindOneAndUpdate().SetProjection(bson.M{"trend_blocked_until": 1}).SetReturnDocument(options.Before)).Decode(&previous)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return nil, nil
	}
	if err != nil {
		return nil, classify(ctx, "set topic trend block", err)
	}
	return previous.BlockedUntil, nil
}

// exists reports whether a document with the ID exists.
func (r *Repository) exists(ctx context.Context, collection *mongo.Collection, id string) (bool, error) {
	count, err := collection.CountDocuments(ctx, bson.M{"_id": id}, options.Count().SetLimit(1))
	if err != nil {
		return false, classify(ctx, "count "+collection.Name(), err)
	}
	return count > 0, nil
}

// optional turns a typed nil pointer into an untyped nil so it is stored as BSON null.
func optional[T any](value *T) any {
	if value == nil {
		return nil
	}
	return value
}

// actionFields converts a stored before/after document for JSON: dates become RFC 3339 strings and embedded
// documents become maps.
//
// @returns an empty map when stored is nil.
func actionFields(stored bson.M) map[string]any {
	fields := make(map[string]any, len(stored))
	for key, value := range stored {
		fields[key] = jsonValue(value)
	}
	return fields
}

// jsonValue converts one decoded BSON value to a JSON-friendly value.
func jsonValue(value any) any {
	switch v := value.(type) {
	case bson.DateTime:
		return format(v.Time())
	case bson.M:
		return actionFields(v)
	case bson.D:
		fields := make(map[string]any, len(v))
		for _, element := range v {
			fields[element.Key] = jsonValue(element.Value)
		}
		return fields
	case bson.A:
		values := make([]any, 0, len(v))
		for _, element := range v {
			values = append(values, jsonValue(element))
		}
		return values
	default:
		return v
	}
}

// topicHidden converts a stored hide state for the API; nil stays nil.
func topicHidden(stored *storedHidden) *TopicHidden {
	if stored == nil {
		return nil
	}
	return &TopicHidden{Reason: HideReason(stored.Reason), Note: stored.Note, At: format(stored.At)}
}

// trendDismissal converts a stored dismissal for the API; nil stays nil.
func trendDismissal(stored *storedDismissal) *TrendDismissal {
	if stored == nil {
		return nil
	}
	return &TrendDismissal{Reason: DismissReason(stored.Reason), Note: stored.Note, At: format(stored.At), StatusBefore: stored.StatusBefore}
}

// trendLabel converts a stored label for the API; nil and unknown values become nil.
func trendLabel(stored *storedLabel) *TrendLabel {
	if stored == nil || !TrendLabelValue(stored.Value).IsValid() {
		return nil
	}
	return &TrendLabel{Value: TrendLabelValue(stored.Value), Note: stored.Note, At: format(stored.At)}
}

// trendDynamics converts stored dynamics to JSON-friendly values: BSON datetimes become RFC 3339 strings.
func trendDynamics(stored map[string]any) map[string]any {
	if stored == nil {
		return nil
	}
	converted := make(map[string]any, len(stored))
	for key, value := range stored {
		converted[key] = jsonValue(value)
	}
	return converted
}

// observationScore groups the inline score fields of a trend observation; nil when none was written.
func observationScore(o storedTrendObservation) *TrendScore {
	if o.Score == nil && o.Burst == nil && o.Velocity == nil && o.Spread == nil && o.Coverage == nil && o.Engagement == nil {
		return nil
	}
	return &TrendScore{Score: o.Score, Burst: o.Burst, Velocity: o.Velocity, Spread: o.Spread, Coverage: o.Coverage, Engagement: o.Engagement, Weights: o.Weights}
}

// storedItemComments is one document of the `item_comments` collection written by STORE_OBSERVATIONS.
type storedItemComments struct {
	ID     string `bson:"_id"`
	Source string `bson:"source"`
	Items  []struct {
		ExternalID  string  `bson:"external_id"`
		Text        string  `bson:"text"`
		Likes       *int64  `bson:"likes"`
		PublishedAt *string `bson:"published_at"`
	} `bson:"items"`
}

// itemComments loads stored comment samples for the given content item IDs (plan v0.9.8 3.9).
func (r *Repository) itemComments(ctx context.Context, itemIDs []string) (map[string]storedItemComments, error) {
	result := map[string]storedItemComments{}
	if len(itemIDs) == 0 || r.comments == nil {
		return result, nil
	}
	var rows []storedItemComments
	if err := r.find(ctx, r.comments, bson.M{"_id": bson.M{"$in": itemIDs}, "status": "SUCCESS"}, options.Find(), &rows, "item_comments"); err != nil {
		return nil, err
	}
	for _, row := range rows {
		result[row.ID] = row
	}
	return result, nil
}

// topTrendComments collects, deduplicates, and ranks top anonymized comments across a trend's evidence items.
//
// Parameters:
//   - itemIDs: Evidence and top-engagement item IDs belonging to the trend.
//   - byItem: Loaded `item_comments` documents keyed by content item ID.
//   - urlByItem: Canonical post URL per content item ID.
//   - limit: Maximum number of comments returned.
//
// Returns:
//   - Non-nil slice of up to `limit` TrendComment entries ordered by likes descending, then ID.
func topTrendComments(itemIDs []string, byItem map[string]storedItemComments, urlByItem map[string]string, limit int) []TrendComment {
	collected := make([]TrendComment, 0)
	seen := map[string]bool{}
	for _, itemID := range itemIDs {
		doc, ok := byItem[itemID]
		if !ok {
			continue
		}
		for _, entry := range doc.Items {
			if entry.Text == "" || seen[entry.ExternalID] {
				continue
			}
			seen[entry.ExternalID] = true
			collected = append(collected, TrendComment{
				ID:          entry.ExternalID,
				ItemID:      itemID,
				Source:      doc.Source,
				Text:        entry.Text,
				Likes:       entry.Likes,
				PublishedAt: entry.PublishedAt,
				URL:         urlByItem[itemID],
			})
		}
	}
	slices.SortFunc(collected, func(a, b TrendComment) int {
		la, lb := int64(-1), int64(-1)
		if a.Likes != nil {
			la = *a.Likes
		}
		if b.Likes != nil {
			lb = *b.Likes
		}
		if la != lb {
			if la > lb {
				return -1
			}
			return 1
		}
		if a.ID < b.ID {
			return -1
		}
		if a.ID > b.ID {
			return 1
		}
		return 0
	})
	if len(collected) > limit {
		collected = collected[:limit]
	}
	return collected
}
