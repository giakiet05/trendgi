package analytics

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Manual edit actions of v0.5 round 4.
const (
	// ActionRename sets or clears a user-written topic name.
	ActionRename ActionKind = "rename"
	// ActionReanalyze asks the next run to call the LLM again for the topic.
	ActionReanalyze ActionKind = "reanalyze"
)

// MaxNameChars bounds a user-written topic name.
const MaxNameChars = 160

// Stored fields written by these actions. The Processor never writes them, so a later LLM analysis
// cannot overwrite a user's name; it reads and clears only the reanalysis request.
const (
	topicNameField = "name_override"
	reanalyzeField = "reanalyze_requested_at"
)

// NameUpdate is the result of a rename: the user-written value, or null when cleared.
type NameUpdate struct {
	ID       string  `json:"id"`
	Override *string `json:"override"`
}

// ReanalysisUpdate is the result of a reanalysis request.
type ReanalysisUpdate struct {
	ID          string `json:"id"`
	RequestedAt string `json:"requested_at"`
}

// Rename sets (value non-nil) or clears a user-written topic name and records a `rename` action.
//
// @returns ErrInvalidActionValue for an empty or too long name, ErrTopicNotFound, or a storage error.
func (r *Repository) Rename(ctx context.Context, topicID string, value *string) (NameUpdate, error) {
	if value != nil {
		trimmed := strings.TrimSpace(*value)
		if trimmed == "" || utf8.RuneCountInString(trimmed) > MaxNameChars {
			return NameUpdate{}, ErrInvalidActionValue
		}
		value = &trimmed
	}
	update := bson.M{"$unset": bson.M{topicNameField: ""}}
	if value != nil {
		update = bson.M{"$set": bson.M{topicNameField: *value}}
	}
	var previous bson.M
	err := r.topics.FindOneAndUpdate(ctx, bson.M{"_id": topicID}, update,
		options.FindOneAndUpdate().SetProjection(bson.M{topicNameField: 1}).SetReturnDocument(options.Before)).Decode(&previous)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return NameUpdate{}, ErrTopicNotFound
	}
	if err != nil {
		return NameUpdate{}, classify(ctx, "rename topic", err)
	}
	if err := r.recordAction(ctx, storedAction{Subject: ActionSubjectTopic, SubjectID: topicID, Action: ActionRename, At: r.now(),
		Before: bson.M{topicNameField: previous[topicNameField]}, After: bson.M{topicNameField: optionalString(value)}}); err != nil {
		return NameUpdate{}, err
	}
	return NameUpdate{ID: topicID, Override: value}, nil
}

// RequestReanalysis flags a topic so the next run writes its content again, skipping the reuse check.
func (r *Repository) RequestReanalysis(ctx context.Context, topicID string) (ReanalysisUpdate, error) {
	now := r.now()
	result, err := r.topics.UpdateOne(ctx, bson.M{"_id": topicID}, bson.M{"$set": bson.M{reanalyzeField: now}})
	if err != nil {
		return ReanalysisUpdate{}, classify(ctx, "request reanalysis", err)
	}
	if result.MatchedCount == 0 {
		return ReanalysisUpdate{}, ErrTopicNotFound
	}
	if err := r.recordAction(ctx, storedAction{Subject: ActionSubjectTopic, SubjectID: topicID, Action: ActionReanalyze, At: now,
		Before: bson.M{}, After: bson.M{reanalyzeField: now}}); err != nil {
		return ReanalysisUpdate{}, err
	}
	return ReanalysisUpdate{ID: topicID, RequestedAt: format(now)}, nil
}

// optionalString stores nil as null.
func optionalString(value *string) any {
	if value == nil {
		return nil
	}
	return *value
}

// optionalTime formats a stored time pointer for the API.
func optionalTime(value *time.Time) *string {
	if value == nil {
		return nil
	}
	text := format(*value)
	return &text
}

// renameRequest is the closed body of `PUT /topics/:id/name`; null clears the user's name.
type renameRequest struct {
	Name *string `json:"name"`
}

// RenameTopic sets or clears the user-written name of a topic.
func (h *Handler) RenameTopic(c *gin.Context) {
	id, ok := pathID(c)
	if !ok {
		return
	}
	var payload renameRequest
	if !decodeClosedJSON(c, &payload) {
		return
	}
	if payload.Name != nil && (strings.TrimSpace(*payload.Name) == "" || utf8.RuneCountInString(strings.TrimSpace(*payload.Name)) > MaxNameChars) {
		writeInvalid(c, "name", "must be 1 to 160 characters, or null to use the generated name")
		return
	}
	update, err := h.store.Rename(c.Request.Context(), id, payload.Name)
	if err != nil {
		h.writeActionError(c, err, "rename", id)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, update)
}

// ReanalyzeTopic asks the next run to write a topic's content again; any request body is ignored.
func (h *Handler) ReanalyzeTopic(c *gin.Context) {
	id, ok := pathID(c)
	if !ok {
		return
	}
	update, err := h.store.RequestReanalysis(c.Request.Context(), id)
	if err != nil {
		h.writeActionError(c, err, "request reanalysis", id)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, update)
}
