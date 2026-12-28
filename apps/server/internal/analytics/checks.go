package analytics

import (
	"context"
	"errors"
	"net/http"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// maxTopicChecks bounds the review history of one topic.
const maxTopicChecks = 50

// TopicRemoval tells why REVIEW_TOPICS took a topic down.
type TopicRemoval struct {
	// Reason is OFF_MATTER (its posts are about something else) or DUPLICATE (merged into Into).
	Reason string `json:"reason"`
	// Into is the topic that took over the posts; null for OFF_MATTER.
	Into *string `json:"into"`
	At   string  `json:"at"`
}

// TopicCheck is one question REVIEW_TOPICS asked about a topic, and what came of it.
type TopicCheck struct {
	ID string `json:"id"`
	// Kind is MATTER (is the topic still about its matter) or PAIR (are two topics one story),
	// or NAME (the same question, raised by their names right after they were named).
	Kind string `json:"kind"`
	At   string `json:"at"`
	// Outcome is KEPT, REMOVED or WATCH for MATTER; MERGED, DIFFERENT or UNSURE for PAIR and NAME;
	// HELD for NAME when a user decided something about one of the topics, so nothing was merged; FAILED when no answer came.
	Outcome string `json:"outcome"`
	// Signals tell why a MATTER check was made, e.g. CLUSTER_DROPPED, SCHEDULED or PENDING; IDENTICAL_NAME on a NAME
	// check means both topics had the same name and the LLM was not asked.
	Signals []string `json:"signals"`
	// Probabilities holds the model's probability of each answer.
	Probabilities map[string]float64 `json:"probabilities"`
	// Sampled and Posts describe the posts read in a MATTER check, Similarity and Shared the closeness of a pair.
	Sampled    *int64   `json:"sampled"`
	Posts      *int64   `json:"posts"`
	Similarity *float64 `json:"similarity"`
	Shared     *float64 `json:"shared"`
	// Other is the second topic of a pair; Survivor tells whether this topic is the one that survives a merge: the wider of the two, or the older.
	Other    *CheckedTopic `json:"other"`
	Survivor bool          `json:"survivor"`
	// UndoneAt is set after an admin brought the topic back.
	UndoneAt *string `json:"undone_at"`
}

// CheckedTopic names the other topic of a pair.
type CheckedTopic struct {
	ID   string `json:"id"`
	Name string `json:"name"`
}

// storedRemoval is `topics.removed` as the Processor writes it.
type storedRemoval struct {
	Reason  string    `bson:"reason"`
	Into    *string   `bson:"into"`
	CheckID string    `bson:"check_id"`
	RunID   string    `bson:"run_id"`
	At      time.Time `bson:"at"`
}

// storedCheck is one `topic_checks` document.
type storedCheck struct {
	ID            string             `bson:"_id"`
	Kind          string             `bson:"kind"`
	RunID         string             `bson:"run_id"`
	TopicID       string             `bson:"topic_id"`
	OtherTopicID  *string            `bson:"other_topic_id"`
	EvaluatedAt   time.Time          `bson:"evaluated_at"`
	Outcome       string             `bson:"outcome"`
	Signals       []string           `bson:"signals"`
	Probabilities map[string]float64 `bson:"probabilities"`
	Sampled       *int64             `bson:"sampled"`
	Posts         *int64             `bson:"posts"`
	Similarity    *float64           `bson:"similarity"`
	Shared        *float64           `bson:"shared"`
	UndoneAt      *time.Time         `bson:"undone_at"`
}

// topicRemoval maps the stored state to the API shape.
func topicRemoval(stored *storedRemoval) *TopicRemoval {
	if stored == nil {
		return nil
	}
	return &TopicRemoval{Reason: stored.Reason, Into: stored.Into, At: format(stored.At)}
}

// ListTopicChecks returns the newest checks of a topic first, from either side of a pair.
//
// @returns the checks (empty when none), or a classified database error.
func (r *Repository) ListTopicChecks(ctx context.Context, topicID string) ([]TopicCheck, error) {
	var stored []storedCheck
	if err := r.find(ctx, r.checks, bson.M{"$or": bson.A{bson.M{"topic_id": topicID}, bson.M{"other_topic_id": topicID}}},
		options.Find().SetSort(bson.D{{Key: "evaluated_at", Value: -1}, {Key: "_id", Value: 1}}).SetLimit(maxTopicChecks), &stored, "topic checks"); err != nil {
		return nil, err
	}
	others := map[string]string{}
	ids := bson.A{}
	for _, check := range stored {
		if check.OtherTopicID != nil {
			ids = append(ids, check.TopicID, *check.OtherTopicID)
		}
	}
	if len(ids) > 0 {
		var topics []storedTopic
		if err := r.find(ctx, r.topics, bson.M{"_id": bson.M{"$in": ids}}, options.Find().SetProjection(bson.M{"name": 1, "name_override": 1}), &topics, "checked topics"); err != nil {
			return nil, err
		}
		for _, topic := range topics {
			others[topic.ID] = topic.displayName()
		}
	}
	checks := make([]TopicCheck, 0, len(stored))
	for _, row := range stored {
		check := TopicCheck{ID: row.ID, Kind: row.Kind, At: format(row.EvaluatedAt), Outcome: row.Outcome, Signals: orEmpty(row.Signals),
			Probabilities: orEmptyMap(row.Probabilities), Sampled: row.Sampled, Posts: row.Posts, Similarity: row.Similarity, Shared: row.Shared,
			Survivor: row.TopicID == topicID, UndoneAt: optionalTime(row.UndoneAt)}
		if row.OtherTopicID != nil {
			other := *row.OtherTopicID
			if !check.Survivor {
				other = row.TopicID
			}
			check.Other = &CheckedTopic{ID: other, Name: others[other]}
		}
		checks = append(checks, check)
	}
	return checks, nil
}

// ReinstateTopic brings back a topic REVIEW_TOPICS took down or merged, and records a `reinstate` action.
//
// A merge gives the topic its posts, developments and moved trend back, and the survivor the matter it had before. Trends that ended stay ended: the next run
// opens a new one if the topic is still hot. The topic is marked `review_locked`, so no later run removes it again.
//
// The topic itself is changed after its posts, so an attempt that stops halfway can be repeated.
//
// @returns ErrTopicNotFound; ErrActionConflict when the topic is not removed, or its survivor was merged further
// and has to be reinstated first; or a storage error.
func (r *Repository) ReinstateTopic(ctx context.Context, topicID string) error {
	var topic storedTopic
	err := r.topics.FindOne(ctx, bson.M{"_id": topicID}, options.FindOne().SetProjection(bson.M{"removed": 1, "lifecycle_status": 1})).Decode(&topic)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return ErrTopicNotFound
	}
	if err != nil {
		return classify(ctx, "read removed topic", err)
	}
	removed := topic.Removed
	if removed == nil {
		return ErrActionConflict
	}
	if removed.Into != nil {
		if err := r.moveBack(ctx, topicID, *removed); err != nil {
			return err
		}
	}
	now := r.now()
	result, err := r.topics.UpdateOne(ctx, bson.M{"_id": topicID, "removed.check_id": removed.CheckID},
		bson.M{"$set": bson.M{"lifecycle_status": "ACTIVE", "review_locked": true}, "$unset": bson.M{"removed": "", "check": ""}})
	if err != nil {
		return classify(ctx, "reinstate topic", err)
	}
	if result.MatchedCount == 0 {
		return ErrActionConflict
	}
	if _, err := r.checks.UpdateOne(ctx, bson.M{"_id": removed.CheckID}, bson.M{"$set": bson.M{"undone_at": now}}); err != nil {
		return classify(ctx, "mark topic check undone", err)
	}
	return r.recordAction(ctx, storedAction{Subject: ActionSubjectTopic, SubjectID: topicID, Action: ActionReinstate, Reason: &removed.Reason,
		Before: bson.M{"removed": removed, "lifecycle_status": topic.LifecycleStatus},
		After:  bson.M{"removed": nil, "lifecycle_status": "ACTIVE", "review_locked": true}, At: now})
}

// moveBack returns everything a merge moved, mirroring `move_back` in the Processor's storage/topic_checks.py.
func (r *Repository) moveBack(ctx context.Context, topicID string, removed storedRemoval) error {
	survivor, movedBy := *removed.Into, removed.CheckID
	merged, err := r.topics.CountDocuments(ctx, bson.M{"_id": survivor, "removed.into": bson.M{"$type": "string"}})
	if err != nil {
		return classify(ctx, "read surviving topic", err)
	}
	if merged > 0 {
		return ErrActionConflict
	}
	back := bson.M{"$set": bson.M{"topic_id": topicID}, "$unset": bson.M{"moved_from": "", "moved_by": ""}}
	moved := bson.M{"topic_id": survivor, "moved_by": movedBy}
	for _, change := range []struct {
		collection *mongo.Collection
		filter     bson.M
		update     bson.M
	}{
		{r.assignments, moved, back},
		{r.assignments, bson.M{"cluster_topic_id": survivor, "cluster_moved_by": movedBy}, bson.M{"$set": bson.M{"cluster_topic_id": topicID}, "$unset": bson.M{"cluster_moved_by": ""}}},
		{r.runDocuments, bson.M{"run_id": removed.RunID, "topic_id": survivor, "moved_by": movedBy}, back},
		{r.trends, moved, back},
		{r.topics, bson.M{"_id": survivor}, bson.M{"$pull": bson.M{"events": bson.M{"moved_by": movedBy}}}},
	} {
		if _, err := change.collection.UpdateMany(ctx, change.filter, change.update); err != nil {
			return classify(ctx, "move merged "+change.collection.Name()+" back", err)
		}
	}
	return r.restoreMatter(ctx, survivor, movedBy)
}

// restoreMatter gives the survivor of a merge the matter it had before, unless the matter changed again since or
// another topic that led to the wider matter is still merged into it.
func (r *Repository) restoreMatter(ctx context.Context, survivor, checkID string) error {
	var check struct {
		RunID  string `bson:"run_id"`
		Before string `bson:"matter_before"`
		After  string `bson:"matter_after"`
	}
	err := r.checks.FindOne(ctx, bson.M{"_id": checkID}).Decode(&check)
	if errors.Is(err, mongo.ErrNoDocuments) || (err == nil && check.Before == "") {
		return nil
	}
	if err != nil {
		return classify(ctx, "read merge check", err)
	}
	others, err := r.checks.CountDocuments(ctx, bson.M{"_id": bson.M{"$ne": checkID}, "topic_id": survivor, "run_id": check.RunID,
		"matter_after": check.After, "undone_at": nil})
	if err != nil {
		return classify(ctx, "count merges of the survivor", err)
	}
	if others > 0 {
		return nil
	}
	if _, err := r.topics.UpdateOne(ctx, bson.M{"_id": survivor, "matter": check.After}, bson.M{"$set": bson.M{"matter": check.Before}}); err != nil {
		return classify(ctx, "restore matter of the survivor", err)
	}
	return nil
}

// ListTopicChecks returns what REVIEW_TOPICS asked about one topic, newest first.
func (h *Handler) ListTopicChecks(c *gin.Context) {
	topicID, ok := pathID(c)
	if !ok {
		return
	}
	checks, err := h.store.ListTopicChecks(c.Request.Context(), topicID)
	if err != nil {
		h.writeActionError(c, err, "list topic checks", topicID)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, checks)
}

// ReinstateTopic brings back a topic REVIEW_TOPICS took down or merged; 409 when it is not removed.
func (h *Handler) ReinstateTopic(c *gin.Context) {
	topicID, ok := pathID(c)
	if !ok {
		return
	}
	if err := h.store.ReinstateTopic(c.Request.Context(), topicID); err != nil {
		h.writeActionError(c, err, "reinstate topic", topicID)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, gin.H{"topic_id": topicID})
}
