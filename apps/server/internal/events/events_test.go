package events

import (
	"bufio"
	"context"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
)

// TestPublishFansOutAndMarksSlowClients queues events for every client and flags a full queue for resync.
func TestPublishFansOutAndMarksSlowClients(t *testing.T) {
	hub := NewHub(slog.New(slog.NewTextHandler(io.Discard, nil)))
	a, stopA := hub.subscribe()
	b, stopB := hub.subscribe()
	defer stopB()
	hub.Publish(Event{Type: TypePipelineRun, ID: "r1"})
	if got := <-a.events; got.ID != "r1" {
		t.Fatalf("a got %+v", got)
	}
	if got := <-b.events; got.ID != "r1" {
		t.Fatalf("b got %+v", got)
	}
	for range subscriberBuffer + 1 {
		hub.Publish(Event{Type: TypeScraperRun})
	}
	if !a.lost.Load() || len(a.events) != subscriberBuffer {
		t.Fatalf("a full queue must be marked lost: lost=%v queued=%d", a.lost.Load(), len(a.events))
	}
	stopA()
	if hub.Subscribers() != 1 {
		t.Fatalf("unsubscribe left %d subscribers", hub.Subscribers())
	}
}

// TestHandlerStreamsEventsAndHeartbeats checks headers, the ready event, a published event and a heartbeat.
func TestHandlerStreamsEventsAndHeartbeats(t *testing.T) {
	gin.SetMode(gin.TestMode)
	hub := NewHub(slog.New(slog.NewTextHandler(io.Discard, nil)))
	router := gin.New()
	router.GET("/events", hub.Handler(50*time.Millisecond))
	server := httptest.NewServer(router)
	defer server.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	request, _ := http.NewRequestWithContext(ctx, http.MethodGet, server.URL+"/events", nil)
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.Header.Get("Content-Type") != "text/event-stream" || response.Header.Get("X-Accel-Buffering") != "no" {
		t.Fatalf("headers = %v", response.Header)
	}
	lines := bufio.NewScanner(response.Body)
	next := func(prefix string) string {
		for lines.Scan() {
			if strings.HasPrefix(lines.Text(), prefix) {
				return lines.Text()
			}
		}
		t.Fatalf("stream ended before %q: %v", prefix, lines.Err())
		return ""
	}
	if got := next("data:"); got != `data: {"type":"ready"}` {
		t.Fatalf("first event = %s", got)
	}
	for hub.Subscribers() == 0 {
		time.Sleep(5 * time.Millisecond)
	}
	hub.Publish(Event{Type: TypePipelineRun, ID: "r1", Status: "RUNNING"})
	if got := next("data:"); got != `data: {"type":"pipeline.run","id":"r1","status":"RUNNING"}` {
		t.Fatalf("event = %s", got)
	}
	if got := next(":"); got != ": ping" {
		t.Fatalf("heartbeat = %s", got)
	}
	cancel()
	deadline := time.Now().Add(2 * time.Second)
	for hub.Subscribers() != 0 && time.Now().Before(deadline) {
		time.Sleep(10 * time.Millisecond)
	}
	if hub.Subscribers() != 0 {
		t.Fatal("a closed client must unsubscribe")
	}
}
