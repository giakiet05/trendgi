package publication

import (
	"context"
	"errors"
	"fmt"
	"regexp"
	"slices"
	"strings"
	"time"

	"github.com/google/uuid"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Store is the storage the publication service needs; MongoStore is the production implementation.
type Store interface {
	// Rules returns the saved rules, or DefaultRules when none were saved.
	Rules(ctx context.Context) (Rules, error)
	// SaveRules replaces the saved rules.
	SaveRules(ctx context.Context, rules Rules) error
	// Topics returns live topics that are not archived plus every live topic that ever had a trend.
	Topics(ctx context.Context) ([]TopicRecord, error)
	// Trends returns the live trends of the given topics, newest first.
	Trends(ctx context.Context, topicIDs []string) ([]TrendRecord, error)
	// Evaluations returns item counts at the latest two evaluations of the given topics.
	Evaluations(ctx context.Context, topicIDs []string) (Evaluations, error)
	// Volume returns a topic's item counts per evaluation since `since`, oldest first.
	Volume(ctx context.Context, topicID string, since time.Time) ([]VolumePoint, error)
	// Evidence returns up to `limit` items behind the given documents, in document order.
	Evidence(ctx context.Context, documentIDs []string, limit int) ([]EvidenceRecord, error)
	// SourceCountsBetween counts documents collected in [from, to) per source.
	SourceCountsBetween(ctx context.Context, from, to time.Time) (map[string]int64, error)
	// SetPublication stores a topic's decision and records it in `manual_actions`.
	SetPublication(ctx context.Context, topicID string, next Publication, action string, reason *string) error
}

// Collection names read or written by MongoStore.
const (
	topicsCollection            = "topics"
	topicObservationsCollection = "topic_observations"
	trendsCollection            = "trends"
	trendObservationsCollection = "trend_observations"
	assignmentsCollection       = "topic_assignments"
	documentsCollection         = "item_documents"
	observationsCollection      = "item_observations"
	commentsCollection          = "item_comments"
	contentItemsCollection      = "content_items"
	manualActionsCollection     = "manual_actions"
	rulesCollection             = "public_site_config"
	rulesDocumentID             = "rules"
)

// MongoStore reads live analytics data and writes publication decisions.
type MongoStore struct {
	database *mongo.Database
	now      func() time.Time
}

// NewMongoStore builds a store over the application database.
//
// @returns an error when database is nil.
func NewMongoStore(database *mongo.Database) (*MongoStore, error) {
	if database == nil {
		return nil, errors.New("publication store needs a database")
	}
	return &MongoStore{database: database, now: time.Now}, nil
}

// EnsureIndexes creates the index the ranking reads use.
//
// @returns a wrapped ErrDatabaseUnavailable when the index could not be created.
func EnsureIndexes(ctx context.Context, database *mongo.Database) error {
	_, err := database.Collection(topicObservationsCollection).Indexes().CreateOne(ctx, mongo.IndexModel{
		Keys:    bson.D{{Key: "topic_id", Value: 1}, {Key: "observed_at", Value: -1}},
		Options: options.Index().SetName("publication_topic_observed_at"),
	})
	if err != nil {
		return fmt.Errorf("create publication indexes: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	return nil
}

// unavailable wraps a storage error so handlers answer 503.
func unavailable(operation string, err error) error {
	return fmt.Errorf("%s: %w", operation, errors.Join(ErrDatabaseUnavailable, err))
}

// Rules reads the saved rules document.
func (s *MongoStore) Rules(ctx context.Context) (Rules, error) {
	var rules Rules
	err := s.database.Collection(rulesCollection).FindOne(ctx, bson.M{"_id": rulesDocumentID}).Decode(&rules)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return DefaultRules(), nil
	}
	if err != nil {
		return Rules{}, unavailable("read public site rules", err)
	}
	return rules, nil
}

// SaveRules upserts the rules document.
func (s *MongoStore) SaveRules(ctx context.Context, rules Rules) error {
	_, err := s.database.Collection(rulesCollection).ReplaceOne(ctx, bson.M{"_id": rulesDocumentID}, rules, options.Replace().SetUpsert(true))
	if err != nil {
		return unavailable("save public site rules", err)
	}
	return nil
}

// storedTopic is the projection of a `topics` document read by this package.
type storedTopic struct {
	ID           string           `bson:"_id"`
	Name         string           `bson:"name"`
	NameOverride *string          `bson:"name_override"`
	CreatedAt    time.Time        `bson:"created_at"`
	LastSeenAt   time.Time        `bson:"last_seen_at"`
	Sources      map[string]int64 `bson:"sources"`
	Lifecycle    *string          `bson:"lifecycle_status"`
	LastRunID    string           `bson:"last_run_id"`
	Keywords     []struct {
		Term string `bson:"term"`
	} `bson:"keywords"`
	RepresentativeIDs []string `bson:"representative_document_ids"`
	Analysis          *struct {
		Name      *string  `bson:"name"`
		Summary   *string  `bson:"summary"`
		KeyPoints []string `bson:"key_points"`
		Scope     *string  `bson:"scope"`
		Flagged   *bool    `bson:"flagged"`
		// Domain is the LLM subject area of plan v0.9.1 section 3.13 (ADR-0047); absent before topic-analysis-v9.
		Domain *string `bson:"domain"`
	} `bson:"analysis"`
	CategoryOverride *struct {
		Value string `bson:"value"`
	} `bson:"category_override"`
	Hidden       bson.Raw `bson:"hidden"`
	AbsorbedInto *struct {
		TopicID string `bson:"topic_id"`
	} `bson:"absorbed_into"`
	// DomainOverride is the admin's domain choice (ADR-0047); it wins over `analysis.domain`.
	DomainOverride *struct {
		Value string `bson:"value"`
	} `bson:"domain_override"`
	Publication *Publication      `bson:"publication"`
	Engagement  *PublicEngagement `bson:"engagement"`
}

// record converts the stored projection.
func (t storedTopic) record() TopicRecord {
	var engagement *PublicEngagement
	if t.Engagement != nil {
		copied := *t.Engagement
		if copied.BySource == nil {
			copied.BySource = map[string]PublicSourceEngagement{}
		}
		engagement = &copied
	}
	record := TopicRecord{ID: t.ID, Name: t.Name, NameOverride: t.NameOverride, Sources: t.Sources, CreatedAt: t.CreatedAt,
		LastSeenAt: t.LastSeenAt, Lifecycle: t.Lifecycle, LastRunID: t.LastRunID, DocumentIDs: t.RepresentativeIDs, Publication: t.Publication,
		Engagement: engagement, Hidden: len(t.Hidden) > 0}
	if t.Sources == nil {
		record.Sources = map[string]int64{}
	}
	for _, keyword := range t.Keywords {
		record.Keywords = append(record.Keywords, keyword.Term)
	}
	if t.Analysis != nil {
		record.AnalysisName, record.Summary, record.KeyPoints, record.Scope = t.Analysis.Name, t.Analysis.Summary, t.Analysis.KeyPoints, t.Analysis.Scope
		record.Flagged = t.Analysis.Flagged != nil && *t.Analysis.Flagged
		record.Domain = t.Analysis.Domain
	}
	if t.CategoryOverride != nil {
		value := t.CategoryOverride.Value
		record.CategoryOverride = &value
	}
	if t.AbsorbedInto != nil {
		target := t.AbsorbedInto.TopicID
		record.AbsorbedInto = &target
	}
	if t.DomainOverride != nil && t.DomainOverride.Value != "" {
		value := t.DomainOverride.Value
		record.Domain = &value
	}
	// NOISE topics carry no domain (plan v0.9.1 3.13); the stored answer reappears if a human recategorizes the topic.
	if record.Category() == "NOISE" {
		record.Domain = nil
	}
	return record
}

// topicProjection limits topic reads to the fields storedTopic decodes.
var topicProjection = bson.M{"name": 1, "name_override": 1, "created_at": 1, "last_seen_at": 1, "sources": 1, "lifecycle_status": 1, "last_run_id": 1,
	"keywords.term": 1, "representative_document_ids": 1, "analysis.name": 1, "analysis.summary": 1, "analysis.key_points": 1,
	"analysis.scope": 1, "analysis.flagged": 1, "category_override.value": 1, "hidden": 1, "absorbed_into.topic_id": 1,
	"analysis.domain": 1, "domain_override.value": 1, "publication": 1, "engagement": 1}

// namespaceKey carries an optional dev-mode backtest namespace through request contexts.
type namespaceKey struct{}

// WithNamespace attaches a non-empty backtest namespace to ctx (dev mode only).
func WithNamespace(ctx context.Context, namespace string) context.Context {
	if namespace == "" {
		return ctx
	}
	return context.WithValue(ctx, namespaceKey{}, namespace)
}

// namespaceScope returns the MongoDB filter value for `namespace`: nil for live data, or the string name in dev mode.
func namespaceScope(ctx context.Context) any {
	if value, ok := ctx.Value(namespaceKey{}).(string); ok && value != "" {
		return value
	}
	return nil
}

// Topics reads live topics not yet archived, plus archived topics that once had a trend (for the archive).
func (s *MongoStore) Topics(ctx context.Context) ([]TopicRecord, error) {
	scope := namespaceScope(ctx)
	var withTrends []string
	if err := s.database.Collection(trendsCollection).Distinct(ctx, "topic_id", bson.M{"namespace": scope}).Decode(&withTrends); err != nil {
		return nil, unavailable("list trend topics", err)
	}
	filter := bson.M{"namespace": scope, "$or": bson.A{
		bson.M{"lifecycle_status": bson.M{"$ne": "ARCHIVED"}},
		bson.M{"_id": bson.M{"$in": withTrends}},
	}}
	cursor, err := s.database.Collection(topicsCollection).Find(ctx, filter, options.Find().SetProjection(topicProjection))
	if err != nil {
		return nil, unavailable("find topics", err)
	}
	var stored []storedTopic
	if err := cursor.All(ctx, &stored); err != nil {
		return nil, unavailable("decode topics", err)
	}
	records := make([]TopicRecord, 0, len(stored))
	for _, topic := range stored {
		records = append(records, topic.record())
	}
	return records, nil
}

// storedTrend is the projection of a `trends` document read by this package.
type storedTrend struct {
	ID        string    `bson:"_id"`
	TopicID   string    `bson:"topic_id"`
	Title     string    `bson:"title"`
	Status    string    `bson:"status"`
	CreatedAt time.Time `bson:"created_at"`
	UpdatedAt time.Time `bson:"updated_at"`
	Waves     []struct {
		Wave      int64      `bson:"wave"`
		StartedAt time.Time  `bson:"started_at"`
		PeakAt    *time.Time `bson:"peak_at"`
	} `bson:"waves"`
	EvidenceIDs []string `bson:"evidence_document_ids"`
	DismissedBy *string  `bson:"dismissed_by"`
	Label       *struct {
		Value string `bson:"value"`
	} `bson:"label"`
	Analysis *struct {
		Summary         *string          `bson:"summary"`
		Development     *string          `bson:"development"`
		KeyEvents       []string         `bson:"key_events"`
		Entities        []string         `bson:"entities"`
		SentimentChoice *string          `bson:"sentiment_choice"`
		Sentiment       *PublicSentiment `bson:"sentiment"`
		Risk             *string         `bson:"risk"`
		Guidance         *PublicGuidance `bson:"guidance"`
		Recommendations  []string        `bson:"recommendations"`
		SelectedEvidence []struct {
			DocumentID   string `bson:"document_id"`
			Source       string `bson:"source"`
			DisplayTitle string `bson:"display_title"`
		} `bson:"selected_evidence"`
	} `bson:"analysis"`
	LatestScore   *PublicTrendScore `bson:"latest_score"`
	PreTrendShare *float64          `bson:"pre_trend_share"`
	EndLevel      *float64          `bson:"end_level"`
	StoryEvents   []struct {
		Date        *string   `bson:"date"`
		Text        string    `bson:"text"`
		Major       bool      `bson:"major"`
		FirstSeenAt time.Time `bson:"first_seen_at"`
	} `bson:"story_events"`
	Dynamics    *struct {
		EvaluatedAt      time.Time          `bson:"evaluated_at"`
		WindowHours      int64              `bson:"window_hours"`
		FirstPostAt      time.Time          `bson:"first_post_at"`
		FirstSource      string             `bson:"first_source"`
		Posts            int64              `bson:"posts"`
		Channels         int64              `bson:"channels"`
		OutsideSeedShare *float64           `bson:"outside_seed_share"`
		TopChannelsShare *float64           `bson:"top_channels_share"`
		SourceShares     map[string]float64 `bson:"source_shares"`
		Windows          []struct {
			Start       time.Time `bson:"start"`
			Posts       int64     `bson:"posts"`
			Channels    int64     `bson:"channels"`
			NewChannels int64     `bson:"new_channels"`
		} `bson:"windows"`
	} `bson:"dynamics"`
}

// Trends reads live trends of the given topics, newest update first.
func (s *MongoStore) Trends(ctx context.Context, topicIDs []string) ([]TrendRecord, error) {
	if len(topicIDs) == 0 {
		return []TrendRecord{}, nil
	}
	cursor, err := s.database.Collection(trendsCollection).Find(ctx, bson.M{"namespace": namespaceScope(ctx), "topic_id": bson.M{"$in": topicIDs}},
		options.Find().SetSort(bson.D{{Key: "updated_at", Value: -1}, {Key: "_id", Value: 1}}).SetProjection(bson.M{
			"topic_id": 1, "title": 1, "status": 1, "created_at": 1, "updated_at": 1, "waves": 1, "evidence_document_ids": 1, "dismissed_by": 1,
			"label.value": 1, "latest_score": 1, "dynamics": 1, "story_events": 1, "pre_trend_share": 1, "end_level": 1,
			"analysis.summary": 1, "analysis.development": 1, "analysis.key_events": 1, "analysis.entities": 1,
			"analysis.sentiment_choice": 1, "analysis.sentiment": 1, "analysis.risk": 1,
			"analysis.guidance": 1, "analysis.recommendations": 1, "analysis.selected_evidence": 1}))
	if err != nil {
		return nil, unavailable("find trends", err)
	}
	var stored []storedTrend
	if err := cursor.All(ctx, &stored); err != nil {
		return nil, unavailable("decode trends", err)
	}
	records := make([]TrendRecord, 0, len(stored))
	for _, trend := range stored {
		record := TrendRecord{ID: trend.ID, TopicID: trend.TopicID, Title: trend.Title, Status: normalizeTrendStatus(trend.Status), CreatedAt: trend.CreatedAt, UpdatedAt: trend.UpdatedAt,
			EvidenceIDs: trend.EvidenceIDs, LatestScore: trend.LatestScore, PreTrendShare: trend.PreTrendShare, EndLevel: trend.EndLevel,
			Dismissed: trend.DismissedBy != nil, FalseAlarm: trend.Label != nil && trend.Label.Value == "FALSE_ALARM"}
		for _, wave := range trend.Waves {
			record.Waves = append(record.Waves, WaveRecord{Wave: wave.Wave, StartedAt: wave.StartedAt, PeakAt: wave.PeakAt})
		}
		for _, ev := range trend.StoryEvents {
			if text := strings.TrimSpace(ev.Text); text != "" {
				record.StoryEvents = append(record.StoryEvents, StoryEventRecord{Date: ev.Date, Text: text, Major: ev.Major, FirstSeenAt: ev.FirstSeenAt})
			}
		}
		if trend.Analysis != nil {
			a := trend.Analysis
			record.Summary, record.Development, record.KeyEvents, record.Entities = a.Summary, a.Development, a.KeyEvents, a.Entities
			for _, sel := range a.SelectedEvidence {
				if docID := strings.TrimSpace(sel.DocumentID); docID != "" {
					record.SelectedEvidence = append(record.SelectedEvidence, CuratedEvidenceRecord{
						DocumentID:   docID,
						Source:       strings.TrimSpace(sel.Source),
						DisplayTitle: strings.TrimSpace(sel.DisplayTitle),
					})
				}
			}
			record.SentimentChoice, record.Sentiment, record.Risk = a.SentimentChoice, a.Sentiment, a.Risk
			record.Guidance, record.Recommendations = a.Guidance, a.Recommendations
		}
		if trend.Dynamics != nil {
			d := trend.Dynamics
			windows := make([]PublicDynamicsWindow, 0, len(d.Windows))
			for _, w := range d.Windows {
				windows = append(windows, PublicDynamicsWindow{Start: timeText(w.Start), Posts: w.Posts, Channels: w.Channels, NewChannels: w.NewChannels})
			}
			shares := d.SourceShares
			if shares == nil {
				shares = map[string]float64{}
			}
			record.Dynamics = &PublicDynamics{
				EvaluatedAt: timeText(d.EvaluatedAt), WindowHours: d.WindowHours,
				FirstPostAt: timeText(d.FirstPostAt), FirstSource: d.FirstSource,
				Posts: d.Posts, Channels: d.Channels,
				OutsideSeedShare: d.OutsideSeedShare, TopChannelsShare: d.TopChannelsShare,
				SourceShares: shares, Windows: windows,
			}
		}
		records = append(records, record)
	}
	return records, nil
}

// Evaluations finds the two most recent evaluation times among the topics and their item counts.
func (s *MongoStore) Evaluations(ctx context.Context, topicIDs []string) (Evaluations, error) {
	result := Evaluations{Current: map[string]int64{}, Previous: map[string]int64{}}
	if len(topicIDs) == 0 {
		return result, nil
	}
	collection := s.database.Collection(topicObservationsCollection)
	cursor, err := collection.Aggregate(ctx, mongo.Pipeline{
		{{Key: "$match", Value: bson.M{"topic_id": bson.M{"$in": topicIDs}}}},
		{{Key: "$group", Value: bson.M{"_id": "$observed_at"}}},
		{{Key: "$sort", Value: bson.D{{Key: "_id", Value: -1}}}},
		{{Key: "$limit", Value: 2}},
	})
	if err != nil {
		return result, unavailable("aggregate evaluation times", err)
	}
	var times []struct {
		At time.Time `bson:"_id"`
	}
	if err := cursor.All(ctx, &times); err != nil {
		return result, unavailable("decode evaluation times", err)
	}
	if len(times) == 0 {
		return result, nil
	}
	result.At, result.HasEvaluated = times[0].At, true
	at := bson.A{times[0].At}
	if len(times) > 1 {
		previous := times[1].At
		result.PreviousAt = &previous
		at = append(at, previous)
	}
	cursor, err = collection.Find(ctx, bson.M{"topic_id": bson.M{"$in": topicIDs}, "observed_at": bson.M{"$in": at}},
		options.Find().SetProjection(bson.M{"topic_id": 1, "observed_at": 1, "items": 1}))
	if err != nil {
		return result, unavailable("find evaluations", err)
	}
	var rows []struct {
		TopicID    string    `bson:"topic_id"`
		ObservedAt time.Time `bson:"observed_at"`
		Items      int64     `bson:"items"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return result, unavailable("decode evaluations", err)
	}
	for _, row := range rows {
		if row.ObservedAt.Equal(result.At) {
			result.Current[row.TopicID] = row.Items
		} else {
			result.Previous[row.TopicID] = row.Items
		}
	}
	return result, nil
}

// Volume reads a topic's item counts per evaluation since `since`.
func (s *MongoStore) Volume(ctx context.Context, topicID string, since time.Time) ([]VolumePoint, error) {
	cursor, err := s.database.Collection(topicObservationsCollection).Find(ctx,
		bson.M{"topic_id": topicID, "observed_at": bson.M{"$gte": since}},
		options.Find().SetSort(bson.D{{Key: "observed_at", Value: 1}}).SetProjection(bson.M{"observed_at": 1, "items": 1}))
	if err != nil {
		return nil, unavailable("find topic volume", err)
	}
	var rows []struct {
		At    time.Time `bson:"observed_at"`
		Items int64     `bson:"items"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, unavailable("decode topic volume", err)
	}
	points := make([]VolumePoint, 0, len(rows))
	for _, row := range rows {
		points = append(points, VolumePoint{At: row.At, Items: row.Items})
	}
	return points, nil
}

// Evidence reads the latest observation of the items behind the given documents.
func (s *MongoStore) Evidence(ctx context.Context, documentIDs []string, limit int) ([]EvidenceRecord, error) {
	if len(documentIDs) == 0 || limit <= 0 {
		return []EvidenceRecord{}, nil
	}
	cursor, err := s.database.Collection(documentsCollection).Find(ctx, bson.M{"_id": bson.M{"$in": documentIDs}},
		options.Find().SetProjection(bson.M{"content_item_id": 1, "analysis_text": 1}))
	if err != nil {
		return nil, unavailable("find evidence documents", err)
	}
	var documents []struct {
		ID           string `bson:"_id"`
		ItemID       string `bson:"content_item_id"`
		AnalysisText string `bson:"analysis_text"`
	}
	if err := cursor.All(ctx, &documents); err != nil {
		return nil, unavailable("decode evidence documents", err)
	}
	type docMeta struct {
		documentID   string
		itemID       string
		analysisText string
	}
	metaOf := map[string]docMeta{}
	for _, document := range documents {
		metaOf[document.ID] = docMeta{documentID: document.ID, itemID: document.ItemID, analysisText: document.AnalysisText}
	}
	itemIDs := []string{}
	itemMeta := map[string]docMeta{}
	seen := map[string]bool{}
	for _, documentID := range documentIDs {
		if meta, ok := metaOf[documentID]; ok && !seen[meta.itemID] {
			seen[meta.itemID] = true
			itemIDs = append(itemIDs, meta.itemID)
			itemMeta[meta.itemID] = meta
		}
	}
	cursor, err = s.database.Collection(observationsCollection).Find(ctx, bson.M{"content_item_id": bson.M{"$in": itemIDs}},
		options.Find().SetSort(bson.D{{Key: "collected_at", Value: 1}}).SetProjection(bson.M{
			"content_item_id": 1, "source": 1, "url": 1, "published_at": 1, "content.title": 1,
			"author.display_name": 1, "author.followers": 1, "metrics": 1}))
	if err != nil {
		return nil, unavailable("find evidence observations", err)
	}
	var observations []struct {
		ItemID      string  `bson:"content_item_id"`
		Source      string  `bson:"source"`
		URL         string  `bson:"url"`
		PublishedAt *string `bson:"published_at"`
		Content     struct {
			Title *string `bson:"title"`
		} `bson:"content"`
		Author struct {
			DisplayName *string `bson:"display_name"`
			Followers   *int64  `bson:"followers"`
		} `bson:"author"`
		Metrics *struct {
			Likes    *int64 `bson:"likes"`
			Comments *int64 `bson:"comments"`
			Shares   *int64 `bson:"shares"`
			Reposts  *int64 `bson:"reposts"`
		} `bson:"metrics"`
	}
	if err := cursor.All(ctx, &observations); err != nil {
		return nil, unavailable("decode evidence observations", err)
	}
	latest := map[string]EvidenceRecord{}
	for _, o := range observations {
		record := EvidenceRecord{ItemID: o.ItemID, Source: o.Source, URL: o.URL, Title: o.Content.Title, PublishedAt: o.PublishedAt,
			DisplayName: o.Author.DisplayName, Followers: o.Author.Followers}
		if o.Metrics != nil {
			record.Likes, record.Comments, record.Shares, record.Reposts = o.Metrics.Likes, o.Metrics.Comments, o.Metrics.Shares, o.Metrics.Reposts
		}
		latest[o.ItemID] = record
	}
	records := []EvidenceRecord{}
	for _, itemID := range itemIDs {
		if record, ok := latest[itemID]; ok && record.URL != "" {
			if meta, hasMeta := itemMeta[itemID]; hasMeta {
				record.DocumentID = meta.documentID
				record.AnalysisText = meta.analysisText
			}
			records = append(records, record)
			if len(records) == limit {
				break
			}
		}
	}
	return records, nil
}

// SourceCountsBetween counts item documents collected in [from, to) per source.
func (s *MongoStore) SourceCountsBetween(ctx context.Context, from, to time.Time) (map[string]int64, error) {
	// collected_at is stored as an ISO-8601 string; convert it so offsets and fractions compare correctly.
	collected := bson.M{"$convert": bson.M{"input": "$collected_at", "to": "date", "onError": nil, "onNull": nil}}
	cursor, err := s.database.Collection(documentsCollection).Aggregate(ctx, mongo.Pipeline{
		// The date-prefix bound (one day of slack for offsets) lets the `collected_desc` index skip old documents.
		{{Key: "$match", Value: bson.M{"collected_at": bson.M{"$gte": from.UTC().AddDate(0, 0, -1).Format(time.DateOnly)}}}},
		{{Key: "$match", Value: bson.M{"$expr": bson.M{"$and": bson.A{
			bson.M{"$gte": bson.A{collected, from.UTC()}}, bson.M{"$lt": bson.A{collected, to.UTC()}},
		}}}}},
		{{Key: "$group", Value: bson.M{"_id": "$source", "count": bson.M{"$sum": 1}}}},
	})
	if err != nil {
		return nil, unavailable("aggregate source counts", err)
	}
	var rows []struct {
		Source string `bson:"_id"`
		Count  int64  `bson:"count"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, unavailable("decode source counts", err)
	}
	counts := map[string]int64{}
	for _, row := range rows {
		counts[row.Source] = row.Count
	}
	return counts, nil
}

// SetPublication writes the decision with $set (never replacing the topic) and records a manual action.
//
// Without a replica set there is no transaction: the decision is written first, and a failed history insert
// is reported to the caller, matching the analytics package.
func (s *MongoStore) SetPublication(ctx context.Context, topicID string, next Publication, action string, reason *string) error {
	var previous struct {
		Publication *Publication `bson:"publication"`
	}
	err := s.database.Collection(topicsCollection).FindOneAndUpdate(ctx, bson.M{"_id": topicID, "namespace": namespaceScope(ctx)},
		bson.M{"$set": bson.M{"publication": next}},
		options.FindOneAndUpdate().SetProjection(bson.M{"publication": 1}).SetReturnDocument(options.Before)).Decode(&previous)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return ErrTopicNotFound
	}
	if err != nil {
		return unavailable("update topic publication", err)
	}
	id, err := uuid.NewV7()
	if err != nil {
		return fmt.Errorf("generate manual action id: %w", err)
	}
	note := ""
	_, err = s.database.Collection(manualActionsCollection).InsertOne(ctx, bson.M{
		"_id": id.String(), "subject": "topic", "subject_id": topicID, "action": action, "reason": reason, "note": note,
		"before": bson.M{"publication": previous.Publication}, "after": bson.M{"publication": next}, "at": next.At,
	})
	if err != nil {
		return unavailable("insert publication action", err)
	}
	return nil
}

// shortIDPattern accepts only the hex characters ShortID produces.
var shortIDPattern = regexp.MustCompile(`^[0-9a-f]{1,32}$`)

// ValidShortID reports whether a URL id can be a ShortID.
func ValidShortID(value string) bool {
	return len(value) == ShortIDLength && shortIDPattern.MatchString(value)
}

// TopComments loads up to `limit` anonymized top comments for the posts referenced by `documentIDs`
// (plan v0.9.8 3.9, Decision #4). Author identities are never returned.
func (s *MongoStore) TopComments(ctx context.Context, documentIDs []string, limit int) ([]PublicComment, error) {
	result := []PublicComment{}
	if len(documentIDs) == 0 || limit <= 0 {
		return result, nil
	}
	docCursor, err := s.database.Collection(documentsCollection).Find(
		ctx,
		bson.M{"_id": bson.M{"$in": documentIDs}},
		options.Find().SetProjection(bson.M{"content_item_id": 1}),
	)
	if err != nil {
		return nil, unavailable("read comment documents", err)
	}
	var docs []struct {
		ItemID string `bson:"content_item_id"`
	}
	if err := docCursor.All(ctx, &docs); err != nil {
		return nil, unavailable("decode comment documents", err)
	}
	itemIDs := make([]string, 0, len(docs))
	seenItem := map[string]bool{}
	for _, d := range docs {
		if d.ItemID != "" && !seenItem[d.ItemID] {
			seenItem[d.ItemID] = true
			itemIDs = append(itemIDs, d.ItemID)
		}
	}
	if len(itemIDs) == 0 {
		return result, nil
	}
	itemCursor, err := s.database.Collection(contentItemsCollection).Find(
		ctx,
		bson.M{"_id": bson.M{"$in": itemIDs}},
		options.Find().SetProjection(bson.M{"canonical_url": 1}),
	)
	if err != nil {
		return nil, unavailable("read comment item urls", err)
	}
	var itemRows []struct {
		ID  string `bson:"_id"`
		URL string `bson:"canonical_url"`
	}
	if err := itemCursor.All(ctx, &itemRows); err != nil {
		return nil, unavailable("decode comment item urls", err)
	}
	urlByItem := make(map[string]string, len(itemRows))
	for _, row := range itemRows {
		urlByItem[row.ID] = row.URL
	}
	commentCursor, err := s.database.Collection(commentsCollection).Find(
		ctx,
		bson.M{"_id": bson.M{"$in": itemIDs}, "status": "SUCCESS"},
	)
	if err != nil {
		return nil, unavailable("read item comments", err)
	}
	var rows []struct {
		ID     string `bson:"_id"`
		Source string `bson:"source"`
		Items  []struct {
			ExternalID  string  `bson:"external_id"`
			Text        string  `bson:"text"`
			Likes       *int64  `bson:"likes"`
			PublishedAt *string `bson:"published_at"`
		} `bson:"items"`
	}
	if err := commentCursor.All(ctx, &rows); err != nil {
		return nil, unavailable("decode item comments", err)
	}
	seenID := map[string]bool{}
	type rankedComment struct {
		id      string
		comment PublicComment
	}
	ranked := make([]rankedComment, 0)
	for _, row := range rows {
		for _, entry := range row.Items {
			if entry.Text == "" || seenID[entry.ExternalID] {
				continue
			}
			seenID[entry.ExternalID] = true
			ranked = append(ranked, rankedComment{
				id: entry.ExternalID,
				comment: PublicComment{
					Text:        entry.Text,
					Source:      row.Source,
					Likes:       entry.Likes,
					PublishedAt: entry.PublishedAt,
					URL:         urlByItem[row.ID],
				},
			})
		}
	}
	for i := 0; i < len(ranked); i++ {
		for j := i + 1; j < len(ranked); j++ {
			li, lj := int64(-1), int64(-1)
			if ranked[i].comment.Likes != nil {
				li = *ranked[i].comment.Likes
			}
			if ranked[j].comment.Likes != nil {
				lj = *ranked[j].comment.Likes
			}
			if lj > li || (lj == li && ranked[j].id < ranked[i].id) {
				ranked[i], ranked[j] = ranked[j], ranked[i]
			}
		}
	}
	for i := 0; i < len(ranked) && i < limit; i++ {
		result = append(result, ranked[i].comment)
	}
	return result, nil
}

// Namespaces returns sorted distinct non-null backtest namespaces present in `topics` (dev mode only).
func (s *MongoStore) Namespaces(ctx context.Context) ([]string, error) {
	var raw []string
	if err := s.database.Collection(topicsCollection).Distinct(ctx, "namespace", bson.M{"namespace": bson.M{"$type": "string", "$ne": ""}}).Decode(&raw); err != nil {
		return nil, unavailable("list topic namespaces", err)
	}
	if raw == nil {
		return []string{}, nil
	}
	slices.Sort(raw)
	return raw, nil
}

// DailyCounts aggregates a topic's member posts per local calendar day (Asia/Ho_Chi_Minh) and source.
func (s *MongoStore) DailyCounts(ctx context.Context, topicID, runID string) ([]PublicDailyCount, error) {
	result := []PublicDailyCount{}
	if topicID == "" || runID == "" {
		return result, nil
	}
	cursor, err := s.database.Collection(assignmentsCollection).Aggregate(ctx, mongo.Pipeline{
		{{Key: "$match", Value: bson.M{"topic_id": topicID, "run_id": runID, "published_at": bson.M{"$type": "date"}}}},
		{{Key: "$group", Value: bson.M{
			"_id": bson.M{
				"date":   bson.M{"$dateToString": bson.M{"format": "%Y-%m-%d", "date": "$published_at", "timezone": "Asia/Ho_Chi_Minh"}},
				"source": "$source",
			},
			"count": bson.M{"$sum": 1},
		}}},
		{{Key: "$sort", Value: bson.D{{Key: "_id.date", Value: 1}, {Key: "_id.source", Value: 1}}}},
	})
	if err != nil {
		return nil, unavailable("aggregate daily counts", err)
	}
	var rows []struct {
		ID struct {
			Date   string `bson:"date"`
			Source string `bson:"source"`
		} `bson:"_id"`
		Count int64 `bson:"count"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, unavailable("decode daily counts", err)
	}
	byDate := map[string]map[string]int64{}
	order := []string{}
	for _, row := range rows {
		if _, ok := byDate[row.ID.Date]; !ok {
			byDate[row.ID.Date] = map[string]int64{}
			order = append(order, row.ID.Date)
		}
		byDate[row.ID.Date][row.ID.Source] = row.Count
	}
	for _, date := range order {
		result = append(result, PublicDailyCount{Date: date, Counts: byDate[date]})
	}
	return result, nil
}

// ZSeries returns the chronological Poisson z-score and lifecycle status history of a trend.
func (s *MongoStore) ZSeries(ctx context.Context, trendID string) ([]PublicZPoint, error) {
	result := []PublicZPoint{}
	if trendID == "" {
		return result, nil
	}
	cursor, err := s.database.Collection(trendObservationsCollection).Find(
		ctx,
		bson.M{"trend_id": trendID},
		options.Find().SetSort(bson.D{{Key: "observed_at", Value: 1}}).SetLimit(48).SetProjection(bson.M{
			"observed_at": 1, "status": 1, "detection.z": 1,
		}),
	)
	if err != nil {
		return nil, unavailable("find trend z series", err)
	}
	var rows []struct {
		ObservedAt time.Time `bson:"observed_at"`
		Status     string    `bson:"status"`
		Detection  *struct {
			Z *float64 `bson:"z"`
		} `bson:"detection"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, unavailable("decode trend z series", err)
	}
	for _, row := range rows {
		var z *float64
		if row.Detection != nil {
			z = row.Detection.Z
		}
		result = append(result, PublicZPoint{At: timeText(row.ObservedAt), Z: z, Status: normalizeTrendStatus(row.Status)})
	}
	return result, nil
}

// LifecycleSeries returns the topic's pre-trend buildup (up to 120h / 5 days before createdAt) followed by
// the trend's chronological 24h share and lifecycle status history, oldest first.
func (s *MongoStore) LifecycleSeries(ctx context.Context, topicID, trendID string, createdAt time.Time) ([]PublicLifecyclePoint, error) {
	result := []PublicLifecyclePoint{}
	if trendID == "" {
		return result, nil
	}
	if topicID != "" && !createdAt.IsZero() {
		preSince := createdAt.Add(-120 * time.Hour)
		// Exclude observations belonging to an earlier trend episode on the same topic (plan v0.9.18).
		var priorTrend struct {
			EndedAt *time.Time `bson:"ended_at"`
		}
		err := s.database.Collection(trendsCollection).FindOne(
			ctx,
			bson.M{"topic_id": topicID, "_id": bson.M{"$ne": trendID}, "namespace": namespaceScope(ctx),
				"ended_at": bson.M{"$lt": createdAt}},
			options.FindOne().SetSort(bson.D{{Key: "ended_at", Value: -1}}).SetProjection(bson.M{"ended_at": 1}),
		).Decode(&priorTrend)
		if err == nil && priorTrend.EndedAt != nil && priorTrend.EndedAt.After(preSince) {
			preSince = *priorTrend.EndedAt
		}
		preCursor, err := s.database.Collection(topicObservationsCollection).Find(
			ctx,
			bson.M{
				"topic_id":    topicID,
				"observed_at": bson.M{"$gt": preSince, "$lt": createdAt},
				"share_24h":   bson.M{"$ne": nil},
				"trend_id":    nil,
			},
			options.Find().SetSort(bson.D{{Key: "observed_at", Value: 1}}).SetLimit(40).SetProjection(bson.M{
				"observed_at": 1, "share_24h": 1,
			}),
		)
		if err != nil {
			return nil, unavailable("find pre-trend lifecycle series", err)
		}
		var preRows []struct {
			ObservedAt time.Time `bson:"observed_at"`
			Share24h   *float64  `bson:"share_24h"`
		}
		if err := preCursor.All(ctx, &preRows); err != nil {
			return nil, unavailable("decode pre-trend lifecycle series", err)
		}
		for _, row := range preRows {
			result = append(result, PublicLifecyclePoint{At: timeText(row.ObservedAt), Share24h: row.Share24h, Status: "PRE_TREND"})
		}
	}
	cursor, err := s.database.Collection(trendObservationsCollection).Find(
		ctx,
		bson.M{"trend_id": trendID},
		options.Find().SetSort(bson.D{{Key: "observed_at", Value: 1}}).SetLimit(96).SetProjection(bson.M{
			"observed_at": 1, "status": 1, "share_24h": 1, "smoothed_share_24h": 1,
		}),
	)
	if err != nil {
		return nil, unavailable("find trend lifecycle series", err)
	}
	var rows []struct {
		ObservedAt       time.Time `bson:"observed_at"`
		Status           string    `bson:"status"`
		Share24h         *float64  `bson:"share_24h"`
		SmoothedShare24h *float64  `bson:"smoothed_share_24h"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, unavailable("decode trend lifecycle series", err)
	}
	for _, row := range rows {
		result = append(result, PublicLifecyclePoint{
			At:               timeText(row.ObservedAt),
			Share24h:         row.Share24h,
			SmoothedShare24h: row.SmoothedShare24h,
			Status:           normalizeTrendStatus(row.Status),
		})
	}
	return result, nil
}

// Timeline returns the chronological development snapshots of a trend from `trend_analyses`, oldest first.
func (s *MongoStore) Timeline(ctx context.Context, trendID string) ([]PublicTimelineStep, error) {
	result := []PublicTimelineStep{}
	if trendID == "" {
		return result, nil
	}
	cursor, err := s.database.Collection("trend_analyses").Find(
		ctx,
		bson.M{"trend_id": trendID},
		options.Find().SetSort(bson.D{{Key: "evaluated_at", Value: 1}, {Key: "_id", Value: 1}}).SetLimit(50).SetProjection(bson.M{
			"evaluated_at": 1, "status": 1, "development": 1, "model_title": 1, "summary": 1, "key_events": 1,
		}),
	)
	if err != nil {
		return nil, unavailable("find trend timeline", err)
	}
	var rows []struct {
		EvaluatedAt time.Time `bson:"evaluated_at"`
		Status      string    `bson:"status"`
		Development *string   `bson:"development"`
		ModelTitle  *string   `bson:"model_title"`
		Summary     *string   `bson:"summary"`
		KeyEvents   []string  `bson:"key_events"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, unavailable("decode trend timeline", err)
	}
	for _, row := range rows {
		headline := row.Development
		if headline == nil || strings.TrimSpace(*headline) == "" {
			headline = row.ModelTitle
		}
		events := row.KeyEvents
		if events == nil {
			events = []string{}
		}
		result = append(result, PublicTimelineStep{
			At:          timeText(row.EvaluatedAt),
			Status:      normalizeTrendStatus(row.Status),
			Development: headline,
			Summary:     row.Summary,
			KeyEvents:   events,
		})
	}
	return result, nil
}
