package analytics

import (
	"context"
	"encoding/json"
	"fmt"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/ranking"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// TestListQueryValidation checks the UI limits and rejects ambiguous, unsupported or overflowing queries.
func TestListQueryValidation(t *testing.T) {
	for _, size := range []string{"10", "25", "50", "100"} {
		q, err := ParseListQuery(url.Values{"page[size]": {size}}, "topics")
		if err != nil || q.Size < 10 {
			t.Fatalf("size %s: %+v %v", size, q, err)
		}
	}
	for _, raw := range []string{"page[size]=20", "page[number]=0", "page[number]=9223372036854775807", "q=a&q=b", "wat=x", "sort=evil", "from=2026-99-01", "from=2026-12-02&to=2026-12-01", "source=unknown"} {
		values, err := url.ParseQuery(raw)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := ParseListQuery(values, "topics"); err == nil {
			t.Errorf("accepted %s", raw)
		}
	}
}

// queryDatabase provisions a uniquely named, disposable database and preserves all application data.
func queryDatabase(t *testing.T) *mongo.Database {
	t.Helper()
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required")
	}
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	database := client.Database(fmt.Sprintf("v0912_queries_%d", time.Now().UnixNano()))
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		if err := database.Drop(ctx); err != nil {
			t.Error(err)
		}
		if err := client.Disconnect(ctx); err != nil {
			t.Error(err)
		}
	})
	return database
}

// TestDatabasePaginationAndDetailIsolation traverses more than 300 matching topics with tied sort keys.
func TestDatabasePaginationAndDetailIsolation(t *testing.T) {
	database := queryDatabase(t)
	ctx := context.Background()
	at := time.Date(2026, 12, 8, 0, 0, 0, 0, time.UTC)
	docs := []any{}
	for i := range 325 {
		docs = append(docs, bson.M{"_id": fmt.Sprintf("topic-%03d", i), "name": "same", "size": 12, "created_at": at, "last_seen_at": at, "sources": bson.M{"news": 12}, "confirmed": true, "analysis": bson.M{"sentiment": "NEUTRAL", "summary": strings.Repeat("detail-only", 100), "key_points": bson.A{"private detail"}}})
	}
	docs = append(docs, bson.M{"_id": "other-namespace", "namespace": "series", "name": "secret", "size": 99}, bson.M{"_id": "hidden", "hidden": bson.M{"reason": "SPAM", "note": "review"}, "name": "hidden", "size": 1, "last_seen_at": at, "created_at": at}, bson.M{"_id": "unread", "name": "unread", "size": 1, "last_seen_at": at, "created_at": at})
	if _, err := database.Collection("topics").InsertMany(ctx, docs); err != nil {
		t.Fatal(err)
	}
	repository, err := NewRepository(database)
	if err != nil {
		t.Fatal(err)
	}
	seen := map[string]bool{}
	for page := int64(1); page <= 4; page++ {
		result, err := repository.List(ctx, "topics", ListQuery{Number: page, Size: 100, Sort: "name", Tab: "CONFIRMED"})
		if err != nil {
			t.Fatal(err)
		}
		if result.Page.TotalItems != 325 || result.Page.TotalPages != 4 || result.Counts["HIDDEN"] != 1 || result.Counts["UNCONFIRMED"] != 1 || result.Counts["ALL"] != 326 {
			t.Fatalf("counts: %+v", result)
		}
		for _, row := range result.Items {
			if seen[row.ID] {
				t.Fatalf("duplicate %s", row.ID)
			}
			seen[row.ID] = true
		}
		encoded, err := json.Marshal(result.Items)
		if err != nil {
			t.Fatal(err)
		}
		for _, field := range []string{"summary", "observations", "evidence_ids", "representative_ids", "key_points", "events"} {
			if strings.Contains(string(encoded), `"`+field+`"`) {
				t.Fatalf("detail field %s leaked", field)
			}
		}
	}
	if _, err := database.Collection("topic_assignments").InsertMany(ctx, []any{
		bson.M{"_id": "live:a", "namespace": nil, "topic_id": "topic-000", "content_item_id": "a", "source": "news", "published_at": at},
		bson.M{"_id": "live:b", "namespace": nil, "topic_id": "topic-000", "content_item_id": "b", "source": "tiktok", "published_at": at.AddDate(0, 0, -1)},
		bson.M{"_id": "series:a", "namespace": "series", "topic_id": "other-namespace", "content_item_id": "a", "source": "news", "published_at": at}}); err != nil {
		t.Fatal(err)
	}
	insights, err := repository.Insights(ctx, "")
	if err != nil {
		t.Fatal(err)
	}
	if insights.Counts["ACTIVE"] != 327 || insights.Posts != 2 || insights.Sources["tiktok"] != 1 || len(insights.Daily) != 2 ||
		insights.Sentiment["NEUTRAL"] != 325 || len(insights.Topics) != 6 {
		t.Fatalf("global insights: %+v", insights)
	}
	if err := EnsureIndexes(ctx, database); err != nil {
		t.Fatal(err)
	}
	var explained bson.M
	if err := database.RunCommand(ctx, bson.D{{Key: "explain", Value: bson.D{{Key: "find", Value: "topics"}, {Key: "filter", Value: bson.M{"_id": "topic-000"}}, {Key: "collation", Value: bson.M{"locale": "vi", "strength": 2}}}}, {Key: "verbosity", Value: "queryPlanner"}}).Decode(&explained); err != nil {
		t.Fatal(err)
	}
	plan, err := json.Marshal(explained)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(plan), "api_topics_id") {
		t.Fatalf("topic lookup index unused under the list collation: %s", plan)
	}
	if len(seen) != 325 {
		t.Fatalf("missing records: %d", len(seen))
	}
	empty, err := repository.List(ctx, "topics", ListQuery{Number: 99, Size: 25})
	if err != nil || len(empty.Items) != 0 || empty.Page.TotalItems != 326 {
		t.Fatalf("out of range: %+v %v", empty, err)
	}
	hidden, err := repository.List(ctx, "topics", ListQuery{Number: 1, Size: 10, Tab: "HIDDEN"})
	if err != nil || len(hidden.Items) != 1 || hidden.Items[0].Hidden.Reason != "SPAM" {
		t.Fatalf("hidden: %+v %v", hidden, err)
	}
	detail, err := repository.Detail(ctx, "topics", "topic-000", "")
	if err != nil || len(detail.Topics) != 1 || detail.Topics[0].ID != "topic-000" {
		t.Fatalf("direct detail: %+v %v", detail, err)
	}
	if _, err := repository.Detail(ctx, "topics", "other-namespace", ""); err != ErrTopicNotFound {
		t.Fatalf("namespace leak: %v", err)
	}
}

// TestTrendFiltersBeforePagination checks topic joins, order, open-day bounds and nulls.
// TestTrendScoreMatchesTheRanking keeps the database expression equal to ranking.Score and sorts by it.
func TestTrendScoreMatchesTheRanking(t *testing.T) {
	db, ctx := queryDatabase(t), context.Background()
	at := time.Date(2026, 12, 7, 18, 0, 0, 0, time.UTC)
	count := func(value int64) *int64 { return &value }
	activities := map[string]ranking.Activity{
		"fresh": {Recent: 80, Posts: 85, Interactions: count(400)}, "large": {Recent: 70, Posts: 900, Interactions: count(1_200_000)},
		"press": {Recent: 60, Posts: 120}, "quiet": {Recent: 0, Posts: 45, Interactions: count(0)},
	}
	for id, activity := range activities {
		topic := bson.M{"_id": id, "name": id, "size": activity.Posts, "engagement": bson.M{"interactions_total": activity.Interactions}}
		trend := bson.M{"_id": "trend-" + id, "topic_id": id, "status": "RISING", "started_at": at, "updated_at": at, "posts_24h": activity.Recent}
		if _, err := db.Collection("topics").InsertOne(ctx, topic); err != nil {
			t.Fatal(err)
		}
		if _, err := db.Collection("trends").InsertOne(ctx, trend); err != nil {
			t.Fatal(err)
		}
	}
	// A closed trend neither has a score nor raises the peaks.
	if _, err := db.Collection("trends").InsertOne(ctx, bson.M{"_id": "ended", "topic_id": "large", "status": "ENDED", "started_at": at, "updated_at": at,
		"ended_at": at, "posts_24h": 5000}); err != nil {
		t.Fatal(err)
	}
	r, err := NewRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	result, err := r.List(ctx, "trends", ListQuery{Number: 1, Size: 10, Status: "ALL"})
	if err != nil || len(result.Items) != 5 {
		t.Fatalf("list = %+v, %v", result, err)
	}
	peaks := ranking.PeaksOf(activities)
	for _, row := range result.Items[:4] {
		if want := ranking.Score(activities[row.TopicID], peaks); row.Score == nil || *row.Score != want {
			t.Errorf("%s score = %v, want %v", row.TopicID, row.Score, want)
		}
	}
	if result.Items[0].TopicID != "large" || result.Items[4].ID != "ended" || result.Items[4].Score != nil {
		t.Fatalf("order = %+v, want the best score first and the closed trend last", result.Items)
	}
	// A filter hides rows without changing the scores of the others.
	filtered, err := r.List(ctx, "trends", ListQuery{Number: 1, Size: 10, Search: "fresh"})
	if err != nil || len(filtered.Items) != 1 || *filtered.Items[0].Score != ranking.Score(activities["fresh"], peaks) {
		t.Fatalf("filtered = %+v, %v", filtered, err)
	}
	byPosts, err := r.List(ctx, "trends", ListQuery{Number: 1, Size: 10, Sort: "posts"})
	if err != nil || byPosts.Items[0].TopicID != "fresh" {
		t.Fatalf("by posts = %+v, %v", byPosts, err)
	}
}

func TestTrendFiltersBeforePagination(t *testing.T) {
	db := queryDatabase(t)
	ctx := context.Background()
	at := time.Date(2026, 12, 7, 18, 0, 0, 0, time.UTC)
	if _, err := db.Collection("topics").InsertOne(ctx, bson.M{"_id": "topic", "name": "gold", "name_override": "vàng", "domain": "NEWS", "size": 90,
		"domain_override": bson.M{"value": "ECONOMY"}, "analysis": bson.M{"risk": "LOW", "sentiment": "POSITIVE", "summary": "matching summary"}}); err != nil {
		t.Fatal(err)
	}
	for i := range 15 {
		if _, err := db.Collection("trends").InsertOne(ctx, bson.M{"_id": fmt.Sprintf("trend-%02d", i), "topic_id": "topic", "status": "RISING", "started_at": at,
			"ended_at": nil, "observed_at": at, "updated_at": at, "posts_24h": 40 + i, "previous_posts_24h": 40 - i, "sources_24h": bson.M{"news": 20}}); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := db.Collection("trends").InsertOne(ctx, bson.M{"_id": "ended", "topic_id": "topic", "status": "ENDED", "started_at": at.AddDate(0, 0, -9),
		"ended_at": at.AddDate(0, 0, -7), "updated_at": at, "posts_24h": 3, "sources_24h": bson.M{}, "label": bson.M{"value": "CONFIRMED"}}); err != nil {
		t.Fatal(err)
	}
	r, err := NewRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	q := ListQuery{Number: 2, Size: 10, Domain: "ECONOMY", Source: "news", Risk: "LOW", Sentiment: "POSITIVE", Search: "matching", From: "2026-12-08", To: "2026-12-08"}
	result, err := r.List(ctx, "trends", q)
	if err != nil {
		t.Fatal(err)
	}
	if result.Page.TotalItems != 15 || len(result.Items) != 5 || result.Items[0].ID != "trend-04" {
		t.Fatalf("filtered page: %+v", result)
	}
	if row := result.Items[0]; row.Name != "vàng" || *row.Domain != "ECONOMY" || *row.Posts24h != 44 || *row.Size != 90 || *row.Risk != "LOW" || row.Sources["news"] != 20 {
		t.Fatalf("row: %+v", row)
	}
	for name, tc := range map[string]struct {
		query ListQuery
		total int64
	}{
		"other risk":               {ListQuery{Risk: "HIGH"}, 0},
		"open by default":          {ListQuery{}, 15},
		"every status":             {ListQuery{Status: "ALL"}, 16},
		"labelled":                 {ListQuery{Status: "ALL", Label: "CONFIRMED"}, 1},
		"open on an earlier day":   {ListQuery{Status: "ALL", From: "2026-11-29", To: "2026-11-30"}, 1},
		"between end and start":    {ListQuery{Status: "ALL", From: "2026-12-03", To: "2026-12-04"}, 0},
		"generated domain is lost": {ListQuery{Domain: "NEWS"}, 0},
	} {
		tc.query.Number, tc.query.Size = 1, 25
		if result, err := r.List(ctx, "trends", tc.query); err != nil || result.Page.TotalItems != tc.total {
			t.Errorf("%s: %d %v", name, result.Page.TotalItems, err)
		}
	}
	growth, err := r.List(ctx, "trends", ListQuery{Number: 1, Size: 10, Sort: "growth"})
	if err != nil || growth.Items[0].ID != "trend-14" {
		t.Fatalf("growth: %+v %v", growth, err)
	}
	topics, err := r.List(ctx, "topics", ListQuery{Number: 1, Size: 10, Status: "RISING"})
	if err != nil || len(topics.Items) != 1 || topics.Items[0].Status != "RISING" || topics.Items[0].OpenTrendID == "" {
		t.Fatalf("topic with an open trend: %+v %v", topics, err)
	}
	if topics, err = r.List(ctx, "topics", ListQuery{Number: 1, Size: 10, Status: "NONE"}); err != nil || len(topics.Items) != 0 {
		t.Fatalf("topic without a trend: %+v %v", topics, err)
	}
}

// TestItemListFollowsCurrentAssignments checks topic filters, the unassigned filter, search and series isolation.
func TestItemListFollowsCurrentAssignments(t *testing.T) {
	db := queryDatabase(t)
	ctx := context.Background()
	at := time.Date(2026, 12, 7, 18, 0, 0, 0, time.UTC)
	for i, id := range []string{"a", "b", "c"} {
		if _, err := db.Collection("content_items").InsertOne(ctx, bson.M{"_id": id, "source": "news", "canonical_url": "https://x.vn/" + id, "last_seen_at": at.Add(time.Duration(i) * time.Hour), "latest_observation_id": "o-" + id}); err != nil {
			t.Fatal(err)
		}
		if _, err := db.Collection("item_observations").InsertOne(ctx, bson.M{"_id": "o-" + id, "content_item_id": id, "source": "news", "url": "https://x.vn/" + id,
			"collected_at": "2026-12-07T18:00:00Z", "content": bson.M{"title": "tin " + id}, "author": bson.M{"display_name": "Báo"}}); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := db.Collection("topics").InsertMany(ctx, []any{bson.M{"_id": "live", "namespace": nil, "name": "Live", "last_seen_at": at}, bson.M{"_id": "test", "namespace": "series", "name": "Series", "last_seen_at": at}}); err != nil {
		t.Fatal(err)
	}
	if _, err := db.Collection("topic_assignments").InsertMany(ctx, []any{
		bson.M{"_id": "live:1", "namespace": nil, "content_item_id": "a", "topic_id": "live", "evaluated_at": at},
		bson.M{"_id": "series:1", "namespace": "series", "content_item_id": "b", "topic_id": "test", "evaluated_at": at}}); err != nil {
		t.Fatal(err)
	}
	r, err := NewRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	for name, tc := range map[string]struct {
		query ItemListQuery
		ids   string
		topic string
	}{
		"all, newest first": {ItemListQuery{}, "cba", ""},
		"one topic":         {ItemListQuery{Topic: "live"}, "a", "Live"},
		"unknown topic":     {ItemListQuery{Topic: "none"}, "", ""},
		"unassigned":        {ItemListQuery{Topic: "unassigned"}, "cb", ""},
		"search":            {ItemListQuery{Search: "TIN B"}, "b", ""},
		"series":            {ItemListQuery{Namespace: "series"}, "b", "Series"},
		"other source":      {ItemListQuery{Source: "tiktok"}, "", ""},
	} {
		tc.query.Number, tc.query.Size = 1, 20
		result, err := r.ListItems(ctx, tc.query)
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		ids := ""
		for _, item := range result.Items {
			ids += item.ID
		}
		if ids != tc.ids || result.Page.TotalItems != int64(len(tc.ids)) {
			t.Errorf("%s: %q of %d", name, ids, result.Page.TotalItems)
		}
		if tc.topic != "" && (len(result.Items) == 0 || result.Items[0].TopicName == nil || *result.Items[0].TopicName != tc.topic) {
			t.Errorf("%s: topic %+v", name, result.Items)
		}
	}
}

// TestOldTrendDetailRemainsReachable ensures the related-trend limit never hides the requested direct link.
func TestOldTrendDetailRemainsReachable(t *testing.T) {
	db := queryDatabase(t)
	ctx := context.Background()
	at := time.Now().UTC()
	if _, err := db.Collection("topics").InsertOne(ctx, bson.M{"_id": "topic", "name": "topic", "size": 1, "created_at": at, "last_seen_at": at}); err != nil {
		t.Fatal(err)
	}
	if _, err := db.Collection("topic_observations").InsertOne(ctx, bson.M{"_id": "o", "topic_id": "topic", "trend_id": "episode-00", "trend_status": "ENDED", "posts_24h": 3, "observed_at": at}); err != nil {
		t.Fatal(err)
	}
	rows := make([]any, 60)
	for i := range rows {
		rows[i] = bson.M{"_id": fmt.Sprintf("episode-%02d", i), "topic_id": "topic", "status": "ENDED", "updated_at": at, "started_at": at.Add(time.Duration(i) * time.Hour)}
	}
	if _, err := db.Collection("trends").InsertMany(ctx, rows); err != nil {
		t.Fatal(err)
	}
	repository, err := NewRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	detail, err := repository.Detail(ctx, "trends", "episode-00", "")
	if err != nil {
		t.Fatal(err)
	}
	found := false
	for _, trend := range detail.Trends {
		if trend.ID == "episode-00" {
			found = len(trend.Observations) == 1
		}
	}
	if !found || len(detail.Trends) != 50 {
		t.Fatalf("old requested trend missing or unbounded: %d, found %v", len(detail.Trends), found)
	}
}
