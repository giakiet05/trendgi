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
	TopicMembership     *struct {
		TopicID *string `bson:"topic_id"`
	} `bson:"topic_membership"`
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
	topicOptions, topicNames, allowedIDs, err := r.itemTopicScope(ctx, q.Namespace)
	if err != nil {
		return ItemListResult{}, err
	}
	result := ItemListResult{
		Items:  []ItemListRow{},
		Page:   httpserver.PageMeta{Number: q.Number, Size: q.Size},
		Topics: topicOptions,
	}
	if q.Namespace != "" && len(allowedIDs) == 0 {
		return result, nil
	}

	filter := bson.M{}
	if q.Namespace != "" {
		filter["_id"] = bson.M{"$in": allowedIDs}
	}
	if q.Source != "" {
		filter["source"] = q.Source
	}
	if q.Topic == "unassigned" {
		filter["topic_membership.topic_id"] = nil
	} else if q.Topic != "" {
		filter["topic_membership.topic_id"] = q.Topic
	}
	dateExprs, err := itemDateConditions(q.From, q.To)
	if err != nil {
		return ItemListResult{}, err
	}
	if len(dateExprs) == 1 {
		filter["$expr"] = dateExprs[0]
	} else if len(dateExprs) > 1 {
		filter["$expr"] = bson.M{"$and": dateExprs}
	}

	if q.Search != "" {
		return r.searchItems(ctx, filter, q, topicOptions, topicNames)
	}

	var total int64
	if len(filter) == 0 {
		total, err = r.items.EstimatedDocumentCount(ctx)
	} else {
		total, err = r.items.CountDocuments(ctx, filter)
	}
	if err != nil {
		return ItemListResult{}, classify(ctx, "count items", err)
	}
	result.Page.TotalItems = total
	result.Page.TotalPages = totalPages(total, q.Size)
	if total == 0 || (q.Number-1)*q.Size >= total {
		return result, nil
	}

	itemProj := bson.M{
		"_id": 1, "source": 1, "canonical_url": 1, "published_at": 1,
		"last_seen_at": 1, "latest_observation_id": 1, "topic_membership.topic_id": 1,
	}
	var records []storedItemRecord
	if err := r.find(ctx, r.items, filter,
		options.Find().SetProjection(itemProj).SetSort(bson.D{{Key: "last_seen_at", Value: -1}, {Key: "_id", Value: 1}}).SetSkip((q.Number-1)*q.Size).SetLimit(q.Size),
		&records, "content items"); err != nil {
		return ItemListResult{}, err
	}
	obsByItem, err := r.latestObservationsForItems(ctx, records)
	if err != nil {
		return ItemListResult{}, err
	}
	result.Items = make([]ItemListRow, 0, len(records))
	for _, rec := range records {
		obs := obsByItem[rec.ID]
		result.Items = append(result.Items, buildItemListRow(rec, obs, topicNames))
	}
	return result, nil
}

// searchItems handles text-filtered item queries by joining each item's latest observation in MongoDB.
func (r *Repository) searchItems(ctx context.Context, filter bson.M, q ItemListQuery, topicOptions []TopicOption, topicNames map[string]string) (ItemListResult, error) {
	obsProj := bson.M{
		"_id": 1, "content_item_id": 1, "source": 1, "url": 1, "published_at": 1, "collected_at": 1,
		"content.title": 1, "content.text": 1, "author": 1, "metrics.views": 1,
	}
	pattern := bson.M{"$regex": regexp.QuoteMeta(q.Search), "$options": "i"}
	pipe := mongo.Pipeline{}
	if len(filter) > 0 {
		pipe = append(pipe, stage("$match", filter))
	}
	pipe = append(pipe,
		stage("$sort", bson.D{{Key: "last_seen_at", Value: -1}, {Key: "_id", Value: 1}}),
		stage("$lookup", bson.M{
			"from": "item_observations",
			"let":  bson.M{"obs_id": "$latest_observation_id", "item_id": "$_id"},
			"pipeline": mongo.Pipeline{
				stage("$match", bson.M{"$expr": bson.M{"$cond": bson.A{
					bson.M{"$gt": bson.A{bson.M{"$strLenCP": fallback("$$obs_id", "")}, 0}},
					bson.M{"$eq": bson.A{"$_id", "$$obs_id"}},
					bson.M{"$eq": bson.A{"$content_item_id", "$$item_id"}},
				}}}),
				stage("$sort", bson.D{{Key: "collected_at", Value: -1}, {Key: "_id", Value: -1}}),
				stage("$limit", 1),
				stage("$project", obsProj),
			},
			"as": "obs",
		}),
		stage("$set", bson.M{"obs": bson.M{"$arrayElemAt": bson.A{"$obs", 0}}}),
		stage("$match", bson.M{"$or": bson.A{
			bson.M{"obs.content.title": pattern},
			bson.M{"obs.content.text": pattern},
			bson.M{"obs.author.display_name": pattern},
			bson.M{"obs.author.username": pattern},
			bson.M{"obs.author.external_id": pattern},
		}}),
		stage("$facet", bson.M{
			"rows": mongo.Pipeline{
				stage("$skip", (q.Number-1)*q.Size),
				stage("$limit", q.Size),
				stage("$project", bson.M{
					"_id": 1, "source": 1, "canonical_url": 1, "published_at": 1,
					"last_seen_at": 1, "latest_observation_id": 1, "topic_membership.topic_id": 1, "obs": 1,
				}),
			},
			"count": mongo.Pipeline{stage("$count", "n")},
		}),
	)
	cursor, err := r.items.Aggregate(ctx, pipe)
	if err != nil {
		return ItemListResult{}, classify(ctx, "search items", err)
	}
	var facets []struct {
		Rows []struct {
			storedItemRecord `bson:",inline"`
			Obs              *storedItemObs `bson:"obs"`
		} `bson:"rows"`
		Count []struct {
			N int64 `bson:"n"`
		} `bson:"count"`
	}
	if err := cursor.All(ctx, &facets); err != nil {
		return ItemListResult{}, classify(ctx, "decode item search page", err)
	}
	result := ItemListResult{
		Items:  []ItemListRow{},
		Page:   httpserver.PageMeta{Number: q.Number, Size: q.Size},
		Topics: topicOptions,
	}
	if len(facets) > 0 {
		if len(facets[0].Count) > 0 {
			result.Page.TotalItems = facets[0].Count[0].N
		}
		result.Items = make([]ItemListRow, 0, len(facets[0].Rows))
		for _, row := range facets[0].Rows {
			result.Items = append(result.Items, buildItemListRow(row.storedItemRecord, row.Obs, topicNames))
		}
	}
	result.Page.TotalPages = totalPages(result.Page.TotalItems, q.Size)
	return result, nil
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
	items, err := r.evidenceItems(ctx, map[string]string{id: id})
	if err != nil {
		return ItemDetailResult{}, err
	}
	if len(items) == 0 {
		return ItemDetailResult{}, ErrTopicNotFound
	}
	item := items[0]
	var topicName *string
	if item.TopicID != nil && *item.TopicID != "" {
		var scope any
		if namespace != "" {
			scope = namespace
		}
		var topic struct {
			Name         string  `bson:"name"`
			NameOverride *string `bson:"name_override"`
			Analysis     *struct {
				Name *string `bson:"name"`
			} `bson:"analysis"`
		}
		err := r.topics.FindOne(ctx, bson.M{"_id": *item.TopicID, "namespace": scope},
			options.FindOne().SetProjection(bson.M{"name": 1, "name_override": 1, "analysis.name": 1})).Decode(&topic)
		if err == nil {
			resolved := topicDisplayName(topic.NameOverride, topic.Analysis, topic.Name)
			topicName = &resolved
		} else if !errors.Is(err, mongo.ErrNoDocuments) {
			return ItemDetailResult{}, classify(ctx, "find item topic", err)
		}
	}
	return ItemDetailResult{Item: item, TopicName: topicName}, nil
}

// itemTopicScope loads compact topic names for the filter dropdown and, in backtest namespaces, resolves allowed item IDs.
func (r *Repository) itemTopicScope(ctx context.Context, namespace string) ([]TopicOption, map[string]string, []string, error) {
	var scope any
	if namespace != "" {
		scope = namespace
	}
	proj := bson.M{"_id": 1, "name": 1, "name_override": 1, "analysis.name": 1}
	if namespace != "" {
		proj["representative_document_ids"] = 1
		proj["sample_document_ids"] = 1
		proj["engagement.top_document_ids"] = 1
	}
	var rows []struct {
		ID                        string  `bson:"_id"`
		Name                      string  `bson:"name"`
		NameOverride              *string `bson:"name_override"`
		Analysis                  *struct{ Name *string `bson:"name"` } `bson:"analysis"`
		RepresentativeDocumentIDs []string `bson:"representative_document_ids"`
		SampleDocumentIDs         []string `bson:"sample_document_ids"`
		Engagement                *struct {
			TopDocumentIDs []string `bson:"top_document_ids"`
		} `bson:"engagement"`
	}
	if err := r.find(ctx, r.topics, bson.M{"namespace": scope},
		options.Find().SetProjection(proj).SetSort(bson.D{{Key: "last_seen_at", Value: -1}, {Key: "_id", Value: 1}}).SetLimit(maxTopics),
		&rows, "topic options"); err != nil {
		return nil, nil, nil, err
	}
	opts := make([]TopicOption, 0, len(rows))
	names := make(map[string]string, len(rows))
	docIDs := []string{}
	for _, row := range rows {
		display := topicDisplayName(row.NameOverride, row.Analysis, row.Name)
		opts = append(opts, TopicOption{ID: row.ID, Name: display})
		names[row.ID] = display
		if namespace != "" {
			docIDs = append(docIDs, row.RepresentativeDocumentIDs[:min(evidencePerTopic, len(row.RepresentativeDocumentIDs))]...)
			docIDs = append(docIDs, row.SampleDocumentIDs[:min(samplesPerTopic, len(row.SampleDocumentIDs))]...)
			if row.Engagement != nil {
				docIDs = append(docIDs, row.Engagement.TopDocumentIDs...)
			}
		}
	}
	if namespace == "" {
		return opts, names, nil, nil
	}
	itemOf, err := r.documentItems(ctx, docIDs)
	if err != nil {
		return nil, nil, nil, err
	}
	allowed := make([]string, 0, len(itemOf))
	for _, itemID := range itemOf {
		if !slices.Contains(allowed, itemID) {
			allowed = append(allowed, itemID)
		}
	}
	return opts, names, allowed, nil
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

// buildItemListRow merges one content_item projection with its latest observation into a compact table row.
func buildItemListRow(rec storedItemRecord, obs *storedItemObs, topicNames map[string]string) ItemListRow {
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
	if rec.TopicMembership != nil && rec.TopicMembership.TopicID != nil && *rec.TopicMembership.TopicID != "" {
		tid := *rec.TopicMembership.TopicID
		row.TopicID = &tid
		if name, ok := topicNames[tid]; ok {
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

// topicDisplayName chooses the highest-priority human-readable topic name.
func topicDisplayName(override *string, analysis *struct{ Name *string `bson:"name"` }, fallbackName string) string {
	if override != nil && strings.TrimSpace(*override) != "" {
		return *override
	}
	if analysis != nil && analysis.Name != nil && strings.TrimSpace(*analysis.Name) != "" {
		return *analysis.Name
	}
	return fallbackName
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
