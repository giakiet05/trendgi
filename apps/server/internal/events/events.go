// Package events pushes change notices to the dashboard over Server-Sent Events (plan v0.6 round 2, ADR-0022).
//
// An event only says that something changed ("pipeline run X"); the dashboard then reads the current state
// through the REST API, which stays the single source of data. One server process serves every client, so
// the hub is in memory and needs no broker.
package events

import (
	"encoding/json"
	"fmt"
	"log/slog"
	"net/http"
	"sync"
	"sync/atomic"
	"time"

	"github.com/gin-gonic/gin"
)

// Event types. The dashboard maps each one to the queries it invalidates.
const (
	TypePipelineRun      = "pipeline.run"
	TypePipelineSchedule = "pipeline.schedule"
	TypePipelineConfig   = "pipeline.config"
	TypePipelineBacktest = "pipeline.backtest"
	TypeAnalytics        = "analytics"
	TypeScraperRun       = "scraper.run"
	TypeScraperConfig    = "scraper.config"
	TypeRunLog           = "run.log"
	// TypeBackupRun and TypeBackupSettings announce backup runs and settings (plan v0.8 section 3.14).
	TypeBackupRun      = "backup.run"
	TypeBackupSettings = "backup.settings"
	// TypeNotifySettings announces notification settings updates (plan v0.9 section 3.16).
	TypeNotifySettings = "notify.settings"
	// TypeResync tells a client that it missed events and should reload everything it shows.
	TypeResync = "resync"
)

// Event is one change notice; fields other than Type are optional hints for narrower invalidation.
type Event struct {
	Type   string `json:"type"`
	ID     string `json:"id,omitempty"`
	Source string `json:"source,omitempty"`
	Status string `json:"status,omitempty"`
}

// Publisher sends change notices; implementations must not block the caller.
type Publisher interface {
	Publish(Event)
}

// Nop discards every event; tests and wiring without SSE use it.
type Nop struct{}

// Publish discards the event.
func (Nop) Publish(Event) {}

// subscriberBuffer bounds the events queued for one slow client before it is told to resync.
const subscriberBuffer = 64

// subscriber is one connected client.
type subscriber struct {
	events chan Event
	// lost is set when an event could not be queued; the client then gets one resync event.
	lost atomic.Bool
}

// Hub fans events out to every connected client.
type Hub struct {
	logger      *slog.Logger
	mu          sync.Mutex
	subscribers map[*subscriber]struct{}
}

// NewHub returns an empty hub.
func NewHub(logger *slog.Logger) *Hub {
	return &Hub{logger: logger, subscribers: map[*subscriber]struct{}{}}
}

// Publish queues the event for every client without blocking; a full queue marks that client for a resync.
func (h *Hub) Publish(event Event) {
	h.mu.Lock()
	defer h.mu.Unlock()
	for s := range h.subscribers {
		select {
		case s.events <- event:
		default:
			s.lost.Store(true)
		}
	}
}

// Subscribers returns the number of connected clients.
func (h *Hub) Subscribers() int {
	h.mu.Lock()
	defer h.mu.Unlock()
	return len(h.subscribers)
}

// Subscribe attaches an internal consumer to the hub and returns its read-only channel and unsubscribe function.
func (h *Hub) Subscribe() (<-chan Event, func()) {
	s, stop := h.subscribe()
	return s.events, stop
}

// subscribe registers a client and returns it with its unsubscribe function.
func (h *Hub) subscribe() (*subscriber, func()) {
	s := &subscriber{events: make(chan Event, subscriberBuffer)}
	h.mu.Lock()
	h.subscribers[s] = struct{}{}
	h.mu.Unlock()
	return s, func() {
		h.mu.Lock()
		delete(h.subscribers, s)
		h.mu.Unlock()
	}
}

// Handler streams events to one client until it disconnects.
//
// It sends a retry hint, a `ready` event, then every event as `data: <json>`, and a comment line every
// heartbeat so proxies (nginx, Cloudflare Tunnel) keep the idle connection open.
func (h *Hub) Handler(heartbeat time.Duration) gin.HandlerFunc {
	return func(c *gin.Context) {
		flusher, ok := c.Writer.(http.Flusher)
		if !ok {
			c.Status(http.StatusInternalServerError)
			return
		}
		header := c.Writer.Header()
		header.Set("Content-Type", "text/event-stream")
		header.Set("Cache-Control", "no-cache")
		header.Set("Connection", "keep-alive")
		header.Set("X-Accel-Buffering", "no")
		c.Status(http.StatusOK)
		s, unsubscribe := h.subscribe()
		defer unsubscribe()
		h.logger.InfoContext(c.Request.Context(), "event stream opened", "subscribers", h.Subscribers())
		if !write(c, flusher, "retry: 3000\n\n") || !send(c, flusher, Event{Type: "ready"}) {
			return
		}
		ticker := time.NewTicker(heartbeat)
		defer ticker.Stop()
		for {
			select {
			case <-c.Request.Context().Done():
				return
			case event := <-s.events:
				if s.lost.CompareAndSwap(true, false) {
					event = Event{Type: TypeResync}
				}
				if !send(c, flusher, event) {
					return
				}
			case <-ticker.C:
				if s.lost.CompareAndSwap(true, false) && !send(c, flusher, Event{Type: TypeResync}) {
					return
				}
				if !write(c, flusher, ": ping\n\n") {
					return
				}
			}
		}
	}
}

// send writes one event as a `data:` frame.
func send(c *gin.Context, flusher http.Flusher, event Event) bool {
	data, err := json.Marshal(event)
	if err != nil {
		return false
	}
	return write(c, flusher, fmt.Sprintf("data: %s\n\n", data))
}

// write sends raw text and flushes it; false when the client is gone.
func write(c *gin.Context, flusher http.Flusher, text string) bool {
	if _, err := c.Writer.WriteString(text); err != nil {
		return false
	}
	flusher.Flush()
	return true
}
