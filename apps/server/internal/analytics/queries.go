package analytics

import (
	"context"
	"errors"
	"fmt"
	"math"
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/ranking"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// ListQuery is the closed API query contract; Size is restricted to the UI's supported limits.
type ListQuery struct {
	Namespace, Search, Source, Status, Sort, Tab, Activity, Domain, Risk, Sentiment, Label, From, To string
	Number, Size                                                                                     int64
	NoSparkline                                                                                      bool
}

// ListItem contains only list-visible fields, never evidence, content history or full detail objects.
type ListItem struct {
	ID        string  `bson:"id" json:"id"`
	TopicID   string  `bson:"topic_id" json:"topic_id,omitempty"`
	Name      string  `bson:"name" json:"name"`
	Domain    *string `bson:"domain" json:"domain"`
	Sentiment *string `bson:"sentiment" json:"sentiment"`
	Risk      *string `bson:"risk" json:"risk"`
	// Size counts the posts of the topic's latest cluster; Posts24h those published in the last 24 hours.
	Size             *int64 `bson:"size" json:"size"`
	Posts24h         *int64 `bson:"posts_24h" json:"posts_24h"`
	PreviousPosts24h *int64 `bson:"previous_posts_24h" json:"previous_posts_24h"`
	Channels24h      *int64 `bson:"channels_24h" json:"channels_24h"`
	// Score orders open trends, 0 to 100 (ADR-0058); null on closed trends and on topics.
	Score *float64 `bson:"score" json:"score,omitempty"`
	// Sources counts the topic's posts per source; on a trend only those of the last 24 hours.
	Sources    map[string]int64 `bson:"sources" json:"sources"`
	Engagement *ListEngagement  `bson:"engagement" json:"engagement,omitempty"`
	// Confirmed, Archived, Hidden, OpenTrendID and Sparkline describe topics only.
	Confirmed *bool       `bson:"confirmed" json:"confirmed,omitempty"`
	Archived  *bool       `bson:"archived" json:"archived,omitempty"`
	Hidden    *ListHidden `bson:"hidden" json:"hidden,omitempty"`
	// Removed is OFF_MATTER or DUPLICATE when REVIEW_TOPICS took the topic down.
	Removed         *string `bson:"removed" json:"removed,omitempty"`
	LastRunID       string  `bson:"last_run_id" json:"last_run_id,omitempty"`
	HasAnalysis     *bool   `bson:"has_analysis" json:"-"`
	StaleUnanalyzed bool    `bson:"-" json:"stale_unanalyzed,omitempty"`
	OpenTrendID     string  `bson:"open_trend_id" json:"open_trend_id,omitempty"`
	Sparkline   []int64 `bson:"-" json:"sparkline,omitempty"`
	// Status is the trend's status, or that of the topic's open trend.
	Status string `bson:"status" json:"status,omitempty"`
	// PeakPosts, StartedAt, EndedAt, EndReason and Label describe trends only.
	PeakPosts *int64     `bson:"peak_posts" json:"peak_posts,omitempty"`
	StartedAt *time.Time `bson:"started_at" json:"started_at,omitempty"`
	EndedAt   *time.Time `bson:"ended_at" json:"ended_at,omitempty"`
	EndReason *string    `bson:"end_reason" json:"end_reason,omitempty"`
	Label     *ListLabel `bson:"label" json:"label,omitempty"`
	Updated   time.Time  `bson:"updated" json:"updated_at"`
}

// ListResult keeps the DB-filtered page and tab counts; counts exclude only the selected tab.
type ListResult struct {
	Items  []ListItem          `json:"items"`
	Page   httpserver.PageMeta `json:"page"`
	Counts map[string]int64    `json:"counts"`
}

// ParseListQuery validates closed fields, duplicate parameters, date bounds and safe pagination arithmetic.
func ParseListQuery(values url.Values, collection string) (ListQuery, error) {
	q := ListQuery{Number: 1, Size: 25}
	fields := map[string]*string{"namespace": &q.Namespace, "q": &q.Search, "source": &q.Source, "status": &q.Status, "sort": &q.Sort, "tab": &q.Tab, "activity": &q.Activity, "domain": &q.Domain, "risk": &q.Risk, "sentiment": &q.Sentiment, "label": &q.Label, "from": &q.From, "to": &q.To}
	for key, items := range values {
		if len(items) != 1 {
			return q, fmt.Errorf("%s must occur once", key)
		}
		v := strings.TrimSpace(items[0])
		if key == "page[number]" || key == "page[size]" {
			n, err := strconv.ParseInt(v, 10, 64)
			if err != nil || n < 1 {
				return q, fmt.Errorf("invalid %s", key)
			}
			if key == "page[number]" {
				q.Number = n
			} else {
				q.Size = n
			}
			continue
		}
		p, ok := fields[key]
		if !ok {
			return q, fmt.Errorf("unknown query field %s", key)
		}
		*p = v
	}
	if q.Size != 10 && q.Size != 25 && q.Size != 50 && q.Size != 100 {
		return q, errors.New("page[size] must be 10, 25, 50 or 100")
	}
	if q.Number-1 > math.MaxInt64/q.Size {
		return q, errors.New("page offset is too large")
	}
	if q.Namespace != "" && !regexp.MustCompile(`^[a-z0-9][a-z0-9-]{2,39}$`).MatchString(q.Namespace) {
		return q, errors.New("namespace must be a valid backtest series name")
	}
	if len(q.Search) > 200 || len(q.Namespace) > 200 {
		return q, errors.New("search or namespace is too long")
	}
	allowed := func(v string, choices string) bool { return v == "" || strings.Contains("|"+choices+"|", "|"+v+"|") }
	for _, test := range []struct{ value, choices string }{{q.Source, "threads|tiktok|facebook|news|youtube"}, {q.Domain, "NEWS|DRAMA|ECONOMY|TECH|ENTERTAINMENT|SPORTS|LIFESTYLE|OTHER|UNCLASSIFIED"}, {q.Tab, "ALL|CONFIRMED|UNCONFIRMED|HIDDEN"}, {q.Activity, "ACTIVE|DORMANT|ARCHIVED|ALL"}, {q.Risk, "LOW|MEDIUM|HIGH|NONE"}, {q.Sentiment, "POSITIVE|NEUTRAL|NEGATIVE|NONE"}, {q.Label, "CONFIRMED|FALSE_ALARM|NONE"}, {q.Status, "EMERGING|RISING|FALLING|ENDED|DISMISSED|ALL|NONE|USER_DISMISSED"}} {
		if !allowed(test.value, test.choices) {
			return q, errors.New("unsupported filter value")
		}
	}
	sorts := "score|posts|growth|started|updated|name"
	if collection == "topics" {
		sorts = "size|recent|name"
	}
	if !allowed(q.Sort, sorts) {
		return q, errors.New("unsupported sort")
	}
	for _, v := range []string{q.From, q.To} {
		if v != "" {
			if _, err := time.Parse("2006-01-02", v); err != nil {
				return q, errors.New("invalid calendar date")
			}
		}
	}
	if q.From != "" && q.To != "" && q.From > q.To {
		return q, errors.New("from must not follow to")
	}
	return q, nil
}

// stage builds a single aggregation stage without changing its payload.
func stage(name string, value any) bson.D { return bson.D{{Key: name, Value: value}} }

// fallback creates a MongoDB null-coalescing expression.
func fallback(values ...any) bson.M { return bson.M{"$ifNull": values} }

// openTrendStatuses are the statuses of a trend that is still going on.
var openTrendStatuses = bson.A{"EMERGING", "RISING", "FALLING"}

// topicListFields are the topic fields the lists show, filter or search.
var topicListFields = bson.M{"name": 1, "name_override": 1, "subject": 1, "matter": 1, "domain": 1, "domain_override": 1, "confirmed": 1,
	"archived_model": 1, "analysis.summary": 1, "analysis.sentiment": 1, "analysis.risk": 1, "hidden": 1, "removed.reason": 1, "size": 1, "sources": 1,
	"last_seen_at": 1, "last_run_id": 1, "lifecycle_status": 1, "engagement.views_total": 1, "engagement.interactions_total": 1}

// topicStages reads topics with the status of their open trend and applies the filters only topics have.
func topicStages(q ListQuery, scope any) mongo.Pipeline {
	pipe := mongo.Pipeline{
		stage("$project", topicListFields),
		stage("$lookup", bson.M{"from": "trends", "localField": "_id", "foreignField": "topic_id", "pipeline": mongo.Pipeline{
			stage("$match", bson.M{"namespace": scope, "status": bson.M{"$in": openTrendStatuses}}),
			stage("$sort", bson.D{{Key: "started_at", Value: -1}, {Key: "_id", Value: 1}}), stage("$limit", 1),
			stage("$project", bson.M{"status": 1, "posts_24h": 1})}, "as": "open"}),
		stage("$set", bson.M{"open": bson.M{"$arrayElemAt": bson.A{"$open", 0}}}),
		stage("$set", bson.M{"topic": "$$ROOT", "status": "$open.status", "updated": "$last_seen_at",
			"tab": bson.M{"$cond": bson.A{bson.M{"$ne": bson.A{fallback("$hidden", nil), nil}}, "HIDDEN",
				bson.M{"$cond": bson.A{bson.M{"$eq": bson.A{"$confirmed", true}}, "CONFIRMED", "UNCONFIRMED"}}}}}),
	}
	if q.Activity != "ALL" {
		activity := q.Activity
		if activity == "" {
			activity = "ACTIVE"
		}
		pipe = append(pipe, stage("$match", bson.M{"$expr": bson.M{"$eq": bson.A{fallback("$lifecycle_status", "ACTIVE"), activity}}}))
	}
	switch q.Status {
	case "", "ALL":
	case "NONE":
		pipe = append(pipe, stage("$match", bson.M{"open": nil}))
	default:
		pipe = append(pipe, stage("$match", bson.M{"open.status": q.Status}))
	}
	return pipe
}

// trendStages reads trends with their topic and applies the filters only trends have.
func trendStages(q ListQuery, scope any) (mongo.Pipeline, error) {
	filter := bson.M{}
	switch q.Status {
	case "":
		filter["status"] = bson.M{"$in": openTrendStatuses}
	case "USER_DISMISSED":
		filter["dismissed_by"] = "USER"
	case "ALL":
	default:
		filter["status"] = q.Status
	}
	if q.Label == "NONE" {
		filter["label.value"] = nil
	} else if q.Label != "" {
		filter["label.value"] = q.Label
	}
	// A trend matches a date range when it was open on any day of it.
	for _, bound := range []struct {
		value string
		to    bool
	}{{q.From, false}, {q.To, true}} {
		if bound.value == "" {
			continue
		}
		at, err := time.ParseInLocation("2006-01-02", bound.value, time.FixedZone("ICT", 7*3600))
		if err != nil {
			return nil, err
		}
		if bound.to {
			filter["started_at"] = bson.M{"$lt": at.AddDate(0, 0, 1)}
		} else {
			filter["$or"] = bson.A{bson.M{"ended_at": nil}, bson.M{"ended_at": bson.M{"$gte": at}}}
		}
	}
	return mongo.Pipeline{
		stage("$match", filter),
		stage("$lookup", bson.M{"from": "topics", "localField": "topic_id", "foreignField": "_id",
			"pipeline": mongo.Pipeline{stage("$match", bson.M{"namespace": scope}), stage("$project", topicListFields)}, "as": "topic"}),
		stage("$set", bson.M{"topic": bson.M{"$arrayElemAt": bson.A{"$topic", 0}}, "tab": "ALL",
			"updated": fallback("$observed_at", "$updated_at"),
			// Relative change against the day before; a day without posts counts as one so the ratio stays finite.
			"growth": bson.M{"$divide": bson.A{fallback("$posts_24h", 0), bson.M{"$max": bson.A{fallback("$previous_posts_24h", 0), 1}}}}}),
	}, nil
}

// trendPeaks reads the largest value of each ranked part among the open trends of a namespace. Filters do not apply: a
// trend keeps its score whatever the list shows.
func (r *Repository) trendPeaks(ctx context.Context, scope any) (ranking.Peaks, error) {
	cursor, err := r.trends.Aggregate(ctx, mongo.Pipeline{
		stage("$match", bson.M{"namespace": scope, "status": bson.M{"$in": openTrendStatuses}}),
		stage("$lookup", bson.M{"from": "topics", "localField": "topic_id", "foreignField": "_id",
			"pipeline": mongo.Pipeline{stage("$project", bson.M{"size": 1, "engagement.interactions_total": 1})}, "as": "topic"}),
		stage("$set", bson.M{"topic": bson.M{"$arrayElemAt": bson.A{"$topic", 0}}}),
		stage("$group", bson.M{"_id": nil, "recent": bson.M{"$max": "$posts_24h"}, "posts": bson.M{"$max": "$topic.size"},
			"interactions": bson.M{"$max": "$topic.engagement.interactions_total"}}),
	})
	if err != nil {
		return ranking.Peaks{}, classify(ctx, "read trend peaks", err)
	}
	var rows []struct {
		Recent       int64 `bson:"recent"`
		Posts        int64 `bson:"posts"`
		Interactions int64 `bson:"interactions"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return ranking.Peaks{}, classify(ctx, "decode trend peaks", err)
	}
	if len(rows) == 0 {
		return ranking.Peaks{}, nil
	}
	return ranking.Peaks{Recent: rows[0].Recent, Posts: rows[0].Posts, Interactions: rows[0].Interactions}, nil
}

// scoreExpression is ranking.Score in the database's language, so pages can be sorted by it; a test keeps both equal.
func scoreExpression(peaks ranking.Peaks) bson.M {
	part := func(field string, peak int64) bson.M {
		return bson.M{"$divide": bson.A{bson.M{"$ln": bson.M{"$add": bson.A{1, bson.M{"$max": bson.A{fallback(field, 0), 0}}}}}, ranking.Scale(peak)}}
	}
	interactions := "$topic.engagement.interactions_total"
	measured := bson.M{"$ne": bson.A{fallback(interactions, nil), nil}}
	total := bson.M{"$add": bson.A{
		bson.M{"$multiply": bson.A{ranking.RecentWeight, part("$posts_24h", peaks.Recent)}},
		bson.M{"$multiply": bson.A{ranking.PostsWeight, part("$topic.size", peaks.Posts)}},
		bson.M{"$multiply": bson.A{ranking.InteractionsWeight, part(interactions, peaks.Interactions)}},
	}}
	weight := bson.M{"$cond": bson.A{measured, ranking.RecentWeight + ranking.PostsWeight + ranking.InteractionsWeight, ranking.RecentWeight + ranking.PostsWeight}}
	return bson.M{"$cond": bson.A{bson.M{"$in": bson.A{"$status", openTrendStatuses}},
		bson.M{"$round": bson.A{bson.M{"$multiply": bson.A{ranking.MaxScore, bson.M{"$divide": bson.A{total, weight}}}}, 1}}, nil}}
}

// List executes filters, sorting, counts and page selection in MongoDB, then decorates only that page.
func (r *Repository) List(ctx context.Context, collection string, q ListQuery) (ListResult, error) {
	scope := namespaceScope(q.Namespace)
	pipe := mongo.Pipeline{stage("$match", bson.M{"namespace": scope})}
	source, sources := r.topics, "$sources"
	sort := bson.D{{Key: "size", Value: -1}, {Key: "display_name", Value: 1}, {Key: "_id", Value: 1}}
	if collection == "trends" {
		stages, err := trendStages(q, scope)
		if err != nil {
			return ListResult{}, err
		}
		peaks, err := r.trendPeaks(ctx, scope)
		if err != nil {
			return ListResult{}, err
		}
		pipe = append(append(pipe, stages...), stage("$set", bson.M{"score": scoreExpression(peaks)}))
		source, sources = r.trends, "$sources_24h"
		sort = bson.D{{Key: "score", Value: -1}, {Key: "posts_24h", Value: -1}, {Key: "updated", Value: -1}, {Key: "_id", Value: 1}}
	} else {
		pipe = append(pipe, topicStages(q, scope)...)
	}
	pipe = append(pipe, stage("$set", bson.M{
		"display_name": fallback("$topic.name_override", "$topic.name", ""), "domain": fallback("$topic.domain_override.value", "$topic.domain", nil),
		"sentiment": "$topic.analysis.sentiment", "risk": "$topic.analysis.risk", "sources": fallback(sources, bson.M{}),
	}))
	for _, filter := range []struct{ field, value, missing string }{
		{"domain", q.Domain, "UNCLASSIFIED"}, {"sentiment", q.Sentiment, "NONE"}, {"risk", q.Risk, "NONE"},
	} {
		switch filter.value {
		case "":
		case filter.missing:
			pipe = append(pipe, stage("$match", bson.M{filter.field: nil}))
		default:
			pipe = append(pipe, stage("$match", bson.M{filter.field: filter.value}))
		}
	}
	if q.Source != "" {
		pipe = append(pipe, stage("$match", bson.M{"sources." + q.Source: bson.M{"$gt": 0}}))
	}
	if q.Search != "" {
		pattern, matches := bson.M{"$regex": regexp.QuoteMeta(strings.ToLower(q.Search)), "$options": "i"}, bson.A{}
		for _, field := range []string{"display_name", "topic.name", "topic.subject", "topic.matter", "topic.analysis.summary"} {
			matches = append(matches, bson.M{field: pattern})
		}
		pipe = append(pipe, stage("$match", bson.M{"$or": matches}))
	}
	match := bson.M{}
	if collection == "topics" {
		switch q.Tab {
		case "", "ALL":
			match["tab"] = bson.M{"$ne": "HIDDEN"}
		default:
			match["tab"] = q.Tab
		}
	}
	switch q.Sort {
	case "name":
		sort = bson.D{{Key: "display_name", Value: 1}, {Key: "_id", Value: 1}}
	case "recent", "updated":
		sort = bson.D{{Key: "updated", Value: -1}, {Key: "size", Value: -1}, {Key: "_id", Value: 1}}
	case "posts":
		sort = bson.D{{Key: "posts_24h", Value: -1}, {Key: "updated", Value: -1}, {Key: "_id", Value: 1}}
	case "growth":
		sort = bson.D{{Key: "growth", Value: -1}, {Key: "posts_24h", Value: -1}, {Key: "_id", Value: 1}}
	case "started":
		sort = bson.D{{Key: "started_at", Value: -1}, {Key: "_id", Value: 1}}
	}
	row := bson.M{"_id": 0, "id": "$_id", "name": "$display_name", "domain": 1, "sentiment": 1, "risk": 1, "size": "$topic.size", "sources": 1,
		"status": 1, "updated": 1, "engagement": "$topic.engagement"}
	if collection == "topics" {
		row["posts_24h"], row["open_trend_id"], row["hidden"], row["confirmed"] = "$open.posts_24h", "$open._id", 1, bson.M{"$eq": bson.A{"$confirmed", true}}
		row["removed"] = "$removed.reason"
		row["archived"] = bson.M{"$eq": bson.A{"$archived_model", true}}
		row["last_run_id"] = "$topic.last_run_id"
		row["has_analysis"] = bson.M{"$ne": bson.A{fallback("$topic.analysis", nil), nil}}
	} else {
		for _, field := range []string{"topic_id", "score", "posts_24h", "previous_posts_24h", "channels_24h", "peak_posts", "started_at", "ended_at", "end_reason", "label"} {
			row[field] = 1
		}
	}
	pipe = append(pipe, stage("$facet", bson.M{
		"rows":  mongo.Pipeline{stage("$match", match), stage("$sort", sort), stage("$skip", (q.Number-1)*q.Size), stage("$limit", q.Size), stage("$project", row)},
		"count": mongo.Pipeline{stage("$match", match), stage("$count", "n")},
		"tabs":  mongo.Pipeline{stage("$group", bson.M{"_id": "$tab", "n": bson.M{"$sum": 1}})},
	}))
	cursor, err := source.Aggregate(ctx, pipe, options.Aggregate().SetCollation(&options.Collation{Locale: "vi", Strength: 2}))
	if err != nil {
		return ListResult{}, classify(ctx, "list analytics", err)
	}
	var facets []struct {
		Rows  []ListItem `bson:"rows"`
		Count []struct {
			N int64 `bson:"n"`
		} `bson:"count"`
		Tabs []struct {
			ID string `bson:"_id"`
			N  int64  `bson:"n"`
		} `bson:"tabs"`
	}
	if err := cursor.All(ctx, &facets); err != nil {
		return ListResult{}, classify(ctx, "decode analytics page", err)
	}
	result := ListResult{Items: []ListItem{}, Page: httpserver.PageMeta{Number: q.Number, Size: q.Size}, Counts: map[string]int64{}}
	if collection == "topics" {
		result.Counts = map[string]int64{"ALL": 0, "CONFIRMED": 0, "UNCONFIRMED": 0, "HIDDEN": 0}
	}
	if len(facets) > 0 {
		result.Items = orEmpty(facets[0].Rows)
		if len(facets[0].Count) > 0 {
			result.Page.TotalItems = facets[0].Count[0].N
		}
		for _, tab := range facets[0].Tabs {
			result.Counts[tab.ID] = tab.N
		}
	}
	if collection == "topics" {
		result.Counts["ALL"] = result.Counts["CONFIRMED"] + result.Counts["UNCONFIRMED"]
	}
	result.Page.TotalPages = totalPages(result.Page.TotalItems, q.Size)
	if collection == "topics" && scope == nil && len(result.Items) > 0 {
		if latestRunID := r.latestCompletedLiveRunID(ctx); latestRunID != "" {
			for i := range result.Items {
				item := &result.Items[i]
				if item.HasAnalysis != nil && !*item.HasAnalysis && item.LastRunID != "" && item.LastRunID != latestRunID {
					item.StaleUnanalyzed = true
				}
			}
		}
	}
	if collection == "topics" && !q.NoSparkline && len(result.Items) > 0 {
		return result, r.decorateTopics(ctx, result.Items)
	}
	return result, nil
}

// latestCompletedLiveRunID returns the newest live completed run ID, or empty when unavailable.
func (r *Repository) latestCompletedLiveRunID(ctx context.Context) string {
	var doc struct {
		ID string `bson:"_id"`
	}
	opts := options.FindOne().SetSort(bson.D{{Key: "finished_at", Value: -1}, {Key: "_id", Value: -1}}).SetProjection(bson.M{"_id": 1})
	err := r.topics.Database().Collection("pipeline_runs").FindOne(ctx, bson.M{
		"status":    "COMPLETED",
		"namespace": bson.M{"$in": bson.A{nil, ""}},
	}, opts).Decode(&doc)
	if err != nil {
		return ""
	}
	return doc.ID
}

// decorateTopics adds the daily sparkline and the latest 24-hour count to one page of topics.
func (r *Repository) decorateTopics(ctx context.Context, items []ListItem) error {
	ids := make([]string, 0, len(items))
	for _, item := range items {
		ids = append(ids, item.ID)
	}
	daily, err := r.dailyCounts(ctx, ids)
	if err != nil {
		return err
	}
	latest, err := r.latestObservations(ctx, ids, 1)
	if err != nil {
		return err
	}
	byTopic := make(map[string]storedObservation, len(latest))
	for _, row := range latest {
		byTopic[row.TopicID] = row
	}
	for i := range items {
		for _, day := range daily[items[i].ID] {
			var posts int64
			for _, count := range day.Counts {
				posts += count
			}
			items[i].Sparkline = append(items[i].Sparkline, posts)
		}
		if row, ok := byTopic[items[i].ID]; ok {
			items[i].Posts24h, items[i].PreviousPosts24h, items[i].Channels24h = &row.Posts24h, &row.PreviousPosts24h, &row.Channels24h
		}
	}
	return nil
}

// Detail reads one topic with its trends and the posts shown on its page.
func (r *Repository) Detail(ctx context.Context, collection, id, namespace string) (Snapshot, error) {
	scope := namespaceScope(namespace)
	topicID := id
	if collection == "trends" {
		var trend struct {
			TopicID string `bson:"topic_id"`
		}
		err := r.trends.FindOne(ctx, bson.M{"_id": id, "namespace": scope}, options.FindOne().SetProjection(bson.M{"topic_id": 1})).Decode(&trend)
		if errors.Is(err, mongo.ErrNoDocuments) {
			return Snapshot{}, ErrTopicNotFound
		}
		if err != nil {
			return Snapshot{}, classify(ctx, "find trend detail", err)
		}
		topicID = trend.TopicID
	}
	requested := ""
	if collection == "trends" {
		requested = id
	}
	return r.snapshot(ctx, namespace, topicID, requested)
}

// ListHidden carries only the review tooltip fields shown on a hidden row.
type ListHidden struct {
	Reason string `bson:"reason" json:"reason"`
	Note   string `bson:"note" json:"note"`
}

// ListLabel carries the human review badge shown on a trend row.
type ListLabel struct {
	Value string `bson:"value" json:"value"`
	Note  string `bson:"note" json:"note"`
}

// ListEngagement contains list totals, excluding top document IDs and per-source detail.
type ListEngagement struct {
	Views        *int64 `bson:"views_total" json:"views_total"`
	Interactions *int64 `bson:"interactions_total" json:"interactions_total"`
}
