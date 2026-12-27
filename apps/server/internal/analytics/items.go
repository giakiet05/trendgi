package analytics

import (
	"context"
	"errors"
	"fmt"
	"math"
	"net/url"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

const (
	defaultItemPageSize = 20
	maxListTextRunes    = 240
)

// ItemListQuery is the closed API query contract for paginated item exploration.
type ItemListQuery struct {
	Namespace, Search, Source, Topic, From, To string
	Number, Size                               int64
}

// ItemListRow carries only fields rendered in the Explore items table.
type ItemListRow struct {
	ID          string  `json:"id"`
	Source      string  `json:"source"`
	Title       *string `json:"title"`
	Text        *string `json:"text"`
	Author      string  `json:"author"`
	URL         string  `json:"url"`
	PublishedAt *string `json:"published_at"`
	CollectedAt string  `json:"collected_at"`
	TopicID     *string `json:"topic_id"`
	TopicName   *string `json:"topic_name"`
	Views       *int64  `json:"views"`
}

// TopicOption is a compact topic reference for the item filter dropdown.
type TopicOption struct {
	ID   string `json:"id"`
	Name string `json:"name"`
}

// ItemListResult holds one DB-paginated page of items and the topic options for filtering.
type ItemListResult struct {
	Items  []ItemListRow       `json:"items"`
	Page   httpserver.PageMeta `json:"page"`
	Topics []TopicOption       `json:"topics"`
}

// ItemDetailResult returns one item with its observation history and resolved topic display name.
type ItemDetailResult struct {
	Item      Item    `json:"item"`
	TopicName *string `json:"topic_name"`
}

// ParseItemListQuery validates closed query parameters for GET /api/v1/admin/analytics/items.
//
// @param values Raw URL query parameters.
// @returns Validated ItemListQuery, or an error describing the invalid field.
func ParseItemListQuery(values url.Values) (ItemListQuery, error) {
	q := ItemListQuery{Number: 1, Size: defaultItemPageSize}
	fields := map[string]*string{
		"namespace": &q.Namespace,
		"q":         &q.Search,
		"source":    &q.Source,
		"topic":     &q.Topic,
		"from":      &q.From,
		"to":        &q.To,
	}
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
	if q.Size != 10 && q.Size != 20 && q.Size != 25 && q.Size != 50 && q.Size != 100 {
		return q, errors.New("page[size] must be 10, 20, 25, 50 or 100")
	}
	if q.Number-1 > math.MaxInt64/q.Size {
		return q, errors.New("page offset is too large")
	}
	if q.Namespace != "" && !regexp.MustCompile(`^[a-z0-9][a-z0-9-]{2,39}$`).MatchString(q.Namespace) {
		return q, errors.New("namespace must be a valid backtest series name")
	}
	if len(q.Search) > 200 || len(q.Namespace) > 200 || len(q.Topic) > 200 {
		return q, errors.New("query parameter is too long")
	}
	if q.Source != "" && !strings.Contains("|threads|tiktok|facebook|news|youtube|", "|"+q.Source+"|") {
		return q, errors.New("unsupported filter value")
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

// storedItemRecord is the compact projection of content_items used for paginated item listing.
type storedItemRecord struct {
	ID                  string     `bson:"_id"`
	Source              string     `bson:"source"`
	CanonicalURL        string     `bson:"canonical_url"`
	PublishedAt         *time.Time `bson:"published_at"`
	LastSeenAt          time.Time  `bson:"last_seen_at"`
	LatestObservationID string     `bson:"latest_observation_id"`
}

// storedItemObs is the compact projection of item_observations used to hydrate item list rows.
type storedItemObs struct {
	ID          string  `bson:"_id"`
	ItemID      string  `bson:"content_item_id"`
	Source      string  `bson:"source"`
	URL         string  `bson:"url"`
	PublishedAt *string `bson:"published_at"`
	CollectedAt string  `bson:"collected_at"`
	Content     struct {
		Title *string `bson:"title"`
		Text  *string `bson:"text"`
	} `bson:"content"`
	Author struct {
		ExternalID  *string `bson:"external_id"`
		Username    *string `bson:"username"`
		DisplayName *string `bson:"display_name"`
	} `bson:"author"`
	Metrics *struct {
		Views *int64 `bson:"views"`
	} `bson:"metrics"`
}

// ListItems executes item filtering, sorting and pagination directly in MongoDB without loading the analytics snapshot.
//
// @param ctx Request context.
// @param q Validated pagination and filter options.
// @returns One page of lightweight item rows, page metadata, and topic filter options.
func (r *Repository) ListItems(ctx context.Context, q ItemListQuery) (ItemListResult, error) {
	topicOptions, topicNames, err := r.itemTopicScope(ctx, q.Namespace)
	if err != nil {
		return ItemListResult{}, err
	}
	result := ItemListResult{Items: []ItemListRow{}, Page: httpserver.PageMeta{Number: q.Number, Size: q.Size}, Topics: topicOptions}
	pipe, err := r.itemPipeline(ctx, q)
	if err != nil {
		return ItemListResult{}, err
	}
	newest := stage("$sort", bson.D{{Key: "last_seen_at", Value: -1}, {Key: "_id", Value: 1}})
	page := mongo.Pipeline{newest, stage("$skip", (q.Number-1)*q.Size), stage("$limit", q.Size), stage("$project", bson.M{
		"_id": 1, "source": 1, "canonical_url": 1, "published_at": 1, "last_seen_at": 1, "latest_observation_id": 1})}
	var records []storedItemRecord
	if len(pipe) == 0 {
		// Nothing filters the items: the collection's own count avoids reading them all.
		if result.Page.TotalItems, err = r.items.EstimatedDocumentCount(ctx); err != nil {
			return ItemListResult{}, classify(ctx, "count items", err)
		}
		if err := r.aggregateItems(ctx, page, &records); err != nil {
			return ItemListResult{}, err
		}
	} else {
		var facets []struct {
			Rows  []storedItemRecord `bson:"rows"`
			Count []struct {
				N int64 `bson:"n"`
			} `bson:"count"`
		}
		if err := r.aggregateItems(ctx, append(pipe, stage("$facet", bson.M{"rows": page, "count": mongo.Pipeline{stage("$count", "n")}})), &facets); err != nil {
			return ItemListResult{}, err
		}
		if len(facets) > 0 {
			records = facets[0].Rows
			if len(facets[0].Count) > 0 {
				result.Page.TotalItems = facets[0].Count[0].N
			}
		}
	}
	result.Page.TotalPages = totalPages(result.Page.TotalItems, q.Size)
	if len(records) == 0 {
		return result, nil
	}
	observations, err := r.latestObservationsForItems(ctx, records)
	if err != nil {
		return ItemListResult{}, err
	}
	itemIDs := make([]string, 0, len(records))
	for _, record := range records {
		itemIDs = append(itemIDs, record.ID)
	}
	topics, err := r.itemTopics(ctx, itemIDs, namespaceScope(q.Namespace))
	if err != nil {
		return ItemListResult{}, err
	}
	for _, record := range records {
		result.Items = append(result.Items, buildItemListRow(record, observations[record.ID], topics[record.ID], topicNames))
	}
	return result, nil
}

// aggregateItems runs a pipeline over `content_items` and decodes every row.
func (r *Repository) aggregateItems(ctx context.Context, pipe mongo.Pipeline, target any) error {
	cursor, err := r.items.Aggregate(ctx, pipe, options.Aggregate().SetAllowDiskUse(true))
	if err != nil {
		return classify(ctx, "list items", err)
	}
	if err := cursor.All(ctx, target); err != nil {
		return classify(ctx, "decode items", err)
	}
	return nil
}

// itemPipeline builds the stages that select the items of a query; it is empty when nothing filters them.
//
// A series shows the items its runs placed in a topic, because its topics are the only thing it owns.
func (r *Repository) itemPipeline(ctx context.Context, q ItemListQuery) (mongo.Pipeline, error) {
	pipe, filter, scope := mongo.Pipeline{}, bson.M{}, namespaceScope(q.Namespace)
	if q.Source != "" {
		filter["source"] = q.Source
	}
	if q.Topic != "" && q.Topic != "unassigned" {
		var itemIDs []string
		if err := r.assignments.Distinct(ctx, "content_item_id", bson.M{"topic_id": q.Topic, "namespace": scope}).Decode(&itemIDs); err != nil {
			return nil, classify(ctx, "find topic items", err)
		}
		filter["_id"] = bson.M{"$in": orEmpty(itemIDs)}
	}
	dates, err := itemDateConditions(q.From, q.To)
	if err != nil {
		return nil, err
	}
	if len(dates) > 0 {
		filter["$expr"] = bson.M{"$and": dates}
	}
	if len(filter) > 0 {
		pipe = append(pipe, stage("$match", filter))
	}
	if q.Topic == "unassigned" || (q.Namespace != "" && q.Topic == "") {
		assigned := bson.M{"assignment": bson.M{"$ne": bson.A{}}}
		if q.Topic == "unassigned" {
			assigned = bson.M{"assignment": bson.A{}}
		}
		pipe = append(pipe, stage("$lookup", bson.M{"from": "topic_assignments", "localField": "_id", "foreignField": "content_item_id",
			"pipeline": mongo.Pipeline{stage("$match", bson.M{"namespace": scope}), stage("$limit", 1), stage("$project", bson.M{"_id": 1})},
			"as":       "assignment"}), stage("$match", assigned), stage("$unset", "assignment"))
	}
	if q.Search != "" {
		pattern := bson.M{"$regex": regexp.QuoteMeta(q.Search), "$options": "i"}
		matches := bson.A{}
		for _, field := range []string{"content.title", "content.text", "author.display_name", "author.username", "author.external_id"} {
			matches = append(matches, bson.M{"observation." + field: pattern})
		}
		pipe = append(pipe, stage("$lookup", bson.M{
			"from": "item_observations",
			"let":  bson.M{"observation_id": "$latest_observation_id", "item_id": "$_id"},
			"pipeline": mongo.Pipeline{
				stage("$match", bson.M{"$expr": bson.M{"$cond": bson.A{
					bson.M{"$gt": bson.A{bson.M{"$strLenCP": fallback("$$observation_id", "")}, 0}},
					bson.M{"$eq": bson.A{"$_id", "$$observation_id"}},
					bson.M{"$eq": bson.A{"$content_item_id", "$$item_id"}},
				}}}),
				stage("$sort", bson.D{{Key: "collected_at", Value: -1}, {Key: "_id", Value: -1}}),
				stage("$limit", 1),
				stage("$project", bson.M{"content.title": 1, "content.text": 1, "author": 1}),
			},
			"as": "observation",
		}), stage("$match", bson.M{"$or": matches}), stage("$unset", "observation"))
	}
	return pipe, nil
}

// ItemDetail loads one item's full content, discovery metadata, bounded metric history, and topic display name.
//
// @param ctx Request context.
// @param id Content item identifier.
// @param namespace Optional dev-mode backtest namespace.
// @returns The hydrated item detail, or ErrTopicNotFound when no matching item exists.
func (r *Repository) ItemDetail(ctx context.Context, id, namespace string) (ItemDetailResult, error) {
	if id == "" {
		return ItemDetailResult{}, ErrTopicNotFound
	}
	scope := namespaceScope(namespace)
	items, err := r.evidenceItems(ctx, map[string]string{id: id}, scope)
	if err != nil {
		return ItemDetailResult{}, err
	}
	if len(items) == 0 {
		return ItemDetailResult{}, ErrTopicNotFound
	}
	item := items[0]
	var topicName *string
	if item.TopicID != nil && *item.TopicID != "" {
		var topic storedTopic
		err := r.topics.FindOne(ctx, bson.M{"_id": *item.TopicID, "namespace": scope},
			options.FindOne().SetProjection(bson.M{"name": 1, "name_override": 1})).Decode(&topic)
		if err == nil {
			resolved := topic.displayName()
			topicName = &resolved
		} else if !errors.Is(err, mongo.ErrNoDocuments) {
			return ItemDetailResult{}, classify(ctx, "find item topic", err)
		}
	}
	return ItemDetailResult{Item: item, TopicName: topicName}, nil
}

// itemTopicScope loads compact topic names for the filter dropdown and the name column.
func (r *Repository) itemTopicScope(ctx context.Context, namespace string) ([]TopicOption, map[string]string, error) {
	var rows []storedTopic
	if err := r.find(ctx, r.topics, bson.M{"namespace": namespaceScope(namespace)},
		options.Find().SetProjection(bson.M{"_id": 1, "name": 1, "name_override": 1}).
			SetSort(bson.D{{Key: "last_seen_at", Value: -1}, {Key: "_id", Value: 1}}).SetLimit(maxTopics),
		&rows, "topic options"); err != nil {
		return nil, nil, err
	}
	opts := make([]TopicOption, 0, len(rows))
	names := make(map[string]string, len(rows))
	for _, row := range rows {
		opts = append(opts, TopicOption{ID: row.ID, Name: row.displayName()})
		names[row.ID] = row.displayName()
	}
	return opts, names, nil
}

// latestObservationsForItems fetches the latest observation for each item on the page by primary key when available.
func (r *Repository) latestObservationsForItems(ctx context.Context, records []storedItemRecord) (map[string]*storedItemObs, error) {
	obsByItem := make(map[string]*storedItemObs, len(records))
	obsIDs := make([]string, 0, len(records))
	missingItemIDs := []string{}
	for _, rec := range records {
		if rec.LatestObservationID != "" {
			obsIDs = append(obsIDs, rec.LatestObservationID)
		} else {
			missingItemIDs = append(missingItemIDs, rec.ID)
		}
	}
	proj := bson.M{
		"_id": 1, "content_item_id": 1, "source": 1, "url": 1, "published_at": 1, "collected_at": 1,
		"content.title": 1, "content.text": 1, "author": 1, "metrics.views": 1,
	}
	if len(obsIDs) > 0 {
		var rows []storedItemObs
		if err := r.find(ctx, r.observations, bson.M{"_id": bson.M{"$in": obsIDs}}, options.Find().SetProjection(proj), &rows, "latest observations"); err != nil {
			return nil, err
		}
		for i := range rows {
			obs := rows[i]
			obsByItem[obs.ItemID] = &obs
		}
	}
	for _, rec := range records {
		if _, ok := obsByItem[rec.ID]; !ok && !slices.Contains(missingItemIDs, rec.ID) {
			missingItemIDs = append(missingItemIDs, rec.ID)
		}
	}
	if len(missingItemIDs) > 0 {
		cursor, err := r.observations.Aggregate(ctx, mongo.Pipeline{
			stage("$match", bson.M{"content_item_id": bson.M{"$in": missingItemIDs}}),
			stage("$sort", bson.D{{Key: "collected_at", Value: -1}, {Key: "_id", Value: -1}}),
			stage("$group", bson.M{"_id": "$content_item_id", "row": bson.M{"$first": "$$ROOT"}}),
			stage("$replaceRoot", bson.M{"newRoot": "$row"}),
			stage("$project", proj),
		})
		if err != nil {
			return nil, classify(ctx, "fallback latest observations", err)
		}
		var rows []storedItemObs
		if err := cursor.All(ctx, &rows); err != nil {
			return nil, classify(ctx, "decode fallback observations", err)
		}
		for i := range rows {
			obs := rows[i]
			obsByItem[obs.ItemID] = &obs
		}
	}
	return obsByItem, nil
}

// buildItemListRow merges one content_item projection with its latest observation and current topic into a compact table row.
func buildItemListRow(rec storedItemRecord, obs *storedItemObs, topicID string, topicNames map[string]string) ItemListRow {
	row := ItemListRow{
		ID:          rec.ID,
		Source:      rec.Source,
		URL:         rec.CanonicalURL,
		Author:      "Unknown author",
		CollectedAt: format(rec.LastSeenAt),
	}
	if rec.PublishedAt != nil {
		v := format(*rec.PublishedAt)
		row.PublishedAt = &v
	}
	if topicID != "" {
		row.TopicID = &topicID
		if name, ok := topicNames[topicID]; ok {
			row.TopicName = &name
		}
	}
	if obs != nil {
		if obs.Source != "" {
			row.Source = obs.Source
		}
		if obs.URL != "" {
			row.URL = obs.URL
		}
		if obs.PublishedAt != nil {
			row.PublishedAt = obs.PublishedAt
		}
		if obs.CollectedAt != "" {
			row.CollectedAt = obs.CollectedAt
		}
		row.Title = obs.Content.Title
		row.Text = truncateRunes(obs.Content.Text, maxListTextRunes)
		row.Author = firstNonEmpty(obs.Author.DisplayName, obs.Author.Username, obs.Author.ExternalID)
		if obs.Metrics != nil {
			row.Views = obs.Metrics.Views
		}
	}
	return row
}

// itemDateConditions converts ICT calendar bounds into MongoDB $expr comparisons over published_at ?? last_seen_at.
func itemDateConditions(from, to string) (bson.A, error) {
	tz := time.FixedZone("ICT", 7*3600)
	exprs := bson.A{}
	effectiveDate := fallback("$published_at", "$last_seen_at")
	if from != "" {
		at, err := time.ParseInLocation("2006-01-02", from, tz)
		if err != nil {
			return nil, err
		}
		exprs = append(exprs, bson.M{"$gte": bson.A{effectiveDate, at}})
	}
	if to != "" {
		at, err := time.ParseInLocation("2006-01-02", to, tz)
		if err != nil {
			return nil, err
		}
		exprs = append(exprs, bson.M{"$lt": bson.A{effectiveDate, at.AddDate(0, 0, 1)}})
	}
	return exprs, nil
}

// topicDisplayName returns the user's name of a topic, otherwise its own.
func topicDisplayName(override *string, name string) string {
	if override != nil && strings.TrimSpace(*override) != "" {
		return *override
	}
	return name
}

// truncateRunes bounds text length by rune count without splitting multi-byte UTF-8 sequences.
func truncateRunes(text *string, limit int) *string {
	if text == nil {
		return nil
	}
	runes := []rune(*text)
	if len(runes) <= limit {
		return text
	}
	value := string(runes[:limit]) + "…"
	return &value
}

// totalPages computes ceiling division of total items by page size.
func totalPages(total, size int64) int64 {
	if total <= 0 || size <= 0 {
		return 0
	}
	pages := total / size
	if total%size != 0 {
		pages++
	}
	return pages
}
