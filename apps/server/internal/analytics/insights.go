package analytics

import (
	"context"
	"encoding/json"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/apicache"
	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Insights is an aggregate read model; global counts are independent of paginated list results.
type Insights struct {
	Counts      map[string]int64  `json:"counts"`
	Posts       int64             `json:"posts"`
	Trends      int64             `json:"trends"`
	Rising      int64             `json:"rising"`
	Sources     map[string]int64  `json:"sources"`
	Daily       []DailyCount      `json:"daily"`
	Topics      []ListItem        `json:"topics"`
	Leaderboard []ListItem        `json:"leaderboard"`
	Highlight   *InsightHighlight `json:"highlight"`
	UpdatedAt   *time.Time        `json:"updated_at"`
}

// Insights aggregates namespace-wide statistics and reads only the small rankings displayed on screen.
func (r *Repository) Insights(ctx context.Context, namespace string) (Insights, error) {
	result := Insights{Counts: map[string]int64{"ACTIVE": 0, "DORMANT": 0, "ARCHIVED": 0}, Sources: map[string]int64{}, Daily: []DailyCount{}, Topics: []ListItem{}, Leaderboard: []ListItem{}}
	var scope any
	if namespace != "" {
		scope = namespace
	}
	cursor, err := r.topics.Aggregate(ctx, mongo.Pipeline{
		stage("$match", bson.M{"namespace": scope}),
		stage("$facet", bson.M{
			"counts":  mongo.Pipeline{stage("$group", bson.M{"_id": fallback("$lifecycle_status", "ACTIVE"), "n": bson.M{"$sum": 1}, "posts": bson.M{"$sum": "$size"}, "updated": bson.M{"$max": "$last_seen_at"}})},
			"sources": mongo.Pipeline{stage("$project", bson.M{"rows": bson.M{"$objectToArray": fallback("$sources", bson.M{})}}), stage("$unwind", "$rows"), stage("$group", bson.M{"_id": "$rows.k", "n": bson.M{"$sum": "$rows.v"}})},
		})})
	if err != nil {
		return result, classify(ctx, "aggregate insights counts", err)
	}
	var facets []struct {
		Counts []struct {
			ID      string    `bson:"_id"`
			N       int64     `bson:"n"`
			Posts   int64     `bson:"posts"`
			Updated time.Time `bson:"updated"`
		} `bson:"counts"`
		Sources []struct {
			ID string `bson:"_id"`
			N  int64  `bson:"n"`
		} `bson:"sources"`
	}
	if err := cursor.All(ctx, &facets); err != nil {
		return result, classify(ctx, "decode insights counts", err)
	}
	if len(facets) > 0 {
		for _, row := range facets[0].Counts {
			result.Counts[row.ID] = row.N
			result.Posts += row.Posts
			if !row.Updated.IsZero() && (result.UpdatedAt == nil || row.Updated.After(*result.UpdatedAt)) {
				at := row.Updated
				result.UpdatedAt = &at
			}
		}
		for _, row := range facets[0].Sources {
			result.Sources[row.ID] = row.N
		}
	}
	cursor, err = r.trends.Aggregate(ctx, mongo.Pipeline{stage("$match", bson.M{"namespace": scope}), stage("$group", bson.M{"_id": "$status", "n": bson.M{"$sum": 1}})})
	if err != nil {
		return result, classify(ctx, "aggregate insights trends", err)
	}
	var trendCounts []struct {
		ID string `bson:"_id"`
		N  int64  `bson:"n"`
	}
	if err := cursor.All(ctx, &trendCounts); err != nil {
		return result, classify(ctx, "decode insights trends", err)
	}
	for _, row := range trendCounts {
		result.Trends += row.N
		if row.ID == "RISING" {
			result.Rising = row.N
		}
	}
	topics, err := r.List(ctx, "topics", ListQuery{Namespace: namespace, Number: 1, Size: 6, Tab: "ALL", Activity: "ACTIVE", NoSparkline: true})
	if err != nil {
		return result, err
	}
	result.Topics = topics.Items
	trends, err := r.List(ctx, "trends", ListQuery{Namespace: namespace, Number: 1, Size: 8, NoSparkline: true})
	if err != nil {
		return result, err
	}
	result.Leaderboard = trends.Items
	rising, err := r.List(ctx, "trends", ListQuery{Namespace: namespace, Number: 1, Size: 1, Status: "RISING", NoSparkline: true})
	if err != nil {
		return result, err
	}
	if len(rising.Items) > 0 {
		row := rising.Items[0]
		var content struct {
			Analysis struct {
				Summary *string `bson:"summary"`
			} `bson:"analysis"`
		}
		if err := r.trends.FindOne(ctx, bson.M{"_id": row.ID, "namespace": scope}, options.FindOne().SetProjection(bson.M{"analysis.summary": 1})).Decode(&content); err != nil {
			return result, classify(ctx, "read rising highlight", err)
		}
		var observations []storedTrendObservation
		if err := r.latestPerSubject(ctx, r.trendObservations, "trend_id", []string{row.ID}, &observations); err != nil {
			return result, err
		}
		highlight := &InsightHighlight{Row: row, Summary: content.Analysis.Summary, Activity: []HighlightPoint{}}
		for _, o := range observations {
			highlight.Activity = append(highlight.Activity, HighlightPoint{At: format(o.ObservedAt), Items: o.Items})
		}
		result.Highlight = highlight
	}

	// Match each assignment against its topic's own latest run before grouping; historical runs never double-count.
	cursor, err = r.topics.Aggregate(ctx, mongo.Pipeline{
		stage("$match", bson.M{"namespace": scope, "last_run_id": bson.M{"$type": "string"}}),
		stage("$project", bson.M{"last_run_id": 1}),
		stage("$lookup", bson.M{"from": "topic_assignments", "let": bson.M{"topic": "$_id", "run": "$last_run_id"}, "pipeline": mongo.Pipeline{
			stage("$match", bson.M{"published_at": bson.M{"$type": "date"}, "$expr": bson.M{"$and": bson.A{bson.M{"$eq": bson.A{"$topic_id", "$$topic"}}, bson.M{"$eq": bson.A{"$run_id", "$$run"}}}}}),
			stage("$group", bson.M{"_id": bson.M{"source": "$source", "day": bson.M{"$dateToString": bson.M{"date": "$published_at", "format": "%Y-%m-%d", "timezone": displayTimezone}}}, "n": bson.M{"$sum": 1}})}, "as": "days"}),
		stage("$unwind", "$days"), stage("$group", bson.M{"_id": "$days._id", "n": bson.M{"$sum": "$days.n"}}), stage("$sort", bson.D{{Key: "_id.day", Value: 1}}),
	})
	if err != nil {
		return result, classify(ctx, "aggregate insights days", err)
	}
	var rows []struct {
		Key struct {
			Source string `bson:"source"`
			Day    string `bson:"day"`
		} `bson:"_id"`
		N int64 `bson:"n"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return result, classify(ctx, "decode insights days", err)
	}
	for _, row := range rows {
		n := len(result.Daily)
		if n == 0 || result.Daily[n-1].Date != row.Key.Day {
			result.Daily = append(result.Daily, DailyCount{Date: row.Key.Day, Counts: map[string]int64{}})
			n++
		}
		result.Daily[n-1].Counts[row.Key.Source] = row.N
	}
	return result, nil
}

// Insights is cached independently of list/detail and never loads evidence or item histories.
func (s *Service) Insights(ctx context.Context, namespace string) (Insights, error) {
	if s.queries == nil {
		return Insights{}, ErrDatabaseUnavailable
	}
	key, err := json.Marshal(namespace)
	if err != nil {
		return Insights{}, err
	}
	return apicache.Read(ctx, s.cache, "analytics:insights:"+string(key), 30*time.Second, func(c context.Context) (Insights, error) { return s.queries.Insights(c, namespace) })
}

// Insights validates the namespace before reading global summary statistics.
func (h *Handler) Insights(c *gin.Context) {
	for key, values := range c.Request.URL.Query() {
		if key != "namespace" || len(values) != 1 {
			httpserver.WriteError(c, 400, httpserver.ErrorCodeValidationFailed, "Only one namespace parameter is supported.", nil)
			return
		}
	}
	q, err := ParseListQuery(c.Request.URL.Query(), "topics")
	if err != nil {
		httpserver.WriteError(c, 400, httpserver.ErrorCodeValidationFailed, err.Error(), nil)
		return
	}
	if q.Namespace != "" && !h.canReadNamespace(c) {
		httpserver.WriteError(c, 403, httpserver.ErrorCodeDevModeRequired, "Backtest series can only be viewed when backtests are enabled for signed-in users.", nil)
		return
	}
	if h.reads == nil {
		httpserver.WriteError(c, 503, httpserver.ErrorCodeDatabaseUnavailable, "Analytics is unavailable.", nil)
		return
	}
	result, err := h.reads.Insights(c.Request.Context(), q.Namespace)
	if err != nil {
		h.queryError(c, err)
		return
	}
	c.Header("Cache-Control", "no-store")
	httpserver.WriteSuccess(c, 200, result)
}

// HighlightPoint is the small activity series displayed on the rising-trend spotlight.
type HighlightPoint struct {
	At    string `json:"at"`
	Items int64  `json:"items"`
}

// InsightHighlight contains only the summary and activity displayed on the Insights spotlight.
type InsightHighlight struct {
	Row      ListItem         `json:"row"`
	Summary  *string          `json:"summary"`
	Activity []HighlightPoint `json:"activity"`
}
