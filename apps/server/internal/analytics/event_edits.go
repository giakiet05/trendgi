package analytics

import (
	"context"
	"errors"
	"net/http"
	"slices"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/storyevents"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Manual actions on one development of a topic (plan v0.9.26 part A).
const (
	// ActionEditEvent replaces the text, day or weight of a development.
	ActionEditEvent ActionKind = "edit_event"
	// ActionDeleteEvent hides a development from every reader.
	ActionDeleteEvent ActionKind = "delete_event"
	// ActionRestoreEvent takes back the last of the two actions above.
	ActionRestoreEvent ActionKind = "restore_event"
)

// MaxEventChars bounds the text of a development, as the Processor does for the ones it records.
const MaxEventChars = 300

// ErrEventNotFound reports a development the topic does not have (any more).
var ErrEventNotFound = errors.New("topic event not found")

// EventValue is what a reader sees of one development, without where it came from.
type EventValue struct {
	Date  *string `json:"date"`
	Text  string  `json:"text"`
	Major bool    `json:"major"`
}

// EventsUpdate is the timeline of a topic after one of these actions.
type EventsUpdate struct {
	ID            string       `json:"id"`
	Events        []StoryEvent `json:"events"`
	DeletedEvents []StoryEvent `json:"deleted_events"`
}

// valid reports whether a user may store the value: 1 to MaxEventChars characters and a real day or none.
func (v EventValue) valid() bool {
	if v.Text == "" || utf8.RuneCountInString(v.Text) > MaxEventChars {
		return false
	}
	if v.Date == nil {
		return true
	}
	_, err := time.Parse(time.DateOnly, *v.Date)
	return err == nil
}

// EditEvent replaces what readers see of one development; the recorded one is kept. Giving it its recorded values again
// takes the edit back.
//
// @param eventID StoryEvent.ID.
// @returns ErrInvalidActionValue, ErrTopicNotFound, ErrEventNotFound, ErrActionConflict for a deleted event or when
// another user changed the timeline at the same time, or a storage error.
func (r *Repository) EditEvent(ctx context.Context, topicID, eventID string, value EventValue) (EventsUpdate, error) {
	value.Text = strings.TrimSpace(value.Text)
	if !value.valid() {
		return EventsUpdate{}, ErrInvalidActionValue
	}
	return r.changeEvent(ctx, topicID, eventID, ActionEditEvent, func(edit storyevents.Edit) (storyevents.Edit, error) {
		if edit.Deleted {
			return edit, ErrActionConflict
		}
		edit.Date, edit.Text, edit.Major = value.Date, value.Text, value.Major
		return edit, nil
	})
}

// DeleteEvent hides one development from readers and from the writer, keeping an earlier edit for when it comes back.
//
// @returns ErrTopicNotFound, ErrEventNotFound, ErrActionConflict when it is already deleted, or a storage error.
func (r *Repository) DeleteEvent(ctx context.Context, topicID, eventID string) (EventsUpdate, error) {
	return r.changeEvent(ctx, topicID, eventID, ActionDeleteEvent, func(edit storyevents.Edit) (storyevents.Edit, error) {
		if edit.Deleted {
			return edit, ErrActionConflict
		}
		edit.Deleted = true
		return edit, nil
	})
}

// RestoreEvent brings a deleted development back as it was before, or gives an edited one its recorded values again.
//
// @returns ErrTopicNotFound, ErrEventNotFound, ErrActionConflict when nobody edited it, or a storage error.
func (r *Repository) RestoreEvent(ctx context.Context, topicID, eventID string) (EventsUpdate, error) {
	return r.changeEvent(ctx, topicID, eventID, ActionRestoreEvent, func(edit storyevents.Edit) (storyevents.Edit, error) {
		switch {
		case edit.Deleted:
			edit.Deleted = false
		case edit.At.IsZero():
			return edit, ErrActionConflict
		default:
			edit.Date, edit.Text, edit.Major = edit.OriginalDate, edit.OriginalText, edit.OriginalMajor
		}
		return edit, nil
	})
}

// changeEvent applies a change to the edit of one development, stores it unless the timeline's edits changed meanwhile,
// and records the action.
//
// @param change Receives the current edit, or one that changes nothing (with a zero time) when there is none.
func (r *Repository) changeEvent(ctx context.Context, topicID, eventID string, action ActionKind,
	change func(storyevents.Edit) (storyevents.Edit, error)) (EventsUpdate, error) {
	raw, err := r.topics.FindOne(ctx, bson.M{"_id": topicID}, options.FindOne().SetProjection(bson.M{"events": 1, storyevents.EditsField: 1})).Raw()
	if errors.Is(err, mongo.ErrNoDocuments) {
		return EventsUpdate{}, ErrTopicNotFound
	}
	if err != nil {
		return EventsUpdate{}, classify(ctx, "find topic events", err)
	}
	var topic struct {
		Events []storyevents.Event `bson:"events"`
		Edits  []storyevents.Edit  `bson:"event_edits"`
	}
	if err := bson.Unmarshal(raw, &topic); err != nil {
		return EventsUpdate{}, classify(ctx, "decode topic events", err)
	}
	at := slices.IndexFunc(topic.Events, func(event storyevents.Event) bool { return event.ID() == eventID })
	if at < 0 {
		return EventsUpdate{}, ErrEventNotFound
	}
	event := topic.Events[at]
	before, edits := storyevents.NewEdit(event), slices.Clone(topic.Edits)
	if i := storyevents.Index(edits, event); i >= 0 {
		before = edits[i]
		edits = slices.Delete(edits, i, i+1)
	}
	after, err := change(before)
	if err != nil {
		return EventsUpdate{}, err
	}
	now := r.now()
	if after.At = now; after.Deleted || after.Changes(event) {
		edits = append(edits, after)
	}
	// Comparing the stored value keeps two users from undoing each other's edit.
	filter, update := bson.M{"_id": topicID, storyevents.EditsField: nil}, bson.M{"$unset": bson.M{storyevents.EditsField: ""}}
	if stored, err := raw.LookupErr(storyevents.EditsField); err == nil {
		filter[storyevents.EditsField] = stored
	}
	if len(edits) > 0 {
		update = bson.M{"$set": bson.M{storyevents.EditsField: edits}}
	}
	result, err := r.topics.UpdateOne(ctx, filter, update)
	if err != nil {
		return EventsUpdate{}, classify(ctx, "store event edit", err)
	}
	if result.MatchedCount == 0 {
		return EventsUpdate{}, ErrActionConflict
	}
	if err := r.recordAction(ctx, storedAction{Subject: ActionSubjectTopic, SubjectID: topicID, Action: action, At: now,
		Before: editState(before), After: editState(after)}); err != nil {
		return EventsUpdate{}, err
	}
	shown, deleted := storyEvents(topic.Events, edits)
	return EventsUpdate{ID: topicID, Events: shown, DeletedEvents: deleted}, nil
}

// editState is what the action history shows of a development before or after an action.
func editState(edit storyevents.Edit) bson.M {
	return bson.M{"date": optionalString(edit.Date), "text": edit.Text, "major": edit.Major, "deleted": edit.Deleted}
}

// storyEvents converts recorded developments and a user's edits for the API, in the recorded order. Neither list is ever
// nil, so the JSON always holds arrays.
//
// @returns the developments readers see, and the deleted ones.
func storyEvents(recorded []storyevents.Event, edits []storyevents.Edit) (shown, deleted []StoryEvent) {
	shown, deleted = make([]StoryEvent, 0, len(recorded)), []StoryEvent{}
	for _, event := range recorded {
		view := StoryEvent{ID: event.ID(), Date: event.Date, Text: event.Text, Major: event.Major, FirstSeenRunID: event.FirstSeenRunID,
			FirstSeenAt: format(event.FirstSeenAt)}
		i := storyevents.Index(edits, event)
		if i < 0 {
			shown = append(shown, view)
			continue
		}
		if edits[i].Changes(event) {
			view.Original = &EventValue{Date: event.Date, Text: event.Text, Major: event.Major}
			view.Date, view.Text, view.Major = edits[i].Date, edits[i].Text, edits[i].Major
		}
		if edits[i].Deleted {
			deleted = append(deleted, view)
		} else {
			shown = append(shown, view)
		}
	}
	return shown, deleted
}

// EditTopicEvent replaces the text, day and weight of one development.
func (h *Handler) EditTopicEvent(c *gin.Context) {
	id, ok := pathID(c)
	if !ok {
		return
	}
	var payload EventValue
	if !decodeClosedJSON(c, &payload) {
		return
	}
	payload.Text = strings.TrimSpace(payload.Text)
	if !payload.valid() {
		writeInvalid(c, "event", "needs a text of 1 to 300 characters and a date as YYYY-MM-DD or null")
		return
	}
	update, err := h.store.EditEvent(c.Request.Context(), id, c.Param("event_id"), payload)
	h.writeEvents(c, update, err, "edit topic event", id)
}

// DeleteTopicEvent hides one development.
func (h *Handler) DeleteTopicEvent(c *gin.Context) {
	if id, ok := pathID(c); ok {
		update, err := h.store.DeleteEvent(c.Request.Context(), id, c.Param("event_id"))
		h.writeEvents(c, update, err, "delete topic event", id)
	}
}

// RestoreTopicEvent takes back the last edit or deletion of one development.
func (h *Handler) RestoreTopicEvent(c *gin.Context) {
	if id, ok := pathID(c); ok {
		update, err := h.store.RestoreEvent(c.Request.Context(), id, c.Param("event_id"))
		h.writeEvents(c, update, err, "restore topic event", id)
	}
}

// writeEvents answers one of the actions above with the new timeline or its error.
func (h *Handler) writeEvents(c *gin.Context, update EventsUpdate, err error, operation, topicID string) {
	if err != nil {
		h.writeActionError(c, err, operation, topicID)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, update)
}
