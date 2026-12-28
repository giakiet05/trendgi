package publication

import (
	"cmp"
	"context"
	"errors"
	"fmt"
	"regexp"
	"slices"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/ranking"
	"github.com/giakiet05/thesis/apps/server/internal/storyevents"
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
	// Evaluations returns the ranked figures at the latest two evaluations of the given topics.
	Evaluations(ctx context.Context, topicIDs []string) (Evaluations, error)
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
	topicAnalysesCollection     = "topic_analyses"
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

// storedDynamics is the spread summary stored on `topics.dynamics`.
type storedDynamics struct {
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
}

// public converts the stored summary; channel names stay behind.
func (d *storedDynamics) public() *PublicDynamics {
	if d == nil {
		return nil
	}
	windows := make([]PublicDynamicsWindow, 0, len(d.Windows))
	for _, w := range d.Windows {
		windows = append(windows, PublicDynamicsWindow{Start: timeText(w.Start), Posts: w.Posts, Channels: w.Channels, NewChannels: w.NewChannels})
	}
	shares := d.SourceShares
	if shares == nil {
		shares = map[string]float64{}
	}
	return &PublicDynamics{EvaluatedAt: timeText(d.EvaluatedAt), WindowHours: d.WindowHours, FirstPostAt: timeText(d.FirstPostAt), FirstSource: d.FirstSource,
		Posts: d.Posts, Channels: d.Channels, OutsideSeedShare: d.OutsideSeedShare, TopChannelsShare: d.TopChannelsShare, SourceShares: shares, Windows: windows}
}

// storedTopic is the projection of a `topics` document read by this package.
type storedTopic struct {
	ID                string           `bson:"_id"`
	Name              string           `bson:"name"`
	NameOverride      *string          `bson:"name_override"`
	Subject           *string          `bson:"subject"`
	Matter            *string          `bson:"matter"`
	Domain            *string          `bson:"domain"`
	CreatedAt         time.Time        `bson:"created_at"`
	LastSeenAt        time.Time        `bson:"last_seen_at"`
	Sources           map[string]int64 `bson:"sources"`
	RepresentativeIDs []string         `bson:"representative_document_ids"`
	AnchorIDs         []string         `bson:"anchor_document_ids"`
	Analysis          *struct {
		Summary          *string                 `bson:"summary"`
		Development      *string                 `bson:"development"`
		Entities         []string                `bson:"entities"`
		Sentiment        *string                 `bson:"sentiment"`
		Risk             *string                 `bson:"risk"`
		RiskReason       *string                 `bson:"risk_reason"`
		Marketing        *PublicAudienceGuidance `bson:"marketing"`
		SocialManagement *PublicAudienceGuidance `bson:"social_management"`
		SelectedPosts    []struct {
			DocumentID   string `bson:"document_id"`
			Source       string `bson:"source"`
			DisplayTitle string `bson:"display_title"`
		} `bson:"selected_posts"`
	} `bson:"analysis"`
	Events []storyevents.Event `bson:"events"`
	// EventEdits are the admin's edits of the events; they win over them.
	EventEdits   []storyevents.Edit `bson:"event_edits"`
	Dynamics     *storedDynamics    `bson:"dynamics"`
	Hidden       bson.Raw           `bson:"hidden"`
	AbsorbedInto *struct {
		TopicID string `bson:"topic_id"`
	} `bson:"absorbed_into"`
	// Removed is set by REVIEW_TOPICS: the topic left its matter, or was merged into another one.
	Removed *struct {
		Into *string `bson:"into"`
	} `bson:"removed"`
	// DomainOverride is the admin's domain choice (ADR-0047); it wins over `domain`.
	DomainOverride *struct {
		Value string `bson:"value"`
	} `bson:"domain_override"`
	Facets      []FacetRecord     `bson:"facets"`
	Publication *Publication      `bson:"publication"`
	Engagement  *PublicEngagement `bson:"engagement"`
}

// record converts the stored projection.
func (t storedTopic) record() TopicRecord {
	if t.Engagement != nil && t.Engagement.BySource == nil {
		t.Engagement.BySource = map[string]PublicSourceEngagement{}
	}
	record := TopicRecord{ID: t.ID, Name: t.Name, NameOverride: t.NameOverride, Subject: t.Subject, Matter: t.Matter, Domain: t.Domain, Sources: t.Sources,
		CreatedAt: t.CreatedAt, LastSeenAt: t.LastSeenAt, DocumentIDs: append(slices.Clone(t.RepresentativeIDs), t.AnchorIDs...), Publication: t.Publication,
		Engagement: t.Engagement, Dynamics: t.Dynamics.public(), Hidden: len(t.Hidden) > 0}
	if t.Sources == nil {
		record.Sources = map[string]int64{}
	}
	if a := t.Analysis; a != nil {
		record.Summary, record.Development, record.Entities = a.Summary, a.Development, a.Entities
		record.Sentiment, record.Risk, record.RiskReason = a.Sentiment, a.Risk, a.RiskReason
		for _, audience := range []*PublicAudienceGuidance{a.Marketing, a.SocialManagement} {
			if audience != nil && audience.Actions == nil {
				audience.Actions = []string{}
			}
		}
		if a.Marketing != nil || a.SocialManagement != nil {
			record.Guidance = &PublicGuidance{Marketing: a.Marketing, SocialManagement: a.SocialManagement}
		}
		for _, post := range a.SelectedPosts {
			if id := strings.TrimSpace(post.DocumentID); id != "" {
				record.SelectedPosts = append(record.SelectedPosts, CuratedEvidenceRecord{DocumentID: id, Source: strings.TrimSpace(post.Source), DisplayTitle: strings.TrimSpace(post.DisplayTitle)})
			}
		}
	}
	for _, facet := range t.Facets {
		// A part without a summary has too few posts to tell readers anything yet.
		if facet.Size > 0 && facet.Summary != nil && strings.TrimSpace(*facet.Summary) != "" {
			record.Facets = append(record.Facets, facet)
		}
	}
	slices.SortStableFunc(record.Facets, func(a, b FacetRecord) int { return cmp.Compare(b.Size, a.Size) })
	shown := storyevents.Apply(t.Events, t.EventEdits)
	if len(t.EventEdits) > 0 {
		// The stored sentence may tell what the admin corrected or deleted.
		record.Development, record.EventEdits = storyevents.Latest(shown), t.EventEdits
	}
	for _, event := range shown {
		if text := strings.TrimSpace(event.Text); text != "" {
			record.Events = append(record.Events, StoryEventRecord{Date: event.Date, Text: text, Major: event.Major, FirstSeenAt: event.FirstSeenAt})
		}
	}
	if t.AbsorbedInto != nil {
		target := t.AbsorbedInto.TopicID
		record.AbsorbedInto = &target
	}
	if t.Removed != nil {
		if record.AbsorbedInto = t.Removed.Into; t.Removed.Into == nil {
			record.Hidden = true
		}
	}
	if t.DomainOverride != nil && t.DomainOverride.Value != "" {
		value := t.DomainOverride.Value
		record.Domain = &value
	}
	return record
}

// topicProjection limits topic reads to the fields storedTopic decodes.
var topicProjection = bson.M{"name": 1, "name_override": 1, "subject": 1, "matter": 1, "domain": 1, "created_at": 1, "last_seen_at": 1, "sources": 1,
	"representative_document_ids": 1, "anchor_document_ids": 1, "analysis.summary": 1, "analysis.development": 1,
	"analysis.entities": 1, "analysis.sentiment": 1, "analysis.risk": 1, "analysis.risk_reason": 1, "analysis.marketing": 1, "analysis.social_management": 1,
	"analysis.selected_posts": 1, "events": 1, storyevents.EditsField: 1, "dynamics": 1, "facets": 1, "hidden": 1, "absorbed_into.topic_id": 1, "removed.into": 1, "domain_override.value": 1,
	"publication": 1, "engagement": 1}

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
		// A merged topic may have lost its only trend to the survivor, but its links must keep redirecting.
		bson.M{"removed.into": bson.M{"$type": "string"}},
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
	ID          string     `bson:"_id"`
	TopicID     string     `bson:"topic_id"`
	Status      string     `bson:"status"`
	StartedAt   time.Time  `bson:"started_at"`
	UpdatedAt   time.Time  `bson:"updated_at"`
	EndedAt     *time.Time `bson:"ended_at"`
	PeakPosts   int64      `bson:"peak_posts"`
	PeakAt      *time.Time `bson:"peak_at"`
	DismissedBy *string    `bson:"dismissed_by"`
	Label       *struct {
		Value string `bson:"value"`
	} `bson:"label"`
}

// Trends reads live trends of the given topics, newest start first.
func (s *MongoStore) Trends(ctx context.Context, topicIDs []string) ([]TrendRecord, error) {
	if len(topicIDs) == 0 {
		return []TrendRecord{}, nil
	}
	cursor, err := s.database.Collection(trendsCollection).Find(ctx, bson.M{"namespace": namespaceScope(ctx), "topic_id": bson.M{"$in": topicIDs}},
		options.Find().SetSort(bson.D{{Key: "started_at", Value: -1}, {Key: "_id", Value: 1}}).SetProjection(bson.M{
			"topic_id": 1, "status": 1, "started_at": 1, "updated_at": 1, "ended_at": 1, "peak_posts": 1, "peak_at": 1, "dismissed_by": 1, "label.value": 1}))
	if err != nil {
		return nil, unavailable("find trends", err)
	}
	var stored []storedTrend
	if err := cursor.All(ctx, &stored); err != nil {
		return nil, unavailable("decode trends", err)
	}
	records := make([]TrendRecord, 0, len(stored))
	for _, trend := range stored {
		records = append(records, TrendRecord{ID: trend.ID, TopicID: trend.TopicID, Status: trend.Status, StartedAt: trend.StartedAt, UpdatedAt: trend.UpdatedAt,
			EndedAt: trend.EndedAt, PeakPosts: trend.PeakPosts, PeakAt: trend.PeakAt, Dismissed: trend.DismissedBy != nil,
			FalseAlarm: trend.Label != nil && trend.Label.Value == "FALSE_ALARM"})
	}
	return records, nil
}

// currentRow matches observations of this pipeline; rows of the previous one have no 24-hour count.
var currentRow = bson.M{"$type": "number"}

// Evaluations finds the two most recent evaluation times among the topics and what the ranking reads there.
func (s *MongoStore) Evaluations(ctx context.Context, topicIDs []string) (Evaluations, error) {
	result := Evaluations{Current: map[string]ranking.Activity{}, Previous: map[string]ranking.Activity{}}
	if len(topicIDs) == 0 {
		return result, nil
	}
	collection := s.database.Collection(topicObservationsCollection)
	cursor, err := collection.Aggregate(ctx, mongo.Pipeline{
		{{Key: "$match", Value: bson.M{"topic_id": bson.M{"$in": topicIDs}, "posts_24h": currentRow}}},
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
	cursor, err = collection.Find(ctx, bson.M{"topic_id": bson.M{"$in": topicIDs}, "observed_at": bson.M{"$in": at}, "posts_24h": currentRow},
		options.Find().SetProjection(bson.M{"topic_id": 1, "observed_at": 1, "posts_24h": 1, "posts": 1, "interactions": 1}))
	if err != nil {
		return result, unavailable("find evaluations", err)
	}
	var rows []struct {
		TopicID    string    `bson:"topic_id"`
		ObservedAt time.Time `bson:"observed_at"`
		Recent     int64     `bson:"posts_24h"`
		Posts      int64     `bson:"posts"`
		// Interactions is absent on runs before v0.9.25 and null when no source reports any.
		Interactions bson.RawValue `bson:"interactions"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return result, unavailable("decode evaluations", err)
	}
	comparable := true
	for _, row := range rows {
		activity := ranking.Activity{Recent: row.Recent, Posts: row.Posts}
		if total, ok := row.Interactions.AsInt64OK(); ok {
			activity.Interactions = &total
		}
		if row.ObservedAt.Equal(result.At) {
			result.Current[row.TopicID] = activity
			continue
		}
		result.Previous[row.TopicID] = activity
		comparable = comparable && !row.Interactions.IsZero()
	}
	if !comparable {
		clear(result.Previous)
		result.PreviousAt = nil
	}
	return result, nil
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
			"author.display_name": 1, "author.username": 1, "author.followers": 1, "metrics": 1}))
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
			Username    *string `bson:"username"`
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
		// Threads often reports only the account name.
		if name := o.Author.Username; (record.DisplayName == nil || strings.TrimSpace(*record.DisplayName) == "") && name != nil && *name != "" {
			handle := "@" + strings.TrimPrefix(*name, "@")
			record.DisplayName = &handle
		}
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
func (s *MongoStore) DailyCounts(ctx context.Context, topicID string) ([]PublicDailyCount, error) {
	result := []PublicDailyCount{}
	if topicID == "" {
		return result, nil
	}
	cursor, err := s.database.Collection(assignmentsCollection).Aggregate(ctx, mongo.Pipeline{
		{{Key: "$match", Value: bson.M{"topic_id": topicID, "namespace": namespaceScope(ctx), "published_at": bson.M{"$type": "date"}}}},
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

// lifecyclePoints bounds the activity curve: 30 days of 6-hour runs.
const lifecyclePoints = 120

// activityRow is one observation on the activity curve.
type activityRow struct {
	ObservedAt  time.Time `bson:"observed_at"`
	Posts       int64     `bson:"posts_24h"`
	TrendStatus *string   `bson:"trend_status"`
}

// LifecycleSeries returns the topic's latest runs with their 24-hour post count and trend state, oldest first.
//
// A trend that came from a topic merged into this one brings the runs it had there, so the curve starts where the trend did.
func (s *MongoStore) LifecycleSeries(ctx context.Context, topicID string) ([]PublicLifecyclePoint, error) {
	var moved []string
	if err := s.database.Collection(trendsCollection).Distinct(ctx, "_id", bson.M{"topic_id": topicID, "moved_from": bson.M{"$type": "string"}}).Decode(&moved); err != nil {
		return nil, unavailable("list moved trends", err)
	}
	cursor, err := s.database.Collection(topicObservationsCollection).Find(ctx, bson.M{"posts_24h": currentRow, "$or": bson.A{
		bson.M{"topic_id": topicID}, bson.M{"trend_id": bson.M{"$in": moved}}}},
		options.Find().SetSort(bson.D{{Key: "observed_at", Value: -1}, {Key: "trend_id", Value: -1}}).SetLimit(2*lifecyclePoints).SetProjection(bson.M{
			"observed_at": 1, "posts_24h": 1, "trend_status": 1}))
	if err != nil {
		return nil, unavailable("find topic activity", err)
	}
	var rows []activityRow
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, unavailable("decode topic activity", err)
	}
	// Both topics may have a row of the same run; the one with the trend comes first.
	rows = slices.CompactFunc(rows, func(a, b activityRow) bool { return a.ObservedAt.Equal(b.ObservedAt) })
	rows = rows[:min(lifecyclePoints, len(rows))]
	result := make([]PublicLifecyclePoint, 0, len(rows))
	for _, row := range slices.Backward(rows) {
		status := "NONE"
		if row.TrendStatus != nil {
			status = *row.TrendStatus
		}
		result = append(result, PublicLifecyclePoint{At: timeText(row.ObservedAt), Posts: row.Posts, Status: status})
	}
	return result, nil
}

// Timeline returns how a topic's content was updated over time from `topic_analyses`, oldest first.
func (s *MongoStore) Timeline(ctx context.Context, topicID string) ([]PublicTimelineStep, error) {
	cursor, err := s.database.Collection(topicAnalysesCollection).Find(ctx, bson.M{"topic_id": topicID},
		options.Find().SetSort(bson.D{{Key: "evaluated_at", Value: -1}, {Key: "_id", Value: 1}}).SetLimit(50).SetProjection(bson.M{
			"evaluated_at": 1, "development": 1, "summary": 1}))
	if err != nil {
		return nil, unavailable("find topic timeline", err)
	}
	var rows []struct {
		EvaluatedAt time.Time `bson:"evaluated_at"`
		Development *string   `bson:"development"`
		Summary     *string   `bson:"summary"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, unavailable("decode topic timeline", err)
	}
	result := make([]PublicTimelineStep, 0, len(rows))
	for _, row := range slices.Backward(rows) {
		result = append(result, PublicTimelineStep{At: timeText(row.EvaluatedAt), Development: row.Development, Summary: row.Summary})
	}
	return result, nil
}
