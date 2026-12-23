// Package topicmigration turns the topics and trends of the pipeline before ADR-0056 into view-only archives.
//
// It is an offline step of `cmd/bootstrap`: stop the Server and the Processor, back the database up, look at a dry
// run, then apply it. Every phase selects only rows it has not converted yet, so an interrupted run can be repeated.
package topicmigration

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Report counts what the migration found and, unless it was a dry run, changed.
type Report struct {
	DryRun bool `json:"dry_run"`
	// Before and After are row counts per collection.
	Before map[string]int64 `json:"before"`
	After  map[string]int64 `json:"after"`
	// Topics and Trends are rows converted to archives; HiddenTopics of them were noise and stay out of public pages.
	Topics       int64 `json:"topics"`
	HiddenTopics int64 `json:"hidden_topics"`
	Trends       int64 `json:"trends"`
	// ClosedTrends were still open; RemovedCandidates never became a trend and are deleted.
	ClosedTrends      int64 `json:"closed_trends"`
	RemovedCandidates int64 `json:"removed_candidates"`
	// NamesKept are trend titles typed by a user that became the topic's name override.
	NamesKept int64 `json:"names_kept"`
	// NameConflicts are topics whose own override differs from the one on their trend; the topic's wins.
	NameConflicts []NameConflict `json:"name_conflicts"`
	// OldAssignments are per-run membership rows replaced by one row per document.
	OldAssignments int64 `json:"old_assignments"`
	// ItemMemberships are content items whose copied `topic_membership` is dropped.
	ItemMemberships int64 `json:"item_memberships"`
}

// NameConflict is one topic named differently by the user in two places.
type NameConflict struct {
	TopicID    string `json:"topic_id"`
	TopicName  string `json:"topic_name"`
	TrendTitle string `json:"trend_title"`
}

// countedCollections are reported before and after.
var countedCollections = []string{"topics", "trends", "topic_assignments", "topic_observations", "topic_analyses", "trend_observations", "trend_analyses"}

// oldTopic selects topics of the previous pipeline: the new one writes `confirmed` on every topic.
var oldTopic = bson.M{"archived_model": bson.M{"$ne": true}, "confirmed": bson.M{"$exists": false}}

// oldTrend selects trends of the previous pipeline: the new one writes `open_reason` on every trend.
var oldTrend = bson.M{"archived_model": bson.M{"$ne": true}, "open_reason": bson.M{"$exists": false}}

// oldAssignment selects per-run membership rows: the new ones carry their namespace.
var oldAssignment = bson.M{"namespace": bson.M{"$exists": false}}

// openStatuses are old trend statuses that were still running.
var openStatuses = map[string]bool{"RISING": true, "STABLE": true, "PEAKED": true, "FALLING": true, "CANDIDATE": true}

// topicRow is the part of an old topic the conversion reads.
type topicRow struct {
	ID               string  `bson:"_id"`
	Namespace        *string `bson:"namespace"`
	Name             string  `bson:"name"`
	NameOverride     *string `bson:"name_override"`
	CreatedByRunID   string  `bson:"created_by_run_id"`
	LastRunID        string  `bson:"last_run_id"`
	Hidden           bson.M  `bson:"hidden"`
	CategoryOverride *struct {
		Value string `bson:"value"`
	} `bson:"category_override"`
	Analysis *struct {
		Name          *string    `bson:"name"`
		Summary       *string    `bson:"summary"`
		KeyPoints     []string   `bson:"key_points"`
		SearchQueries []string   `bson:"search_queries"`
		Scope         *string    `bson:"scope"`
		Domain        *string    `bson:"domain"`
		Flagged       bool       `bson:"flagged"`
		Model         string     `bson:"model"`
		AnalyzedRunID string     `bson:"analyzed_run_id"`
		AnalyzedAt    *time.Time `bson:"analyzed_at"`
	} `bson:"analysis"`
}

// trendRow is the part of an old trend the conversion reads.
type trendRow struct {
	ID             string     `bson:"_id"`
	TopicID        string     `bson:"topic_id"`
	Status         string     `bson:"status"`
	Title          string     `bson:"title"`
	TitleOverride  *string    `bson:"title_override"`
	CreatedAt      time.Time  `bson:"created_at"`
	EndedAt        *time.Time `bson:"ended_at"`
	LastObservedAt *time.Time `bson:"last_observed_at"`
	UpdatedAt      time.Time  `bson:"updated_at"`
	DismissedBy    any        `bson:"dismissed_by"`
	Label          bson.M     `bson:"label"`
	Waves          []struct {
		StartedAt *time.Time `bson:"started_at"`
		PeakAt    *time.Time `bson:"peak_at"`
	} `bson:"waves"`
	Dynamics    bson.M `bson:"dynamics"`
	StoryEvents bson.A `bson:"story_events"`
	Analysis    *struct {
		Title       *string  `bson:"title"`
		Development *string  `bson:"development"`
		Entities    []string `bson:"entities"`
		Sentiment   *string  `bson:"sentiment_choice"`
		Risk        *string  `bson:"risk"`
		Guidance    *struct {
			Marketing        *guidance `bson:"marketing"`
			SocialManagement *guidance `bson:"social_management"`
		} `bson:"guidance"`
	} `bson:"analysis"`
}

// guidance is the advice for one audience, without the class probabilities of the previous pipeline.
type guidance struct {
	Stance    *string  `bson:"stance"`
	Rationale *string  `bson:"rationale"`
	Actions   []string `bson:"actions"`
}

// neverOpened reports a candidate that no run ever turned into a trend and no user touched.
func (t trendRow) neverOpened() bool {
	return t.Status == "CANDIDATE" && len(t.Waves) <= 1 && t.TitleOverride == nil && t.DismissedBy == nil && t.Label == nil
}

// Run converts the previous data model in place.
//
// Topics are finished before any trend is touched, because their analysis is taken from the trends.
//
// @param dryRun counts and compares only; nothing is written.
// @returns the report. Errors: query and write failures; the conversion can then be started again.
func Run(ctx context.Context, database *mongo.Database, dryRun bool) (Report, error) {
	report := Report{DryRun: dryRun, NameConflicts: []NameConflict{}}
	if database == nil {
		return report, errors.New("MongoDB database is required")
	}
	var err error
	if report.Before, err = countRows(ctx, database); err != nil {
		return report, err
	}
	for _, phase := range []struct {
		name string
		run  func(context.Context, *mongo.Database, *Report) error
	}{{"topics", archiveTopics}, {"trends", archiveTrends}, {"assignments", compactAssignments}, {"content items", dropItemMemberships}} {
		if err := phase.run(ctx, database, &report); err != nil {
			return report, fmt.Errorf("migrate %s: %w", phase.name, err)
		}
	}
	report.After, err = countRows(ctx, database)
	return report, err
}

func countRows(ctx context.Context, database *mongo.Database) (map[string]int64, error) {
	counts := make(map[string]int64, len(countedCollections))
	for _, name := range countedCollections {
		count, err := database.Collection(name).CountDocuments(ctx, bson.M{})
		if err != nil {
			return nil, fmt.Errorf("count %s: %w", name, err)
		}
		counts[name] = count
	}
	return counts, nil
}

// archiveTopics marks old topics as view only and moves the analysis of their newest trend onto them.
func archiveTopics(ctx context.Context, database *mongo.Database, report *Report) error {
	topics := database.Collection("topics")
	cursor, err := topics.Find(ctx, oldTopic)
	if err != nil {
		return err
	}
	defer cursor.Close(ctx)
	for cursor.Next(ctx) {
		var topic topicRow
		if err := cursor.Decode(&topic); err != nil {
			return err
		}
		trends, err := trendsOf(ctx, database, topic.ID)
		if err != nil {
			return err
		}
		update := topicUpdate(topic, trends, report)
		report.Topics++
		if report.DryRun {
			continue
		}
		if _, err := topics.UpdateByID(ctx, topic.ID, update); err != nil {
			return fmt.Errorf("topic %s: %w", topic.ID, err)
		}
	}
	return cursor.Err()
}

// trendsOf returns the trends of a topic that were ever open, newest first.
func trendsOf(ctx context.Context, database *mongo.Database, topicID string) ([]trendRow, error) {
	cursor, err := database.Collection("trends").Find(ctx, bson.M{"topic_id": topicID}, options.Find().SetSort(bson.D{{Key: "created_at", Value: -1}, {Key: "_id", Value: 1}}))
	if err != nil {
		return nil, err
	}
	var rows, opened []trendRow
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, err
	}
	for _, row := range rows {
		if !row.neverOpened() {
			opened = append(opened, row)
		}
	}
	return opened, nil
}

// topicUpdate builds the archive of one topic and counts what it kept.
func topicUpdate(topic topicRow, trends []trendRow, report *Report) bson.M {
	set := bson.M{"archived_model": true, "lifecycle_status": "ARCHIVED", "confirmed": topic.CreatedByRunID != topic.LastRunID, "anchor_document_ids": bson.A{}}
	analysis := bson.M{"summary": nil, "key_points": bson.A{}, "search_queries": bson.A{}, "entities": bson.A{}, "selected_posts": bson.A{},
		"marketing": nil, "social_management": nil, "development": nil, "sentiment": nil, "risk": nil, "review_status": nil}
	name, scope, flagged := topic.Name, "", false
	if old := topic.Analysis; old != nil {
		name, scope, flagged = firstText(old.Name, name), firstText(old.Scope, ""), old.Flagged
		set["domain"] = old.Domain
		analysis["summary"], analysis["model"], analysis["analyzed_run_id"], analysis["analyzed_at"] = old.Summary, old.Model, old.AnalyzedRunID, old.AnalyzedAt
		analysis["key_points"], analysis["search_queries"] = nonNil(old.KeyPoints), nonNil(old.SearchQueries)
	}
	if len(trends) > 0 {
		newest := trends[0]
		set["events"], set["dynamics"] = newest.StoryEvents, newest.Dynamics
		if newest.StoryEvents == nil {
			set["events"] = bson.A{}
		}
		if found := newest.Analysis; found != nil {
			analysis["development"], analysis["sentiment"], analysis["risk"], analysis["entities"] = found.Development, found.Sentiment, found.Risk, nonNil(found.Entities)
			if found.Guidance != nil {
				analysis["marketing"], analysis["social_management"] = found.Guidance.Marketing, found.Guidance.SocialManagement
			}
			if found.Sentiment != nil && found.Risk != nil {
				analysis["review_status"] = "OK"
			}
		}
		// Public pages showed an ended event of a general topic under the title of its trend.
		if scope == "GENERAL" && (newest.Status == "ENDED" || openStatuses[newest.Status]) {
			title := newest.Title
			if newest.Analysis != nil {
				title = firstText(newest.Analysis.Title, title)
			}
			name = firstText(&title, name)
		}
	}
	set["name"] = name
	if topic.Analysis != nil {
		set["analysis"] = analysis
	}
	keepUserName(topic, trends, set, report)
	if category := topic.CategoryOverride; category != nil {
		scope, flagged = category.Value, false
	}
	if reason := hiddenReason(scope, flagged); reason != "" && topic.Hidden == nil {
		set["hidden"] = bson.M{"reason": reason, "note": "Hidden by the pipeline migration: the previous pipeline did not treat it as a topic", "at": time.Now().UTC().Truncate(time.Millisecond)}
		report.HiddenTopics++
	}
	return bson.M{"$set": set, "$unset": bson.M{"keywords": "", "coherence": "", "scope": "", "probabilities": "", "flagged": "", "joined_clusters": "",
		"category_override": "", "centroid_before": "", "previous_run_id": "", "last_similarity": "", "last_status": "", "last_evaluated_at": "", "name_lock": ""}}
}

// keepUserName compares the names a user typed on the trends with the one on the topic; neither is lost silently.
func keepUserName(topic topicRow, trends []trendRow, set bson.M, report *Report) {
	own := firstText(topic.NameOverride, "")
	for _, trend := range trends {
		title := firstText(trend.TitleOverride, "")
		if title == "" || title == own {
			continue
		}
		if own == "" {
			own = title
			set["name_override"] = title
			report.NamesKept++
			continue
		}
		report.NameConflicts = append(report.NameConflicts, NameConflict{TopicID: topic.ID, TopicName: own, TrendTitle: title})
	}
}

// hiddenReason maps categories that were kept off the public site to a reason for hiding the topic.
func hiddenReason(scope string, flagged bool) string {
	switch {
	case scope == "COMMERCIAL":
		return "SPAM"
	case flagged || scope == "NOISE" || scope == "CHITCHAT":
		return "OTHER"
	}
	return ""
}

// firstText returns the trimmed value, or the fallback when it is missing or blank.
func firstText(value *string, fallback string) string {
	if value != nil {
		if text := strings.TrimSpace(*value); text != "" {
			return text
		}
	}
	return fallback
}

func nonNil(values []string) []string {
	if values == nil {
		return []string{}
	}
	return values
}

// trendFields are the fields an archived trend keeps; everything else belonged to the previous model.
var trendFields = []string{"topic_id", "namespace", "created_by_run_id", "last_run_id", "updated_at", "dismissed_by", "dismissal", "label"}

// archiveTrends ends open trends, reduces every trend to its figures and deletes candidates that never opened.
func archiveTrends(ctx context.Context, database *mongo.Database, report *Report) error {
	trends := database.Collection("trends")
	cursor, err := trends.Find(ctx, oldTrend)
	if err != nil {
		return err
	}
	defer cursor.Close(ctx)
	for cursor.Next(ctx) {
		var row trendRow
		if err := cursor.Decode(&row); err != nil {
			return err
		}
		if row.neverOpened() {
			report.RemovedCandidates++
			if !report.DryRun {
				if _, err := trends.DeleteOne(ctx, bson.M{"_id": row.ID}); err != nil {
					return fmt.Errorf("candidate %s: %w", row.ID, err)
				}
			}
			continue
		}
		report.Trends++
		if openStatuses[row.Status] {
			report.ClosedTrends++
		}
		if report.DryRun {
			continue
		}
		peak, peakAt, err := peakPosts(ctx, database, row.ID)
		if err != nil {
			return err
		}
		archived := bson.D{{Key: "_id", Value: row.ID}}
		for _, field := range trendFields {
			if value, err := cursor.Current.LookupErr(field); err == nil {
				archived = append(archived, bson.E{Key: field, Value: value})
			}
		}
		started, ended, status, reason := row.CreatedAt, row.EndedAt, row.Status, any(nil)
		if len(row.Waves) > 0 && row.Waves[0].StartedAt != nil {
			started = *row.Waves[0].StartedAt
		}
		if openStatuses[status] {
			status, reason = "ENDED", "ARCHIVED"
		}
		if ended == nil {
			if ended = row.LastObservedAt; ended == nil {
				ended = &row.UpdatedAt
			}
		}
		archived = append(archived, bson.E{Key: "archived_model", Value: true}, bson.E{Key: "status", Value: status}, bson.E{Key: "started_at", Value: started},
			bson.E{Key: "ended_at", Value: ended}, bson.E{Key: "end_reason", Value: reason}, bson.E{Key: "observed_at", Value: row.LastObservedAt},
			bson.E{Key: "posts_24h", Value: 0}, bson.E{Key: "previous_posts_24h", Value: 0}, bson.E{Key: "channels_24h", Value: 0}, bson.E{Key: "sources_24h", Value: bson.M{}},
			bson.E{Key: "peak_posts", Value: peak}, bson.E{Key: "peak_at", Value: peakAt}, bson.E{Key: "low_streak", Value: 0})
		if _, err := trends.ReplaceOne(ctx, bson.M{"_id": row.ID}, archived); err != nil {
			return fmt.Errorf("trend %s: %w", row.ID, err)
		}
	}
	return cursor.Err()
}

// peakPosts returns the highest 24-hour post count the previous pipeline recorded for a trend; 0 when it only
// measured shorter windows.
func peakPosts(ctx context.Context, database *mongo.Database, trendID string) (int64, *time.Time, error) {
	var row struct {
		Items      int64     `bson:"items"`
		ObservedAt time.Time `bson:"observed_at"`
	}
	err := database.Collection("trend_observations").FindOne(ctx, bson.M{"trend_id": trendID, "detection.window_hours": 24},
		options.FindOne().SetSort(bson.D{{Key: "items", Value: -1}, {Key: "observed_at", Value: 1}})).Decode(&row)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return 0, nil, nil
	}
	if err != nil {
		return 0, nil, fmt.Errorf("read peak of trend %s: %w", trendID, err)
	}
	return row.Items, &row.ObservedAt, nil
}

// compactAssignments replaces per-run membership rows by one row per namespace and document, that of its last run.
func compactAssignments(ctx context.Context, database *mongo.Database, report *Report) error {
	assignments := database.Collection("topic_assignments")
	count, err := assignments.CountDocuments(ctx, oldAssignment)
	if err != nil {
		return err
	}
	report.OldAssignments = count
	if report.DryRun || count == 0 {
		return nil
	}
	cursor, err := database.Collection("topics").Find(ctx, bson.M{"archived_model": true}, options.Find().SetProjection(bson.M{"namespace": 1}))
	if err != nil {
		return err
	}
	var topics []struct {
		ID        string  `bson:"_id"`
		Namespace *string `bson:"namespace"`
	}
	if err := cursor.All(ctx, &topics); err != nil {
		return err
	}
	for _, topic := range topics {
		old := bson.M{"topic_id": topic.ID, "namespace": bson.M{"$exists": false}}
		prefix := "live:"
		if topic.Namespace != nil {
			prefix = *topic.Namespace + ":"
		}
		// A document that moved between topics keeps the newest row, whichever topic is converted first.
		merge := bson.M{"into": "topic_assignments", "on": "_id", "whenNotMatched": "insert", "whenMatched": bson.A{
			bson.M{"$replaceWith": bson.M{"$cond": bson.A{bson.M{"$gt": bson.A{"$$new.evaluated_at", "$evaluated_at"}}, "$$new", "$$ROOT"}}}}}
		result, err := assignments.Aggregate(ctx, mongo.Pipeline{
			{{Key: "$match", Value: old}},
			{{Key: "$sort", Value: bson.D{{Key: "evaluated_at", Value: -1}, {Key: "_id", Value: 1}}}},
			{{Key: "$group", Value: bson.M{"_id": "$document_id", "row": bson.M{"$first": "$$ROOT"}}}},
			{{Key: "$project", Value: bson.M{"_id": bson.M{"$concat": bson.A{prefix, "$_id"}}, "namespace": bson.M{"$literal": topic.Namespace},
				"document_id": "$row.document_id", "content_item_id": "$row.content_item_id", "source": "$row.source", "published_at": "$row.published_at",
				"topic_id": "$row.topic_id", "assigned_by": bson.M{"$literal": "CLUSTER"}, "run_id": "$row.run_id", "evaluated_at": "$row.evaluated_at",
				"cluster_topic_id": "$row.topic_id", "cluster_run_id": "$row.run_id", "before": bson.M{"$literal": nil}}}},
			{{Key: "$merge", Value: merge}},
		}, options.Aggregate().SetAllowDiskUse(true))
		if err != nil {
			return fmt.Errorf("compact topic %s: %w", topic.ID, err)
		}
		if err := result.Close(ctx); err != nil {
			return fmt.Errorf("compact topic %s: %w", topic.ID, err)
		}
		if _, err := assignments.DeleteMany(ctx, old); err != nil {
			return fmt.Errorf("remove old rows of topic %s: %w", topic.ID, err)
		}
	}
	// What is left belongs to topics that no longer exist, so nothing can show it.
	if _, err := assignments.DeleteMany(ctx, oldAssignment); err != nil {
		return fmt.Errorf("remove rows without a topic: %w", err)
	}
	return nil
}

// dropItemMemberships removes the copy of the topic kept on content items; `topic_assignments` is the only source.
func dropItemMemberships(ctx context.Context, database *mongo.Database, report *Report) error {
	items, filter := database.Collection("content_items"), bson.M{"topic_membership": bson.M{"$exists": true}}
	if report.DryRun {
		count, err := items.CountDocuments(ctx, filter)
		report.ItemMemberships = count
		return err
	}
	result, err := items.UpdateMany(ctx, filter, bson.M{"$unset": bson.M{"topic_membership": ""}})
	if err != nil {
		return err
	}
	report.ItemMemberships = result.ModifiedCount
	return nil
}
