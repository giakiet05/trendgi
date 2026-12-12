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

// ListItem contains only list-visible fields, never evidence, story, analysis history or full detail objects.
type ListItem struct {
	ID          string           `bson:"id" json:"id"`
	TopicID     string           `bson:"topic_id" json:"topic_id,omitempty"`
	Name        string           `bson:"name" json:"name"`
	Category    string           `bson:"category" json:"category,omitempty"`
	Domain      *string          `bson:"domain" json:"domain"`
	Size        *int64           `bson:"size" json:"size"`
	Items24h    *int64           `bson:"items_24h" json:"items_24h,omitempty"`
	Sources     map[string]int64 `bson:"sources" json:"sources"`
	Keywords    []Keyword        `bson:"keywords" json:"keywords,omitempty"`
	Quality     *string          `bson:"quality" json:"quality"`
	Flagged     *bool            `bson:"flagged" json:"flagged"`
	NoiseReason *string          `bson:"noise_reason" json:"noise_reason"`
	Hidden      *ListHidden      `bson:"hidden" json:"hidden,omitempty"`
	Reviewed    bool             `bson:"reviewed" json:"reviewed"`
	Status      string           `bson:"status" json:"status,omitempty"`
	OpenTrendID string           `bson:"open_trend_id" json:"open_trend_id,omitempty"`
	Wave        int64            `bson:"wave" json:"wave,omitempty"`
	OnStory     *string          `bson:"on_story" json:"on_story"`
	Label       *ListLabel       `bson:"label" json:"label,omitempty"`
	Score       *float64         `bson:"score" json:"score"`
	Engagement  *ListEngagement  `bson:"engagement" json:"engagement,omitempty"`
	Updated     time.Time        `bson:"updated" json:"updated_at"`
	Sparkline   []int64          `bson:"-" json:"sparkline,omitempty"`
	LastRunID   string           `bson:"last_run_id" json:"-"`
}

// ListResult keeps the DB-filtered page and tab counts; counts exclude only the selected category tab.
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
	for _, test := range []struct{ value, choices string }{{q.Source, "threads|tiktok|facebook|news|youtube"}, {q.Domain, "NEWS|DRAMA|ECONOMY|TECH|ENTERTAINMENT|SPORTS|LIFESTYLE|OTHER|UNCLASSIFIED"}, {q.Tab, "EVENT|GENERAL|NOISE|UNANALYZED|HIDDEN"}, {q.Activity, "ACTIVE|DORMANT|ARCHIVED|ALL"}, {q.Risk, "LOW|MEDIUM|HIGH|NONE"}, {q.Sentiment, "POSITIVE|NEUTRAL|NEGATIVE|NONE"}, {q.Label, "CONFIRMED|FALSE_ALARM|NONE"}, {q.Status, "CANDIDATE|RISING|STABLE|FALLING|ENDED|DISMISSED|ARCHIVED|ALL|NONE|USER_DISMISSED"}} {
		if !allowed(test.value, test.choices) {
			return q, errors.New("unsupported filter value")
		}
	}
	sorts := "score|updated|name|surprise"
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

// lookupLatest limits joined observations at the DB boundary; only fields needed for list sorting are read.
func lookupLatest(field string) mongo.Pipeline {
	return mongo.Pipeline{stage("$match", bson.M{"$expr": bson.M{"$eq": bson.A{"$" + field, "$$subject"}}}), stage("$sort", bson.D{{Key: "observed_at", Value: -1}, {Key: "_id", Value: -1}}), stage("$limit", 1), stage("$project", bson.M{"observed_at": 1, "items": 1, "sources": 1, "score": 1, "detection.z": 1})}
}

// List executes filters, sorting, counts and page selection in MongoDB, then decorates only that page.
func (r *Repository) List(ctx context.Context, collection string, q ListQuery) (ListResult, error) {
	var scope any
	if q.Namespace != "" {
		scope = q.Namespace
	}
	pipe := mongo.Pipeline{stage("$match", bson.M{"namespace": scope})}
	projection := bson.M{"name": 1, "name_override": 1, "analysis.name": 1, "analysis.summary": 1, "analysis.scope": 1, "analysis.domain": 1, "analysis.coherence": 1, "analysis.flagged": 1, "category_override": 1, "domain_override": 1, "hidden": 1, "size": 1, "sources": 1, "keywords": 1, "last_seen_at": 1, "lifecycle_status": 1, "last_run_id": 1}
	col := r.topics
	if collection == "topics" {
		pipe = append(pipe, stage("$project", projection), stage("$lookup", bson.M{"from": "trends", "let": bson.M{"subject": "$_id"}, "pipeline": mongo.Pipeline{stage("$match", bson.M{"namespace": scope, "status": bson.M{"$in": bson.A{"CANDIDATE", "RISING", "STABLE", "FALLING", "PEAKED"}}, "$expr": bson.M{"$eq": bson.A{"$topic_id", "$$subject"}}}), stage("$sort", bson.D{{Key: "updated_at", Value: -1}, {Key: "_id", Value: 1}}), stage("$limit", 1), stage("$project", bson.M{"status": normalizedListStatus("$status")})}, "as": "open"}), stage("$set", bson.M{"open": bson.M{"$arrayElemAt": bson.A{"$open", 0}}}))
		noise := bson.M{"$or": bson.A{
			bson.M{"$eq": bson.A{"$analysis.flagged", true}},
			bson.M{"$in": bson.A{"$analysis.scope", bson.A{"NOISE", "COMMERCIAL", "CHITCHAT"}}},
		}}
		category := fallback("$category_override.value", bson.M{"$cond": bson.A{noise, "NOISE", fallback("$analysis.scope", "UNANALYZED")}})
		pipe = append(pipe, stage("$set", bson.M{
			"display_name": fallback("$name_override", "$analysis.name", "$name"),
			"category":     category,
			"domain":       fallback("$domain_override.value", "$analysis.domain", nil),
			"updated":      "$last_seen_at",
		}))
		if q.Sort == "recent" {
			pipe = append(pipe, stage("$lookup", bson.M{"from": "topic_observations", "let": bson.M{"subject": "$_id"}, "pipeline": lookupLatest("topic_id"), "as": "latest"}), stage("$set", bson.M{"updated": bson.M{"$arrayElemAt": bson.A{"$latest.observed_at", 0}}}))
		}
		if q.Activity != "ALL" {
			activity := q.Activity
			if activity == "" {
				activity = "ACTIVE"
			}
			pipe = append(pipe, stage("$match", bson.M{"$expr": bson.M{"$eq": bson.A{fallback("$lifecycle_status", "ACTIVE"), activity}}}))
		}
		if q.Status != "" {
			if q.Status == "NONE" {
				pipe = append(pipe, stage("$match", bson.M{"open": nil}))
			} else {
				pipe = append(pipe, stage("$match", bson.M{"open.status": q.Status}))
			}
		}
	} else {
		col = r.trends
		pipe = append(pipe, stage("$project", bson.M{"topic_id": 1, "title": 1, "title_override": 1, "analysis.title": 1, "analysis.summary": 1, "analysis.risk": 1, "analysis.sentiment_choice": 1, "analysis.sentiment": 1, "analysis.on_story": 1, "status": 1, "updated_at": 1, "wave": 1, "label": 1, "dismissed_by": 1, "episode.items": 1, "episode.sources": 1, "engagement.views_total": 1, "engagement.interactions_total": 1, "latest_score.score": 1, "dynamics.windows": 1, "dynamics.posts": 1}), stage("$lookup", bson.M{"from": "topics", "let": bson.M{"subject": "$topic_id"}, "pipeline": mongo.Pipeline{stage("$match", bson.M{"namespace": scope, "$expr": bson.M{"$eq": bson.A{"$_id", "$$subject"}}}), stage("$project", projection)}, "as": "topic"}), stage("$set", bson.M{"topic": bson.M{"$arrayElemAt": bson.A{"$topic", 0}}}), stage("$lookup", bson.M{"from": "trend_observations", "let": bson.M{"subject": "$_id"}, "pipeline": lookupLatest("trend_id"), "as": "latest"}), stage("$set", bson.M{"latest": bson.M{"$arrayElemAt": bson.A{"$latest", 0}}}), stage("$set", bson.M{"display_name": fallback("$topic.name_override", "$title_override", "$analysis.title", "$topic.analysis.name", "$title"), "domain": fallback("$topic.domain_override.value", "$topic.analysis.domain", nil), "sources": fallback("$episode.sources", "$latest.sources", bson.M{}), "size": fallback("$episode.items", "$latest.items", nil), "score": fallback("$latest_score.score", "$latest.score", nil), "surprise": "$latest.detection.z", "updated": "$updated_at"}))
		pipe = append(pipe, stage("$set", bson.M{"status": normalizedListStatus("$status")}))
		status := q.Status
		if status == "" {
			pipe = append(pipe, stage("$match", bson.M{"status": bson.M{"$in": bson.A{"CANDIDATE", "RISING", "STABLE", "FALLING"}}}))
		} else if status == "USER_DISMISSED" {
			pipe = append(pipe, stage("$match", bson.M{"dismissed_by": "USER"}))
		} else if status != "ALL" {
			pipe = append(pipe, stage("$match", bson.M{"status": status}))
		}
		for _, f := range []struct{ field, value string }{{"analysis.risk", q.Risk}, {"label.value", q.Label}} {
			if f.value != "" {
				if f.value == "NONE" {
					field := f.field
					if field == "analysis.risk" {
						field = "analysis"
					}
					pipe = append(pipe, stage("$match", bson.M{field: nil}))
				} else {
					pipe = append(pipe, stage("$match", bson.M{f.field: f.value}))
				}
			}
		}
		if q.Sentiment != "" {
			if q.Sentiment == "NONE" {
				pipe = append(pipe, stage("$match", bson.M{"analysis": nil}))
			} else {
				choice := bson.M{"$switch": bson.M{"branches": bson.A{bson.M{"case": bson.M{"$gte": bson.A{"$analysis.sentiment.positive", bson.M{"$max": bson.A{"$analysis.sentiment.neutral", "$analysis.sentiment.negative"}}}}, "then": "POSITIVE"}, bson.M{"case": bson.M{"$gte": bson.A{"$analysis.sentiment.neutral", "$analysis.sentiment.negative"}}, "then": "NEUTRAL"}}, "default": "NEGATIVE"}}
				pipe = append(pipe, stage("$match", bson.M{"analysis.sentiment": bson.M{"$ne": nil}, "$expr": bson.M{"$eq": bson.A{fallback("$analysis.sentiment_choice", choice), q.Sentiment}}}))
			}
		}
		for _, f := range []struct{ value, op string }{{q.From, "$gte"}, {q.To, "$lt"}} {
			if f.value != "" {
				at, err := time.ParseInLocation("2006-01-02", f.value, time.FixedZone("ICT", 7*3600))
				if err != nil {
					return ListResult{}, err
				}
				if f.op == "$lt" {
					at = at.AddDate(0, 0, 1)
				}
				pipe = append(pipe, stage("$match", bson.M{"$expr": bson.M{f.op: bson.A{fallback("$latest.observed_at", "$updated_at"), at}}}))
			}
		}
	}
	var domainCategory any = "$category"
	if collection == "trends" {
		domainCategory = fallback("$topic.category_override.value", bson.M{"$cond": bson.A{bson.M{"$or": bson.A{bson.M{"$eq": bson.A{"$topic.analysis.flagged", true}}, bson.M{"$in": bson.A{"$topic.analysis.scope", bson.A{"NOISE", "COMMERCIAL", "CHITCHAT"}}}}}, "NOISE", "$topic.analysis.scope"}})
	}
	pipe = append(pipe, stage("$set", bson.M{"domain": bson.M{"$cond": bson.A{bson.M{"$eq": bson.A{domainCategory, "NOISE"}}, nil, "$domain"}}}))
	if q.Domain != "" {
		domain := any(q.Domain)
		if q.Domain == "UNCLASSIFIED" {
			domain = nil
		}
		pipe = append(pipe, stage("$match", bson.M{"domain": domain}))
	}
	if q.Source != "" {
		pipe = append(pipe, stage("$match", bson.M{"sources." + q.Source: bson.M{"$gt": 0}}))
	}
	if q.Search != "" {
		pattern := bson.M{"$regex": regexp.QuoteMeta(strings.ToLower(q.Search)), "$options": "i"}
		fields := []string{"display_name", "name", "analysis.name", "analysis.summary", "keywords.term"}
		if collection == "trends" {
			fields = []string{"display_name", "title", "analysis.summary"}
		}
		or := bson.A{}
		for _, field := range fields {
			or = append(or, bson.M{field: pattern})
		}
		pipe = append(pipe, stage("$match", bson.M{"$or": or}))
	}
	match := bson.M{}
	if collection == "topics" {
		tab := q.Tab
		if tab == "" {
			tab = "EVENT"
		}
		if tab == "HIDDEN" {
			match["hidden"] = bson.M{"$ne": nil}
		} else if tab != "ALL" {
			match["hidden"] = nil
			match["category"] = tab
		}
	}
	sort := bson.D{{Key: "size", Value: -1}, {Key: "display_name", Value: 1}, {Key: "_id", Value: 1}}
	if collection == "trends" {
		sort = bson.D{{Key: "score", Value: -1}, {Key: "updated", Value: -1}, {Key: "_id", Value: 1}}
	}
	switch q.Sort {
	case "name":
		sort = bson.D{{Key: "display_name", Value: 1}, {Key: "_id", Value: 1}}
	case "recent", "updated":
		sort = bson.D{{Key: "updated", Value: -1}, {Key: "size", Value: -1}, {Key: "_id", Value: 1}}
	case "surprise":
		sort = bson.D{{Key: "surprise", Value: -1}, {Key: "_id", Value: 1}}
	}
	out := bson.M{"_id": 0, "id": "$_id", "name": "$display_name", "size": "$size", "sources": fallback("$sources", bson.M{}), "domain": "$domain", "updated": "$updated"}
	if collection == "topics" {
		for k, v := range (bson.M{"category": "$category", "keywords": bson.M{"$slice": bson.A{fallback("$keywords", bson.A{}), 4}}, "quality": "$analysis.coherence", "flagged": "$analysis.flagged", "noise_reason": "$analysis.scope", "hidden": "$hidden", "reviewed": bson.M{"$ne": bson.A{fallback("$category_override", nil), nil}}, "status": "$open.status", "open_trend_id": "$open._id", "last_run_id": "$last_run_id"}) {
			out[k] = v
		}
	} else {
		items24hExpr := bson.M{"$cond": bson.A{
			bson.M{"$gt": bson.A{bson.M{"$size": bson.M{"$ifNull": bson.A{"$dynamics.windows", bson.A{}}}}, 0}},
			bson.M{"$sum": bson.M{"$map": bson.M{
				"input": bson.M{"$slice": bson.A{bson.M{"$ifNull": bson.A{"$dynamics.windows", bson.A{}}}, -4}},
				"as":    "w",
				"in":    bson.M{"$ifNull": bson.A{"$$w.posts", 0}},
			}}},
			nil,
		}}
		// Align Total posts with publication/service.go so cumulative size never falls below dynamics or 24h posts.
		out["size"] = bson.M{"$max": bson.A{"$size", "$dynamics.posts", items24hExpr}}
		for k, v := range (bson.M{"topic_id": "$topic_id", "status": "$status", "wave": fallback("$wave", 1), "on_story": "$analysis.on_story", "score": "$score", "label": "$label", "engagement": "$engagement", "items_24h": items24hExpr}) {
			out[k] = v
		}
	}
	rows := mongo.Pipeline{stage("$match", match), stage("$sort", sort), stage("$skip", (q.Number-1)*q.Size), stage("$limit", q.Size), stage("$project", out)}
	if collection == "trends" {
		pipe = append(pipe, stage("$set", bson.M{"category": "ALL"}))
	}
	pipe = append(pipe, stage("$facet", bson.M{"rows": rows, "count": mongo.Pipeline{stage("$match", match), stage("$count", "n")}, "tabs": mongo.Pipeline{stage("$group", bson.M{"_id": bson.M{"$cond": bson.A{bson.M{"$ne": bson.A{fallback("$hidden", nil), nil}}, "HIDDEN", "$category"}}, "n": bson.M{"$sum": 1}})}}))
	cursor, err := col.Aggregate(ctx, pipe, options.Aggregate().SetCollation(&options.Collation{Locale: "vi", Strength: 2}))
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
	result := ListResult{Items: []ListItem{}, Page: httpserver.PageMeta{Number: q.Number, Size: q.Size}, Counts: map[string]int64{"EVENT": 0, "GENERAL": 0, "NOISE": 0, "UNANALYZED": 0, "HIDDEN": 0}}
	if len(facets) > 0 {
		f := facets[0]
		if f.Rows != nil {
			result.Items = f.Rows
		}
		if len(f.Count) > 0 {
			result.Page.TotalItems = f.Count[0].N
		}
		for _, tab := range f.Tabs {
			result.Counts[tab.ID] = tab.N
		}
	}
	result.Page.TotalPages = result.Page.TotalItems / q.Size
	if result.Page.TotalItems%q.Size != 0 {
		result.Page.TotalPages++
	}
	if collection == "topics" && !q.NoSparkline && len(result.Items) > 0 {
		topics := make([]storedTopic, len(result.Items))
		for i, row := range result.Items {
			topics[i] = storedTopic{ID: row.ID, LastRunID: row.LastRunID}
		}
		daily, err := r.dailyCounts(ctx, topics)
		if err != nil {
			return result, err
		}
		for i := range result.Items {
			for _, day := range daily[result.Items[i].ID] {
				var n int64
				for _, v := range day.Counts {
					n += v
				}
				result.Items[i].Sparkline = append(result.Items[i].Sparkline, n)
			}
		}
	}
	return result, nil
}

// Detail reads one topic and its bounded related episodes, including only their requested evidence.
func (r *Repository) Detail(ctx context.Context, collection, id, namespace string) (Snapshot, error) {
	var scope any
	if namespace != "" {
		scope = namespace
	}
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

// normalizedListStatus preserves the legacy PEAKED-to-STABLE mapping before filters and pagination.
func normalizedListStatus(field string) bson.M {
	return bson.M{"$cond": bson.A{bson.M{"$eq": bson.A{field, "PEAKED"}}, "STABLE", field}}
}
