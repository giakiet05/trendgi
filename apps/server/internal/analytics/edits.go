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
	// ActionRename sets or clears a user-written topic name or trend title.
	ActionRename ActionKind = "rename"
	// ActionReanalyze asks the next run to call the LLM again for the subject.
	ActionReanalyze ActionKind = "reanalyze"
)

// MaxNameChars bounds a user-written topic name or trend title.
const MaxNameChars = 160

// Stored fields written by these actions. The Processor never writes them, so a later LLM analysis
// cannot overwrite a user's name; it reads and clears only the reanalysis request.
const (
	topicNameField  = "name_override"
	trendTitleField = "title_override"
	reanalyzeField  = "reanalyze_requested_at"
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

// subjectCollection returns the collection, missing-error and rename field of a subject.
func (r *Repository) subjectCollection(subject ActionSubject) (collection *mongo.Collection, field string, missing error) {
	if subject == ActionSubjectTrend {
		return r.trends, trendTitleField, ErrTrendNotFound
	}
	return r.topics, topicNameField, ErrTopicNotFound
}

// Rename sets (value non-nil) or clears a user-written topic name or trend title and records a `rename` action.
//
// @returns ErrInvalidActionValue for an empty or too long name, a not-found error, or a storage error.
func (r *Repository) Rename(ctx context.Context, subject ActionSubject, id string, value *string) (NameUpdate, error) {
	if value != nil {
		trimmed := strings.TrimSpace(*value)
		if trimmed == "" || utf8.RuneCountInString(trimmed) > MaxNameChars {
			return NameUpdate{}, ErrInvalidActionValue
		}
		value = &trimmed
	}
	collection, field, missing := r.subjectCollection(subject)
	update := bson.M{"$unset": bson.M{field: ""}}
	if value != nil {
		update = bson.M{"$set": bson.M{field: *value}}
	}
	var previous bson.M
	err := collection.FindOneAndUpdate(ctx, bson.M{"_id": id}, update,
		options.FindOneAndUpdate().SetProjection(bson.M{field: 1}).SetReturnDocument(options.Before)).Decode(&previous)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return NameUpdate{}, missing
	}
	if err != nil {
		return NameUpdate{}, classify(ctx, "rename", err)
	}
	if err := r.recordAction(ctx, storedAction{Subject: subject, SubjectID: id, Action: ActionRename, At: r.now(),
		Before: bson.M{field: previous[field]}, After: bson.M{field: optionalString(value)}}); err != nil {
		return NameUpdate{}, err
	}
	return NameUpdate{ID: id, Override: value}, nil
}

// RequestReanalysis flags a topic or trend so the next run analyzes it again, skipping the reuse check.
func (r *Repository) RequestReanalysis(ctx context.Context, subject ActionSubject, id string) (ReanalysisUpdate, error) {
	collection, _, missing := r.subjectCollection(subject)
	now := r.now()
	result, err := collection.UpdateOne(ctx, bson.M{"_id": id}, bson.M{"$set": bson.M{reanalyzeField: now}})
	if err != nil {
		return ReanalysisUpdate{}, classify(ctx, "request reanalysis", err)
	}
	if result.MatchedCount == 0 {
		return ReanalysisUpdate{}, missing
	}
	if err := r.recordAction(ctx, storedAction{Subject: subject, SubjectID: id, Action: ActionReanalyze, At: now,
		Before: bson.M{}, After: bson.M{reanalyzeField: now}}); err != nil {
		return ReanalysisUpdate{}, err
	}
	return ReanalysisUpdate{ID: id, RequestedAt: format(now)}, nil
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

// renameRequest is `{name}` for topics and `{title}` for trends; null clears the user value.
type renameRequest struct {
	Name  *string `json:"name"`
	Title *string `json:"title"`
}

// rename returns the handler for one subject.
func (h *Handler) rename(subject ActionSubject) gin.HandlerFunc {
	return func(c *gin.Context) {
		id, ok := pathID(c)
		if !ok {
			return
		}
		var payload renameRequest
		if !decodeClosedJSON(c, &payload) {
			return
		}
		value, field := payload.Name, "name"
		if subject == ActionSubjectTrend {
			value, field = payload.Title, "title"
		}
		if value != nil && (strings.TrimSpace(*value) == "" || utf8.RuneCountInString(strings.TrimSpace(*value)) > MaxNameChars) {
			writeInvalid(c, field, "must be 1 to 160 characters, or null to use the generated name")
			return
		}
		update, err := h.store.Rename(c.Request.Context(), subject, id, value)
		if err != nil {
			h.writeActionError(c, err, "rename", id)
			return
		}
		httpserver.WriteSuccess(c, http.StatusOK, update)
	}
}

// reanalyze returns the handler for one subject; any request body is ignored.
func (h *Handler) reanalyze(subject ActionSubject) gin.HandlerFunc {
	return func(c *gin.Context) {
		id, ok := pathID(c)
		if !ok {
			return
		}
		update, err := h.store.RequestReanalysis(c.Request.Context(), subject, id)
		if err != nil {
			h.writeActionError(c, err, "request reanalysis", id)
			return
		}
		httpserver.WriteSuccess(c, http.StatusOK, update)
	}
}
