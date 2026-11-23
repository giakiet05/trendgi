package analytics

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"time"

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
		observations: database.Collection("item_observations"),
	}, nil
}

type storedCategoryOverride struct {
	Value     string    `bson:"value"`
	UpdatedAt time.Time `bson:"updated_at"`
}

type storedTopic struct {
	ID                        string                  `bson:"_id"`
	Name                      string                  `bson:"name"`
	CreatedAt                 time.Time               `bson:"created_at"`
	Keywords                  []Keyword               `bson:"keywords"`
	Size                      int64                   `bson:"size"`
	Sources                   map[string]int64        `bson:"sources"`
	LastRunID                 string                  `bson:"last_run_id"`
	RepresentativeDocumentIDs []string                `bson:"representative_document_ids"`
	SampleDocumentIDs         []string                `bson:"sample_document_ids"`
	Analysis                  *storedAnalysis         `bson:"analysis"`
	CategoryOverride          *storedCategoryOverride `bson:"category_override"`
}

type storedAnalysis struct {
	Name                   *string            `bson:"name"`
	Summary                *string            `bson:"summary"`
	KeyPoints              []string           `bson:"key_points"`
	Coherence              *string            `bson:"coherence"`
	CoherenceProbabilities map[string]float64 `bson:"coherence_probabilities"`
	Scope                  *string            `bson:"scope"`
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
	Detection        *Detection `bson:"detection"`
}

type storedTrendAnalysis struct {
	Title             *string             `bson:"title"`
	Summary           *string             `bson:"summary"`
	KeyEvents         []string            `bson:"key_events"`
	Entities          []string            `bson:"entities"`
	Sentiment         *SentimentBreakdown `bson:"sentiment"`
	Risk              *string             `bson:"risk"`
	RiskProbabilities map[string]float64  `bson:"risk_probabilities"`
	Recommendations   []string            `bson:"recommendations"`
	Model             string              `bson:"model"`
	GeneratedAt       time.Time           `bson:"generated_at"`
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
}

// Snapshot reads the most recently seen topics with their observations, trends and evidence items.
//
// Parameters:
//   - namespace: "" for live data (topics and trends without a namespace), or a backtest series name.
func (r *Repository) Snapshot(ctx context.Context, namespace string) (Snapshot, error) {
	snapshot := Snapshot{Topics: []Topic{}, Trends: []Trend{}, Items: []Item{}}
	var scope any
	if namespace != "" {
		scope = namespace
	}
	var topics []storedTopic
	if err := r.find(ctx, r.topics, bson.M{"namespace": scope}, options.Find().SetSort(bson.D{{Key: "last_seen_at", Value: -1}, {Key: "_id", Value: 1}}).SetLimit(maxTopics), &topics, "topics"); err != nil {
		return snapshot, err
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
	if err := r.find(ctx, r.trends, bson.M{"topic_id": bson.M{"$in": topicIDs}, "namespace": scope}, options.Find().SetSort(bson.D{{Key: "updated_at", Value: -1}, {Key: "_id", Value: 1}}), &trends, "trends"); err != nil {
		return snapshot, err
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
	}
	for _, trend := range trends {
		documentIDs = append(documentIDs, trend.EvidenceDocumentIDs...)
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
			Analysis: topicAnalysis(topic.Analysis), CategoryOverride: topicCategoryOverride(topic.CategoryOverride)})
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
		byTrend[o.TrendID] = append(byTrend[o.TrendID], TrendObservation{At: format(o.ObservedAt), Status: o.Status,
			Detection: o.Detection, Items: o.Items, Sources: sources, Reasons: reasons, Wave: waveNumber(o.Wave), Share24h: o.Share24h})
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
		snapshot.Trends = append(snapshot.Trends, Trend{ID: trend.ID, TopicID: trend.TopicID, Title: trend.Title, Status: trend.Status,
			CreatedAt: format(trend.CreatedAt), UpdatedAt: format(trend.UpdatedAt), Observations: observations, EvidenceIDs: evidence,
			Analysis: trendAnalysis(trend.Analysis), Wave: waveNumber(trend.Wave), Waves: trendWaves(trend.Waves), Share24h: trend.Share24h})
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
		Detection: o.Detection}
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
		{{Key: "$match", Value: bson.M{field: bson.M{"$in": ids}}}},
		{{Key: "$sort", Value: bson.D{{Key: "observed_at", Value: -1}}}},
		{{Key: "$group", Value: bson.M{"_id": "$" + field, "rows": bson.M{"$push": "$$ROOT"}}}},
		{{Key: "$project", Value: bson.M{"rows": bson.M{"$reverseArray": bson.M{"$slice": bson.A{"$rows", maxObservationsPerTopic}}}}}},
		{{Key: "$unwind", Value: "$rows"}},
		{{Key: "$replaceRoot", Value: bson.M{"newRoot": "$rows"}}},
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
	if err := r.find(ctx, r.observations, bson.M{"content_item_id": bson.M{"$in": ids}},
		options.Find().SetProjection(projection).SetSort(bson.D{{Key: "content_item_id", Value: 1}, {Key: "collected_at", Value: 1}}), &observations, "observations"); err != nil {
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

// SetTopicCategory persists or clears a human review category override on one topic without modifying `analysis`.
func (r *Repository) SetTopicCategory(ctx context.Context, topicID string, category *TopicCategory) (*TopicCategoryOverride, error) {
	if topicID == "" {
		return nil, ErrTopicNotFound
	}
	if category != nil && !category.IsValid() {
		return nil, ErrInvalidTopicCategory
	}
	if category == nil {
		result, err := r.topics.UpdateOne(ctx, bson.M{"_id": topicID}, bson.M{"$unset": bson.M{"category_override": ""}})
		if err != nil {
			return nil, classify(ctx, "clear topic category override", err)
		}
		if result.MatchedCount == 0 {
			return nil, ErrTopicNotFound
		}
		return nil, nil
	}
	now := time.Now().UTC()
	stored := storedCategoryOverride{Value: string(*category), UpdatedAt: now}
	result, err := r.topics.UpdateOne(ctx, bson.M{"_id": topicID}, bson.M{"$set": bson.M{"category_override": stored}})
	if err != nil {
		return nil, classify(ctx, "set topic category override", err)
	}
	if result.MatchedCount == 0 {
		return nil, ErrTopicNotFound
	}
	return &TopicCategoryOverride{Value: *category, UpdatedAt: format(now)}, nil
}

// topicCategoryOverride converts a stored human category override for the API; nil stays nil.
func topicCategoryOverride(stored *storedCategoryOverride) *TopicCategoryOverride {
	if stored == nil {
		return nil
	}
	category := TopicCategory(stored.Value)
	if !category.IsValid() {
		return nil
	}
	return &TopicCategoryOverride{Value: category, UpdatedAt: format(stored.UpdatedAt)}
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
	return &TopicAnalysis{Name: stored.Name, Summary: stored.Summary, KeyPoints: keyPoints, Coherence: stored.Coherence,
		CoherenceProbabilities: probabilities, Scope: stored.Scope, Flagged: stored.Flagged, Model: stored.Model,
		AnalyzedAt: format(stored.AnalyzedAt)}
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
	return &TrendAnalysis{
		Title: stored.Title, Summary: stored.Summary, KeyEvents: keyEvents, Entities: entities,
		Sentiment: stored.Sentiment, Risk: stored.Risk, RiskProbabilities: riskProbs,
		Recommendations: recommendations, Model: stored.Model, GeneratedAt: format(stored.GeneratedAt),
	}
}
