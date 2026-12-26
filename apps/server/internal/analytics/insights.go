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
)

// Insights is an aggregate read model; global counts are independent of paginated list results.
type Insights struct {
	Counts map[string]int64 `json:"counts"`
	// Posts counts every post placed in a topic; Sources and Daily split the same posts.
	Posts       int64             `json:"posts"`
	Trends      int64             `json:"trends"`
	Emerging    int64             `json:"emerging"`
	Rising      int64             `json:"rising"`
	Sources     map[string]int64  `json:"sources"`
	Sentiment   map[string]int64  `json:"sentiment"`
	Daily       []DailyCount      `json:"daily"`
	Topics      []ListItem        `json:"topics"`
	Leaderboard []ListItem        `json:"leaderboard"`
	Highlight   *InsightHighlight `json:"highlight"`
	UpdatedAt   *time.Time        `json:"updated_at"`
}

// Insights aggregates namespace-wide statistics and reads only the small rankings displayed on screen.
func (r *Repository) Insights(ctx context.Context, namespace string) (Insights, error) {
	result := Insights{Counts: map[string]int64{"ACTIVE": 0, "DORMANT": 0, "ARCHIVED": 0}, Sources: map[string]int64{}, Sentiment: map[string]int64{}, Daily: []DailyCount{}, Topics: []ListItem{}, Leaderboard: []ListItem{}}
	scope := namespaceScope(namespace)
	cursor, err := r.topics.Aggregate(ctx, mongo.Pipeline{
		stage("$match", bson.M{"namespace": scope}),
		stage("$facet", bson.M{
			"counts": mongo.Pipeline{stage("$group", bson.M{"_id": fallback("$lifecycle_status", "ACTIVE"), "n": bson.M{"$sum": 1}, "updated": bson.M{"$max": "$last_seen_at"}})},
			"sentiment": mongo.Pipeline{stage("$match", bson.M{"analysis.sentiment": bson.M{"$type": "string"}, "lifecycle_status": bson.M{"$ne": "ARCHIVED"}}),
				stage("$group", bson.M{"_id": "$analysis.sentiment", "n": bson.M{"$sum": 1}})},
		})})
	if err != nil {
		return result, classify(ctx, "aggregate insights counts", err)
	}
	var facets []struct {
		Counts []struct {
			ID      string    `bson:"_id"`
			N       int64     `bson:"n"`
			Updated time.Time `bson:"updated"`
		} `bson:"counts"`
		Sentiment []struct {
			ID string `bson:"_id"`
			N  int64  `bson:"n"`
		} `bson:"sentiment"`
	}
	if err := cursor.All(ctx, &facets); err != nil {
		return result, classify(ctx, "decode insights counts", err)
	}
	if len(facets) > 0 {
		for _, row := range facets[0].Counts {
			result.Counts[row.ID] = row.N
			if !row.Updated.IsZero() && (result.UpdatedAt == nil || row.Updated.After(*result.UpdatedAt)) {
				at := row.Updated
				result.UpdatedAt = &at
			}
		}
		for _, row := range facets[0].Sentiment {
			result.Sentiment[row.ID] = row.N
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
		switch row.ID {
		case "EMERGING":
			result.Emerging = row.N
		case "RISING":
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
	if len(rising.Items) == 0 {
		// In the first runs of a story nothing is called rising yet; the busiest new trend takes the spotlight.
		if rising, err = r.List(ctx, "trends", ListQuery{Namespace: namespace, Number: 1, Size: 1, Status: "EMERGING", NoSparkline: true}); err != nil {
			return result, err
		}
	}
	if len(rising.Items) > 0 {
		row := rising.Items[0]
		detail, err := r.Detail(ctx, "trends", row.ID, namespace)
		if err != nil {
			return result, err
		}
		highlight := &InsightHighlight{Row: row, Activity: []HighlightPoint{}}
		for _, topic := range detail.Topics {
			if topic.Analysis != nil {
				highlight.Summary = topic.Analysis.Summary
			}
			// The topic's own history, so the spotlight also shows how it built up before the trend opened.
			for _, observation := range topic.Observations {
				highlight.Activity = append(highlight.Activity, HighlightPoint{At: observation.At, Posts: observation.Posts24h})
			}
		}
		result.Highlight = highlight
	}

	cursor, err = r.assignments.Aggregate(ctx, mongo.Pipeline{
		stage("$match", bson.M{"namespace": scope, "topic_id": bson.M{"$type": "string"}, "published_at": bson.M{"$type": "date"}}),
		stage("$group", bson.M{"_id": bson.M{"source": "$source", "day": localDay("$published_at")}, "n": bson.M{"$sum": 1}}),
		stage("$sort", bson.D{{Key: "_id.day", Value: 1}}),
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
		result.Sources[row.Key.Source] += row.N
		result.Posts += row.N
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
	At string `json:"at"`
	// Posts counts the posts of the 24 hours before At.
	Posts int64 `json:"posts"`
}

// InsightHighlight contains only the summary and activity displayed on the Insights spotlight.
type InsightHighlight struct {
	Row      ListItem         `json:"row"`
	Summary  *string          `json:"summary"`
	Activity []HighlightPoint `json:"activity"`
}
