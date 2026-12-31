package analytics

import (
	"cmp"
	"context"
	"errors"
	"fmt"
	"slices"
	"time"
	"unicode/utf8"

	"github.com/giakiet05/thesis/apps/server/internal/storyevents"
	"github.com/google/uuid"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Bounds keep the snapshot small enough for one dashboard request.
const (
	maxTopics = 300
	// maxSnapshotObservations bounds each topic of the whole snapshot; a detail page shows 30 days of 6-hour runs.
	maxSnapshotObservations = 24
	maxDetailObservations   = 120
	maxDetailTrends         = 50
	maxMetricPoints         = 20
	maxTextRunes            = 1500
	maxCommentsPerTopic     = 10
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
	documents         *mongo.Collection
	items             *mongo.Collection
	observations      *mongo.Collection
	comments          *mongo.Collection
	actions           *mongo.Collection
	checks            *mongo.Collection
	runDocuments      *mongo.Collection
	analyses          *mongo.Collection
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
		trends:      database.Collection("trends"),
		documents:   database.Collection("item_documents"), items: database.Collection("content_items"),
		observations: database.Collection("item_observations"), comments: database.Collection("item_comments"), actions: database.Collection(ManualActionsCollection),
		checks: database.Collection("topic_checks"), runDocuments: database.Collection("run_documents"),
		analyses: database.Collection(TopicAnalysesCollection),
		now:      func() time.Time { return time.Now().UTC().Truncate(time.Millisecond) },
		newID:    newActionID,
	}, nil
}

// storedOverride is a human `{value, updated_at}` override of a topic field (`domain_override`).
type storedOverride struct {
	Value     string    `bson:"value"`
	UpdatedAt time.Time `bson:"updated_at"`
}

type storedTopic struct {
	ID                        string              `bson:"_id"`
	Name                      string              `bson:"name"`
	NameOverride              *string             `bson:"name_override"`
	Subject                   *string             `bson:"subject"`
	Matter                    *string             `bson:"matter"`
	Domain                    *string             `bson:"domain"`
	DomainOverride            *storedOverride     `bson:"domain_override"`
	Confirmed                 bool                `bson:"confirmed"`
	Archived                  bool                `bson:"archived_model"`
	CreatedAt                 time.Time           `bson:"created_at"`
	LastSeenAt                time.Time           `bson:"last_seen_at"`
	LastRunID                 string              `bson:"last_run_id"`
	LifecycleStatus           *string             `bson:"lifecycle_status"`
	Size                      int64               `bson:"size"`
	Sources                   map[string]int64    `bson:"sources"`
	Clusters                  int64               `bson:"clusters"`
	RepresentativeDocumentIDs []string            `bson:"representative_document_ids"`
	SampleDocumentIDs         []string            `bson:"sample_document_ids"`
	AnchorDocumentIDs         []string            `bson:"anchor_document_ids"`
	Analysis                  *storedAnalysis     `bson:"analysis"`
	Events                    []storyevents.Event `bson:"events"`
	EventEdits                []storyevents.Edit  `bson:"event_edits"`
	Hidden                    *storedHidden       `bson:"hidden"`
	Removed                   *storedRemoval      `bson:"removed"`
	ReanalyzeRequestedAt      *time.Time          `bson:"reanalyze_requested_at"`
	EmbeddingModel            *string             `bson:"embedding_model"`
	Engagement                *storedEngagement   `bson:"engagement"`
	Dynamics                  map[string]any      `bson:"dynamics"`
	Facets                    []storedFacet       `bson:"facets"`
	FacetsOtherSize           int64               `bson:"facets_other_size"`
	FacetsState               struct {
		OffTopicSize int64  `bson:"off_topic_size"`
		PlannedSize  int64  `bson:"planned_size"`
		Kind         string `bson:"kind"`
	} `bson:"facets_state"`
}

// storedFacet is one entry of `topics.facets`, written by ANALYZE_TOPICS.
type storedFacet struct {
	ID                        string     `bson:"id"`
	Name                      string     `bson:"name"`
	Description               string     `bson:"description"`
	Summary                   *string    `bson:"summary"`
	Size                      int64      `bson:"size"`
	Share                     float64    `bson:"share"`
	New24h                    int64      `bson:"new_24h"`
	LastSeenAt                *time.Time `bson:"last_seen_at"`
	RepresentativeDocumentIDs []string   `bson:"representative_document_ids"`
}

// facetDocuments lists the documents shown under the parts of the topic.
func (t storedTopic) facetDocuments() []string {
	documents := []string{}
	for _, facet := range t.Facets {
		documents = append(documents, facet.RepresentativeDocumentIDs...)
	}
	return documents
}

// facetsKind explains why the topic has parts or not; nil when an older run looked at it without storing the outcome.
func (t storedTopic) facetsKind() *string {
	kind := t.FacetsState.Kind
	switch {
	case len(t.Facets) > 0:
		kind = "EVENT"
	case kind == "" && t.FacetsState.PlannedSize == 0:
		kind = "NOT_ASKED"
	case kind == "":
		return nil
	}
	return &kind
}

// topicFacets converts the stored parts for the API; documents without a known item are left out.
func topicFacets(stored []storedFacet, itemOf map[string]string) []TopicFacet {
	facets := make([]TopicFacet, 0, len(stored))
	for _, facet := range stored {
		facets = append(facets, TopicFacet{ID: facet.ID, Name: facet.Name, Description: facet.Description, Summary: facet.Summary, Size: facet.Size,
			Share: facet.Share, New24h: facet.New24h, LastSeenAt: optionalTime(facet.LastSeenAt),
			RepresentativeIDs: orEmpty(memberItems(facet.RepresentativeDocumentIDs, len(facet.RepresentativeDocumentIDs), itemOf))})
	}
	return facets
}

// displayName is the name readers see: the user's, otherwise the topic's own.
func (t storedTopic) displayName() string { return topicDisplayName(t.NameOverride, t.Name) }

// effectiveDomain is the user's domain choice, otherwise the topic's own.
func (t storedTopic) effectiveDomain() *string {
	if override := topicDomainOverride(t.DomainOverride); override != nil {
		value := string(override.Value)
		return &value
	}
	return t.Domain
}

// evidenceDocuments lists the documents shown on the topic page.
func (t storedTopic) evidenceDocuments() []string {
	documents := slices.Clone(t.RepresentativeDocumentIDs[:min(evidencePerTopic, len(t.RepresentativeDocumentIDs))])
	documents = append(documents, t.SampleDocumentIDs[:min(samplesPerTopic, len(t.SampleDocumentIDs))]...)
	documents = append(documents, t.AnchorDocumentIDs...)
	if t.Analysis != nil {
		for _, post := range t.Analysis.SelectedPosts {
			documents = append(documents, post.DocumentID)
		}
	}
	if t.Engagement != nil {
		documents = append(documents, t.Engagement.TopDocumentIDs...)
	}
	return documents
}

// storedEngagement is the Processor's precomputed engagement summary on `topics` (plan v0.9.8 3.1).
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

type storedAnalysis struct {
	Summary       *string  `bson:"summary"`
	Entities      []string `bson:"entities"`
	SelectedPosts []struct {
		DocumentID   string `bson:"document_id"`
		Source       string `bson:"source"`
		DisplayTitle string `bson:"display_title"`
	} `bson:"selected_posts"`
	Development      *string           `bson:"development"`
	Marketing        *AudienceGuidance `bson:"marketing"`
	SocialManagement *AudienceGuidance `bson:"social_management"`
	Sentiment        *string           `bson:"sentiment"`
	Risk             *string           `bson:"risk"`
	RiskReason       *string           `bson:"risk_reason"`
	ReviewStatus     *string           `bson:"review_status"`
	Model            string            `bson:"model"`
	AnalyzedAt       time.Time         `bson:"analyzed_at"`
}

type storedObservation struct {
	ID               string            `bson:"_id"`
	TopicID          string            `bson:"topic_id"`
	ObservedAt       time.Time         `bson:"observed_at"`
	Posts24h         int64             `bson:"posts_24h"`
	PreviousPosts24h int64             `bson:"previous_posts_24h"`
	Channels24h      int64             `bson:"channels_24h"`
	Sources24h       map[string]int64  `bson:"sources_24h"`
	Posts            int64             `bson:"posts"`
	DownSources      map[string]string `bson:"down_sources"`
	TrendID          *string           `bson:"trend_id"`
	TrendStatus      *string           `bson:"trend_status"`
	LowStreak        *int64            `bson:"low_streak"`
	Opening          *TrendOpening     `bson:"opening"`
}

type storedTrend struct {
	ID               string           `bson:"_id"`
	TopicID          string           `bson:"topic_id"`
	Status           string           `bson:"status"`
	StartedAt        time.Time        `bson:"started_at"`
	UpdatedAt        time.Time        `bson:"updated_at"`
	ObservedAt       *time.Time       `bson:"observed_at"`
	EndedAt          *time.Time       `bson:"ended_at"`
	EndReason        *string          `bson:"end_reason"`
	OpenReason       *string          `bson:"open_reason"`
	OpenThreshold    *int64           `bson:"open_threshold"`
	Posts24h         int64            `bson:"posts_24h"`
	PreviousPosts24h int64            `bson:"previous_posts_24h"`
	Channels24h      int64            `bson:"channels_24h"`
	Sources24h       map[string]int64 `bson:"sources_24h"`
	PeakPosts        int64            `bson:"peak_posts"`
	PeakAt           *time.Time       `bson:"peak_at"`
	LowStreak        int64            `bson:"low_streak"`
	// DismissedBy, Dismissal and Label are written by manual actions only.
	DismissedBy *string          `bson:"dismissed_by"`
	Dismissal   *storedDismissal `bson:"dismissal"`
	Label       *storedLabel     `bson:"label"`
}

// Snapshot reads the most recently seen topics with their observations, trends and evidence items.
//
// Parameters:
//   - namespace: "" for live data (topics and trends without a namespace), or a backtest series name.
func (r *Repository) Snapshot(ctx context.Context, namespace string) (Snapshot, error) {
	return r.snapshot(ctx, namespace, "", "")
}

// namespaceScope returns the stored `namespace` of a series name; live data has null.
func namespaceScope(namespace string) any {
	if namespace == "" {
		return nil
	}
	return namespace
}

// snapshot loads every recent topic, or one topic when topicID is set.
//
// Parameters:
//   - requestedTrend: a trend that must be in the result with all its observations, however old it is; "" for none.
func (r *Repository) snapshot(ctx context.Context, namespace, topicID, requestedTrend string) (Snapshot, error) {
	snapshot := Snapshot{Topics: []Topic{}, Trends: []Trend{}, Items: []Item{}}
	scope := namespaceScope(namespace)
	filter := bson.M{"namespace": scope}
	limit := maxSnapshotObservations
	if topicID != "" {
		filter["_id"] = topicID
		limit = maxDetailObservations
	}
	var topics []storedTopic
	if err := r.find(ctx, r.topics, filter, options.Find().SetProjection(bson.M{"centroid": 0, "before": 0}).
		SetSort(bson.D{{Key: "last_seen_at", Value: -1}, {Key: "_id", Value: 1}}).SetLimit(maxTopics), &topics, "topics"); err != nil {
		return snapshot, err
	}
	if topicID != "" && len(topics) == 0 {
		return snapshot, ErrTopicNotFound
	}
	topicIDs := make([]string, 0, len(topics))
	topicOf := make(map[string]storedTopic, len(topics))
	documentIDs := []string{}
	for _, topic := range topics {
		topicIDs = append(topicIDs, topic.ID)
		topicOf[topic.ID] = topic
		documentIDs = append(documentIDs, topic.evidenceDocuments()...)
		if topicID != "" {
			// The list shows no posts per part, and up to 36 more per topic would only slow it down.
			documentIDs = append(documentIDs, topic.facetDocuments()...)
		}
	}
	stored, err := r.latestObservations(ctx, topicIDs, limit)
	if err != nil {
		return snapshot, err
	}
	trends, err := r.topicTrends(ctx, scope, topicIDs, topicID, requestedTrend)
	if err != nil {
		return snapshot, err
	}
	daily, err := r.dailyCounts(ctx, topicIDs)
	if err != nil {
		return snapshot, err
	}
	itemOf, err := r.documentItems(ctx, documentIDs)
	if err != nil {
		return snapshot, err
	}
	if snapshot.Items, err = r.evidenceItems(ctx, itemOf, scope); err != nil {
		return snapshot, err
	}
	urlByItem := make(map[string]string, len(snapshot.Items))
	itemIDs := make([]string, 0, len(snapshot.Items))
	for _, item := range snapshot.Items {
		urlByItem[item.ID] = item.URL
		itemIDs = append(itemIDs, item.ID)
	}
	comments, err := r.itemComments(ctx, itemIDs)
	if err != nil {
		return snapshot, err
	}
	byTopic, byTrend := map[string][]TopicObservation{}, map[string][]TopicObservation{}
	var latest time.Time
	for _, row := range stored {
		observation := topicObservation(row)
		byTopic[row.TopicID] = append(byTopic[row.TopicID], observation)
		if row.TrendID != nil {
			byTrend[*row.TrendID] = append(byTrend[*row.TrendID], observation)
		}
		if row.ObservedAt.After(latest) {
			latest = row.ObservedAt
		}
	}
	if requestedTrend != "" {
		if byTrend[requestedTrend], err = r.trendObservations(ctx, requestedTrend); err != nil {
			return snapshot, err
		}
	}
	latestRunID := ""
	if scope == nil {
		latestRunID = r.latestCompletedLiveRunID(ctx)
	}
	for _, topic := range topics {
		view := topicView(topic, itemOf)
		if latestRunID != "" && view.Analysis == nil && view.LastRunID != "" && view.LastRunID != latestRunID {
			view.StaleUnanalyzed = true
		}
		view.Observations = orEmpty(byTopic[topic.ID])
		view.Daily = orEmpty(daily[topic.ID])
		view.TopComments = topComments(memberItems(topic.evidenceDocuments(), len(topic.evidenceDocuments()), itemOf), comments, urlByItem, maxCommentsPerTopic)
		snapshot.Topics = append(snapshot.Topics, view)
	}
	for _, trend := range trends {
		view := trendView(trend, topicOf[trend.TopicID])
		view.Observations = orEmpty(byTrend[trend.ID])
		snapshot.Trends = append(snapshot.Trends, view)
	}
	if !latest.IsZero() {
		value := format(latest)
		snapshot.UpdatedAt = &value
	}
	return snapshot, nil
}

// topicTrends reads the trends of the given topics, newest start first.
//
// Parameters:
//   - topicID: the single topic of a detail page, whose trends are bounded; "" for the whole snapshot.
//   - requested: a trend that must be present even when the bound dropped it.
func (r *Repository) topicTrends(ctx context.Context, scope any, topicIDs []string, topicID, requested string) ([]storedTrend, error) {
	opts := options.Find().SetSort(bson.D{{Key: "started_at", Value: -1}, {Key: "_id", Value: 1}})
	if topicID != "" {
		opts.SetLimit(maxDetailTrends)
	}
	var trends []storedTrend
	if err := r.find(ctx, r.trends, bson.M{"topic_id": bson.M{"$in": topicIDs}, "namespace": scope}, opts, &trends, "trends"); err != nil {
		return nil, err
	}
	if requested == "" || slices.ContainsFunc(trends, func(trend storedTrend) bool { return trend.ID == requested }) {
		return trends, nil
	}
	var older storedTrend
	if err := r.trends.FindOne(ctx, bson.M{"_id": requested, "namespace": scope, "topic_id": topicID}).Decode(&older); err != nil {
		return nil, classify(ctx, "read requested trend", err)
	}
	return append(trends[:min(maxDetailTrends-1, len(trends))], older), nil
}

// orEmpty replaces a nil slice so the API always sends an array.
func orEmpty[T any](values []T) []T {
	if values == nil {
		return []T{}
	}
	return values
}

// orEmptyMap replaces a nil map so the API always sends an object.
func orEmptyMap[V any](values map[string]V) map[string]V {
	if values == nil {
		return map[string]V{}
	}
	return values
}

// topicView maps a stored topic to the API shape, without its observations, daily counts and comments.
func topicView(topic storedTopic, itemOf map[string]string) Topic {
	analysis := topicAnalysis(topic.Analysis, itemOf)
	if analysis != nil && len(topic.EventEdits) > 0 {
		// The stored sentence may tell what the user corrected or deleted.
		analysis.Development = storyevents.Latest(storyevents.Apply(topic.Events, topic.EventEdits))
	}
	shown, deleted := storyEvents(topic.Events, topic.EventEdits)
	return Topic{ID: topic.ID, Name: topic.Name, NameOverride: topic.NameOverride, Subject: topic.Subject, Matter: topic.Matter,
		Domain: topic.Domain, DomainOverride: topicDomainOverride(topic.DomainOverride), Confirmed: topic.Confirmed, Archived: topic.Archived,
		CreatedAt: format(topic.CreatedAt), LastSeenAt: format(topic.LastSeenAt), LastRunID: topic.LastRunID, LifecycleStatus: topic.LifecycleStatus,
		Size: topic.Size, Sources: orEmptyMap(topic.Sources), Clusters: topic.Clusters, Daily: []DailyCount{},
		RepresentativeIDs: memberItems(topic.RepresentativeDocumentIDs, evidencePerTopic, itemOf),
		SampleIDs:         memberItems(topic.SampleDocumentIDs, samplesPerTopic, itemOf),
		AnchorIDs:         memberItems(topic.AnchorDocumentIDs, len(topic.AnchorDocumentIDs), itemOf),
		Observations:      []TopicObservation{}, Analysis: analysis, Events: shown, DeletedEvents: deleted,
		Hidden: topicHidden(topic.Hidden), Removed: topicRemoval(topic.Removed), ReanalyzeRequestedAt: optionalTime(topic.ReanalyzeRequestedAt), EmbeddingModel: topic.EmbeddingModel,
		Engagement: engagementSummary(topic.Engagement, itemOf), Dynamics: jsonFields(topic.Dynamics), TopComments: []PostComment{},
		Facets: topicFacets(topic.Facets, itemOf), FacetsKind: topic.facetsKind(), FacetsOtherSize: topic.FacetsOtherSize, FacetsOffTopicSize: topic.FacetsState.OffTopicSize}
}

// trendView maps a stored trend and its topic to the API shape, without its observations.
func trendView(trend storedTrend, topic storedTopic) Trend {
	view := Trend{ID: trend.ID, TopicID: trend.TopicID, Name: topic.displayName(), Domain: topic.effectiveDomain(), Status: trend.Status,
		StartedAt: format(trend.StartedAt), UpdatedAt: format(trend.UpdatedAt), ObservedAt: optionalTime(trend.ObservedAt),
		EndedAt: optionalTime(trend.EndedAt), EndReason: trend.EndReason, OpenReason: trend.OpenReason, OpenThreshold: trend.OpenThreshold,
		Posts24h: trend.Posts24h, PreviousPosts24h: trend.PreviousPosts24h, Channels24h: trend.Channels24h, Sources24h: orEmptyMap(trend.Sources24h),
		PeakPosts: trend.PeakPosts, PeakAt: optionalTime(trend.PeakAt), LowStreak: trend.LowStreak, Observations: []TopicObservation{},
		DismissedBy: trend.DismissedBy, Dismissal: trendDismissal(trend.Dismissal), Label: trendLabel(trend.Label)}
	if topic.Analysis != nil {
		view.Summary, view.Sentiment, view.Risk = topic.Analysis.Summary, topic.Analysis.Sentiment, topic.Analysis.Risk
	}
	return view
}

// topicObservation maps a stored observation to the API shape.
func topicObservation(row storedObservation) TopicObservation {
	return TopicObservation{ID: row.ID, At: format(row.ObservedAt), Posts24h: row.Posts24h, PreviousPosts24h: row.PreviousPosts24h,
		Channels24h: row.Channels24h, Sources24h: orEmptyMap(row.Sources24h), Posts: row.Posts,
		DownSources: orEmptyMap(row.DownSources), TrendID: row.TrendID, TrendStatus: row.TrendStatus, LowStreak: row.LowStreak, Opening: row.Opening}
}

// dailyCounts groups each topic's posts by local publication day and source.
//
// `topic_assignments` holds one row per document: the topic it belongs to now.
// Returns a map from topic ID to days in ascending order; topics without assignments are absent.
func (r *Repository) dailyCounts(ctx context.Context, topicIDs []string) (map[string][]DailyCount, error) {
	result := map[string][]DailyCount{}
	if len(topicIDs) == 0 {
		return result, nil
	}
	cursor, err := r.assignments.Aggregate(ctx, mongo.Pipeline{
		stage("$match", bson.M{"topic_id": bson.M{"$in": topicIDs}, "published_at": bson.M{"$type": "date"}}),
		stage("$group", bson.M{"_id": bson.M{"topic": "$topic_id", "source": "$source", "day": localDay("$published_at")}, "count": bson.M{"$sum": 1}}),
		stage("$sort", bson.D{{Key: "_id.topic", Value: 1}, {Key: "_id.day", Value: 1}, {Key: "_id.source", Value: 1}}),
	})
	if err != nil {
		return nil, classify(ctx, "aggregate topic assignments", err)
	}
	var rows []struct {
		Key struct {
			Topic  string `bson:"topic"`
			Source string `bson:"source"`
			Day    string `bson:"day"`
		} `bson:"_id"`
		Count int64 `bson:"count"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, classify(ctx, "decode topic assignments", err)
	}
	for _, row := range rows {
		days := result[row.Key.Topic]
		if len(days) == 0 || days[len(days)-1].Date != row.Key.Day {
			days = append(days, DailyCount{Date: row.Key.Day, Counts: map[string]int64{}})
		}
		days[len(days)-1].Counts[row.Key.Source] += row.Count
		result[row.Key.Topic] = days
	}
	return result, nil
}

// localDay is the expression of a date field's calendar day in displayTimezone.
func localDay(field string) bson.M {
	return bson.M{"$dateToString": bson.M{"format": "%Y-%m-%d", "date": field, "timezone": displayTimezone}}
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

// currentRow matches observation rows of the current pipeline; rows of the one before it have other fields.
var currentRow = bson.M{"$type": "number"}

// latestObservations loads the newest `limit` observations per topic, returned oldest first within each topic.
func (r *Repository) latestObservations(ctx context.Context, topicIDs []string, limit int) ([]storedObservation, error) {
	cursor, err := r.topicObservations.Aggregate(ctx, mongo.Pipeline{
		stage("$match", bson.M{"topic_id": bson.M{"$in": topicIDs}, "posts_24h": currentRow}),
		stage("$group", bson.M{"_id": "$topic_id", "rows": bson.M{"$topN": bson.M{
			"n": limit, "sortBy": bson.D{{Key: "observed_at", Value: -1}, {Key: "_id", Value: -1}}, "output": "$$ROOT",
		}}}),
		stage("$project", bson.M{"rows": bson.M{"$reverseArray": "$rows"}}),
		stage("$unwind", "$rows"), stage("$replaceRoot", bson.M{"newRoot": "$rows"}),
	})
	if err != nil {
		return nil, classify(ctx, "aggregate topic observations", err)
	}
	var rows []storedObservation
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, classify(ctx, "decode topic observations", err)
	}
	return rows, nil
}

// trendObservations loads the observations of one trend, oldest first, also those from before its topic was merged.
func (r *Repository) trendObservations(ctx context.Context, trendID string) ([]TopicObservation, error) {
	var rows []storedObservation
	if err := r.find(ctx, r.topicObservations, bson.M{"trend_id": trendID, "posts_24h": currentRow},
		options.Find().SetSort(bson.D{{Key: "observed_at", Value: -1}}).SetLimit(maxDetailObservations), &rows, "trend observations"); err != nil {
		return nil, err
	}
	slices.Reverse(rows)
	observations := make([]TopicObservation, 0, len(rows))
	for _, row := range rows {
		observations = append(observations, topicObservation(row))
	}
	return observations, nil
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

// itemTopics returns the topic each item belongs to now in one namespace; items without a topic are absent.
func (r *Repository) itemTopics(ctx context.Context, itemIDs []string, scope any) (map[string]string, error) {
	var rows []struct {
		ItemID  string  `bson:"content_item_id"`
		TopicID *string `bson:"topic_id"`
	}
	// An edited post has one row per document; the last run that placed one of them wins.
	if err := r.find(ctx, r.assignments, bson.M{"content_item_id": bson.M{"$in": itemIDs}, "namespace": scope},
		options.Find().SetProjection(bson.M{"content_item_id": 1, "topic_id": 1}).SetSort(bson.D{{Key: "evaluated_at", Value: 1}, {Key: "_id", Value: 1}}),
		&rows, "topic assignments"); err != nil {
		return nil, err
	}
	topics := make(map[string]string, len(rows))
	for _, row := range rows {
		if row.TopicID != nil {
			topics[row.ItemID] = *row.TopicID
		}
	}
	return topics, nil
}

// evidenceItems builds dashboard items from each item's observations, newest content last.
func (r *Repository) evidenceItems(ctx context.Context, itemOf map[string]string, scope any) ([]Item, error) {
	ids := []string{}
	for _, id := range itemOf {
		if !slices.Contains(ids, id) {
			ids = append(ids, id)
		}
	}
	slices.Sort(ids)
	membership, err := r.itemTopics(ctx, ids, scope)
	if err != nil {
		return nil, err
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
			item := Item{ID: o.ItemID, Observations: []MetricPoint{}}
			if topicID, ok := membership[o.ItemID]; ok {
				item.TopicID = &topicID
			}
			items = append(items, item)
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

// SetTopicDomain persists or clears a human domain override on one topic (plan v0.9.1 3.13, ADR-0047) and records
// a `set_domain` manual action. Only `domain_override` changes: identity, membership,
// content and trends are untouched.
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
	if topicID == "" {
		return nil, ErrTopicNotFound
	}
	now := r.now()
	update := bson.M{"$unset": bson.M{"domain_override": ""}}
	if value != nil {
		update = bson.M{"$set": bson.M{"domain_override": storedOverride{Value: *value, UpdatedAt: now}}}
	}
	var previous storedTopic
	err := r.topics.FindOneAndUpdate(ctx, bson.M{"_id": topicID}, update,
		options.FindOneAndUpdate().SetProjection(bson.M{"domain_override": 1}).SetReturnDocument(options.Before)).Decode(&previous)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return nil, ErrTopicNotFound
	}
	if err != nil {
		return nil, classify(ctx, "set topic domain", err)
	}
	var before *string
	if previous.DomainOverride != nil {
		before = &previous.DomainOverride.Value
	}
	if err := r.recordAction(ctx, storedAction{Subject: ActionSubjectTopic, SubjectID: topicID, Action: ActionSetDomain,
		Before: bson.M{"domain_override": optionalString(before)}, After: bson.M{"domain_override": optionalString(value)}, At: now}); err != nil {
		return nil, err
	}
	if domain == nil {
		return nil, nil
	}
	return &TopicDomainOverride{Value: *domain, UpdatedAt: format(now)}, nil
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

// topicAnalysis converts a stored analysis for the API; nil stays nil and empty slices serialize as [].
func topicAnalysis(stored *storedAnalysis, itemOf map[string]string) *TopicAnalysis {
	if stored == nil {
		return nil
	}
	selected := make([]SelectedPost, 0, len(stored.SelectedPosts))
	for _, post := range stored.SelectedPosts {
		if itemID, ok := itemOf[post.DocumentID]; ok {
			selected = append(selected, SelectedPost{ItemID: itemID, Source: post.Source, DisplayTitle: post.DisplayTitle})
		}
	}
	return &TopicAnalysis{Summary: stored.Summary, Entities: orEmpty(stored.Entities), SelectedPosts: selected,
		Development: stored.Development, Marketing: audienceGuidance(stored.Marketing), SocialManagement: audienceGuidance(stored.SocialManagement),
		Sentiment: stored.Sentiment, Risk: stored.Risk, RiskReason: stored.RiskReason, ReviewStatus: stored.ReviewStatus, Model: stored.Model, AnalyzedAt: format(stored.AnalyzedAt)}
}

// audienceGuidance ensures an empty action list serializes as [] instead of null.
func audienceGuidance(stored *AudienceGuidance) *AudienceGuidance {
	if stored == nil {
		return nil
	}
	return &AudienceGuidance{Stance: stored.Stance, Rationale: stored.Rationale, Actions: orEmpty(stored.Actions)}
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
	// The lists run under the Vietnamese collation, which only an index with the same collation can serve.
	for _, spec := range []struct {
		name  string
		keys  bson.D
		index string
	}{
		{"topics", bson.D{{Key: "namespace", Value: 1}, {Key: "last_seen_at", Value: -1}, {Key: "_id", Value: 1}}, "api_topics_namespace_recent"},
		{"topics", bson.D{{Key: "_id", Value: 1}, {Key: "namespace", Value: 1}}, "api_topics_id"},
		{"trends", bson.D{{Key: "topic_id", Value: 1}, {Key: "namespace", Value: 1}, {Key: "status", Value: 1}, {Key: "updated_at", Value: -1}, {Key: "_id", Value: 1}}, "api_trends_topic_open"},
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
// ENDED or already DISMISSED (or changed concurrently), or a storage error.
func (r *Repository) DismissTrend(ctx context.Context, trendID string, reason DismissReason, note string) (TrendDismissalUpdate, error) {
	if !reason.IsValid() || !validNote(note) {
		return TrendDismissalUpdate{}, ErrInvalidActionValue
	}
	trend, err := r.findTrend(ctx, trendID)
	if err != nil {
		return TrendDismissalUpdate{}, err
	}
	if trend.Status == TrendStatusEnded || trend.Status == TrendStatusDismissed ||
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

// maxTopicAnalyses bounds `GET /topics/:id/analyses`; a topic analyzed every 6-hour run for 30 days has 120.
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

// TrendLabels returns every labelled trend of every namespace, oldest label first, under its topic's name.
func (r *Repository) TrendLabels(ctx context.Context) ([]TrendLabelRow, error) {
	var rows []struct {
		ID        string       `bson:"_id"`
		TopicID   string       `bson:"topic_id"`
		Status    string       `bson:"status"`
		Label     *storedLabel `bson:"label"`
		Namespace *string      `bson:"namespace"`
	}
	projection := bson.M{"topic_id": 1, "status": 1, "label": 1, "namespace": 1}
	if err := r.find(ctx, r.trends, bson.M{"label.value": bson.M{"$in": bson.A{string(TrendLabelConfirmed), string(TrendLabelFalseAlarm)}}},
		options.Find().SetProjection(projection).SetSort(bson.D{{Key: "label.at", Value: 1}, {Key: "_id", Value: 1}}), &rows, "labelled trends"); err != nil {
		return nil, err
	}
	topicIDs := make([]string, 0, len(rows))
	for _, row := range rows {
		topicIDs = append(topicIDs, row.TopicID)
	}
	var topics []storedTopic
	if err := r.find(ctx, r.topics, bson.M{"_id": bson.M{"$in": topicIDs}},
		options.Find().SetProjection(bson.M{"name": 1, "name_override": 1}), &topics, "labelled topics"); err != nil {
		return nil, err
	}
	names := make(map[string]string, len(topics))
	for _, topic := range topics {
		names[topic.ID] = topic.displayName()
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
		result = append(result, TrendLabelRow{TrendID: row.ID, TopicID: row.TopicID, Title: names[row.TopicID], Status: row.Status,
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

// jsonFields converts a stored document to JSON-friendly values: BSON datetimes become RFC 3339 strings; nil stays nil.
func jsonFields(stored map[string]any) map[string]any {
	if stored == nil {
		return nil
	}
	converted := make(map[string]any, len(stored))
	for key, value := range stored {
		converted[key] = jsonValue(value)
	}
	return converted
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

// topComments collects, deduplicates, and ranks top anonymized comments across a topic's evidence items.
//
// Parameters:
//   - itemIDs: Evidence and top-engagement item IDs belonging to the topic.
//   - byItem: Loaded `item_comments` documents keyed by content item ID.
//   - urlByItem: Canonical post URL per content item ID.
//   - limit: Maximum number of comments returned.
//
// Returns:
//   - Non-nil slice of up to `limit` PostComment entries ordered by likes descending, then ID.
func topComments(itemIDs []string, byItem map[string]storedItemComments, urlByItem map[string]string, limit int) []PostComment {
	collected := make([]PostComment, 0)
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
			collected = append(collected, PostComment{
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
	likes := func(comment PostComment) int64 {
		if comment.Likes == nil {
			return -1
		}
		return *comment.Likes
	}
	slices.SortFunc(collected, func(a, b PostComment) int {
		return cmp.Or(cmp.Compare(likes(b), likes(a)), cmp.Compare(a.ID, b.ID))
	})
	return collected[:min(limit, len(collected))]
}
