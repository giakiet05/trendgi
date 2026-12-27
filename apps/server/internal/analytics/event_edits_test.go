package analytics

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// TestEventRoutes checks validation and error mapping of the timeline actions over HTTP.
func TestEventRoutes(t *testing.T) {
	gin.SetMode(gin.TestMode)
	const path = "/api/v1/admin/analytics/topics/topic-1/events/e1"
	for _, tc := range []struct {
		name, method, path, body string
		store                    fakeReader
		status                   int
		contains                 string
	}{
		{"edit", http.MethodPut, path, `{"date":"2026-12-01","text":" Mưa lớn ","major":true}`, fakeReader{}, 200, `"text":"Mưa lớn"`},
		{"no day", http.MethodPut, path, `{"date":null,"text":"Mưa","major":false}`, fakeReader{}, 200, `"date":null`},
		{"impossible day", http.MethodPut, path, `{"date":"2026-02-31","text":"Mưa","major":false}`, fakeReader{}, 422, "event"},
		{"empty text", http.MethodPut, path, `{"date":null,"text":"  ","major":false}`, fakeReader{}, 422, "event"},
		{"long text", http.MethodPut, path, `{"date":null,"text":"` + strings.Repeat("ă", 301) + `","major":false}`, fakeReader{}, 422, "event"},
		{"unknown field", http.MethodPut, path, `{"text":"Mưa","deleted":true}`, fakeReader{}, 400, "MALFORMED_REQUEST"},
		{"delete", http.MethodDelete, path, "", fakeReader{}, 200, `"deleted_events":[]`},
		{"delete missing", http.MethodDelete, path, "", fakeReader{err: ErrEventNotFound}, 404, "TOPIC_EVENT_NOT_FOUND"},
		{"restore", http.MethodPost, path + "/restore", "", fakeReader{}, 200, `"id":"topic-1"`},
		{"restore untouched", http.MethodPost, path + "/restore", "", fakeReader{err: ErrActionConflict}, 409, "ANALYTICS_ACTION_CONFLICT"},
	} {
		handler, err := NewHandler(tc.store, slog.New(slog.NewTextHandler(io.Discard, nil)))
		if err != nil {
			t.Fatal(err)
		}
		router := gin.New()
		if err := handler.RegisterRoutes(router.Group("/api/v1/admin/analytics")); err != nil {
			t.Fatal(err)
		}
		recorder := httptest.NewRecorder()
		router.ServeHTTP(recorder, httptest.NewRequest(tc.method, tc.path, strings.NewReader(tc.body)))
		if recorder.Code != tc.status || !strings.Contains(recorder.Body.String(), tc.contains) {
			t.Errorf("%s: %d %s", tc.name, recorder.Code, recorder.Body.String())
		}
	}
}

// TestEventEditsAgainstMongo walks one development through edit, delete and both restores, and checks that the recorded
// events never change, that a run rewriting them loses nothing, and that every step is in the history.
func TestEventEditsAgainstMongo(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	ctx := context.Background()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	database := client.Database(fmt.Sprintf("analytics_events_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() { _ = database.Drop(ctx); _ = client.Disconnect(ctx) })
	base := time.Date(2026, 12, 27, 8, 0, 0, 0, time.UTC)
	recorded := bson.A{
		bson.M{"date": "2026-12-01", "text": "Vé mở bán", "major": false, "first_seen_run_id": "r1", "first_seen_at": base},
		bson.M{"date": "2026-12-02", "text": "Vé giá 51 triệu", "major": true, "first_seen_run_id": "r1", "first_seen_at": base}}
	if _, err := database.Collection("topics").InsertOne(ctx, bson.M{"_id": "topic-x", "name": "x", "created_at": base, "last_seen_at": base, "namespace": nil,
		"analysis": bson.M{"summary": "s", "development": "Vé giá 51 triệu", "analyzed_at": base}, "events": recorded}); err != nil {
		t.Fatal(err)
	}
	repository, err := NewRepository(database)
	if err != nil {
		t.Fatal(err)
	}
	repository.now = func() time.Time { return base }
	topic := func() Topic {
		t.Helper()
		snapshot, err := repository.Snapshot(ctx, "")
		if err != nil || len(snapshot.Topics) != 1 {
			t.Fatalf("snapshot: %v %+v", err, snapshot)
		}
		return snapshot.Topics[0]
	}
	first := topic()
	if len(first.Events) != 2 || first.Events[1].Original != nil || first.DeletedEvents == nil || len(first.DeletedEvents) != 0 {
		t.Fatalf("untouched timeline: %+v", first)
	}
	id := first.Events[1].ID
	day := "2026-12-03"
	fixed := EventValue{Date: &day, Text: " Vé giá 5,1 triệu ", Major: false}

	if _, err := repository.EditEvent(ctx, "missing", id, fixed); !errors.Is(err, ErrTopicNotFound) {
		t.Fatalf("missing topic: %v", err)
	}
	if _, err := repository.EditEvent(ctx, "topic-x", "nope", fixed); !errors.Is(err, ErrEventNotFound) {
		t.Fatalf("missing event: %v", err)
	}
	if _, err := repository.RestoreEvent(ctx, "topic-x", id); !errors.Is(err, ErrActionConflict) {
		t.Fatalf("restore untouched: %v", err)
	}
	update, err := repository.EditEvent(ctx, "topic-x", id, fixed)
	if err != nil || len(update.Events) != 2 || update.Events[1].Text != "Vé giá 5,1 triệu" {
		t.Fatalf("edit: %v %+v", err, update)
	}
	edited := topic()
	if event := edited.Events[1]; event.ID != id || event.Text != "Vé giá 5,1 triệu" || *event.Date != day || event.Major ||
		event.Original == nil || event.Original.Text != "Vé giá 51 triệu" || *edited.Analysis.Development != "Vé giá 5,1 triệu" {
		t.Fatalf("edited: %+v %s", event, *edited.Analysis.Development)
	}

	// A run writes the whole array again, with one more development.
	if _, err := database.Collection("topics").UpdateOne(ctx, bson.M{"_id": "topic-x"}, bson.M{"$set": bson.M{"events": append(recorded,
		bson.M{"date": nil, "text": "Vé bán hết", "major": false, "first_seen_run_id": "r2", "first_seen_at": base})}}); err != nil {
		t.Fatal(err)
	}
	if after := topic(); len(after.Events) != 3 || after.Events[1].Text != "Vé giá 5,1 triệu" {
		t.Fatalf("a run must not undo an edit: %+v", after.Events)
	}

	if _, err := repository.DeleteEvent(ctx, "topic-x", id); err != nil {
		t.Fatal(err)
	}
	if _, err := repository.DeleteEvent(ctx, "topic-x", id); !errors.Is(err, ErrActionConflict) {
		t.Fatalf("delete twice: %v", err)
	}
	if _, err := repository.EditEvent(ctx, "topic-x", id, fixed); !errors.Is(err, ErrActionConflict) {
		t.Fatalf("edit deleted: %v", err)
	}
	if gone := topic(); len(gone.Events) != 2 || len(gone.DeletedEvents) != 1 || gone.DeletedEvents[0].Text != "Vé giá 5,1 triệu" ||
		*gone.Analysis.Development != "Vé mở bán" {
		t.Fatalf("deleted: %+v %s", gone.DeletedEvents, *gone.Analysis.Development)
	}
	if update, err = repository.RestoreEvent(ctx, "topic-x", id); err != nil || update.Events[1].Text != "Vé giá 5,1 triệu" {
		t.Fatalf("undelete keeps the edit: %v %+v", err, update)
	}
	if update, err = repository.RestoreEvent(ctx, "topic-x", id); err != nil || update.Events[1].Text != "Vé giá 51 triệu" || update.Events[1].Original != nil {
		t.Fatalf("back to the recorded event: %v %+v", err, update)
	}
	var stored bson.M
	if err := database.Collection("topics").FindOne(ctx, bson.M{"_id": "topic-x"}).Decode(&stored); err != nil {
		t.Fatal(err)
	}
	if _, left := stored["event_edits"]; left {
		t.Fatalf("no edit left, no field: %+v", stored["event_edits"])
	}
	actions, err := repository.ListActions(ctx, "topic-x")
	if err != nil || len(actions) != 4 {
		t.Fatalf("history: %v %+v", err, actions)
	}
}
