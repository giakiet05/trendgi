// Package storyevents applies a user's edits to the developments of a topic.
//
// The Processor owns `topics.events` and rewrites the whole array every time it writes the topic. A user's edits live
// next to it in `topics.event_edits`, which only the server writes, so no run can overwrite them. Every reader applies
// the edits on top of the recorded events (ADR-0059); the Processor has the same rule in `processing/event_edits.py`.
package storyevents

import (
	"crypto/sha256"
	"encoding/hex"
	"slices"
	"time"
)

// EditsField is the topic field holding the edits. The Processor reads it and never writes it.
const EditsField = "event_edits"

// Event is one element of `topics.events` as the Processor writes it.
type Event struct {
	Date           *string   `bson:"date"`
	Text           string    `bson:"text"`
	Major          bool      `bson:"major"`
	FirstSeenRunID string    `bson:"first_seen_run_id"`
	FirstSeenAt    time.Time `bson:"first_seen_at"`
}

// ID identifies an event by the run that recorded it and its recorded text, because stored events have no key.
func (e Event) ID() string {
	sum := sha256.Sum256([]byte(e.FirstSeenRunID + "\x00" + e.Text))
	return hex.EncodeToString(sum[:8])
}

// Edit is one element of `topics.event_edits`: what readers see instead of a recorded event.
type Edit struct {
	// FirstSeenRunID and OriginalText name the recorded event; its other values are kept to take the edit back and for the
	// Processor's event check.
	FirstSeenRunID string  `bson:"first_seen_run_id"`
	OriginalText   string  `bson:"original_text"`
	OriginalDate   *string `bson:"original_date"`
	OriginalMajor  bool    `bson:"original_major"`
	// Date, Text and Major replace the recorded values; they equal them when the event was only deleted.
	Date  *string `bson:"date"`
	Text  string  `bson:"text"`
	Major bool    `bson:"major"`
	// Deleted hides the event from every reader.
	Deleted bool      `bson:"deleted"`
	At      time.Time `bson:"at"`
}

// NewEdit returns an edit of the event that changes nothing yet and has no time.
func NewEdit(event Event) Edit {
	return Edit{FirstSeenRunID: event.FirstSeenRunID, OriginalText: event.Text, OriginalDate: event.Date, OriginalMajor: event.Major,
		Date: event.Date, Text: event.Text, Major: event.Major}
}

// Changes reports whether the edit replaces any value of the event, apart from deleting it.
func (e Edit) Changes(event Event) bool {
	return e.Text != event.Text || e.Major != event.Major || !SameDate(e.Date, event.Date)
}

// SameDate compares two optional days.
func SameDate(a, b *string) bool {
	if a == nil || b == nil {
		return a == b
	}
	return *a == *b
}

// Index returns the position of the event's edit, or -1 when nobody edited it.
func Index(edits []Edit, event Event) int {
	return slices.IndexFunc(edits, func(edit Edit) bool {
		return edit.FirstSeenRunID == event.FirstSeenRunID && edit.OriginalText == event.Text
	})
}

// Apply returns the events readers see: edited ones with their new values, deleted ones left out, in the stored order.
func Apply(events []Event, edits []Edit) []Event {
	shown := make([]Event, 0, len(events))
	for _, event := range events {
		if i := Index(edits, event); i >= 0 {
			if edits[i].Deleted {
				continue
			}
			event.Date, event.Text, event.Major = edits[i].Date, edits[i].Text, edits[i].Major
		}
		shown = append(shown, event)
	}
	return shown
}

// Latest returns the text of the event with the latest day, the last recorded one when several share it or none has a
// day; nil without events. It is the sentence shown under a topic's name.
func Latest(events []Event) *string {
	day := func(event Event) string {
		if event.Date == nil {
			return ""
		}
		return *event.Date
	}
	var latest *Event
	for i := range events {
		if latest == nil || day(events[i]) >= day(*latest) {
			latest = &events[i]
		}
	}
	if latest == nil {
		return nil
	}
	return &latest.Text
}
