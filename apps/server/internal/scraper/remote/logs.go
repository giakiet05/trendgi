package remote

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// pollLogLimit is the page size asked from a scraper; it matches the scraper's maximum.
const pollLogLimit = 1000

// pollLogResponse is the private `GET /internal/polls/{id}/logs` body.
type pollLogResponse struct {
	PollID  string `json:"poll_id"`
	Entries []struct {
		Seq       int64          `json:"seq"`
		At        time.Time      `json:"at"`
		Level     string         `json:"level"`
		Logger    string         `json:"logger"`
		Message   string         `json:"message"`
		Fields    map[string]any `json:"fields"`
		Exception *string        `json:"exception"`
	} `json:"entries"`
}

// Logs reads up to one page of a poll's log lines after sequence number `after` (ADR-0021).
func (c *Client) Logs(ctx context.Context, source model.Source, pollID string, after int64) ([]runlogs.ScraperLine, error) {
	base, exists := c.urls[source]
	if !exists {
		return nil, model.ErrScraperNotFound
	}
	query := url.Values{"after": {strconv.FormatInt(after, 10)}, "limit": {strconv.Itoa(pollLogLimit)}}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, base+"/internal/polls/"+url.PathEscape(pollID)+"/logs?"+query.Encode(), nil)
	if err != nil {
		return nil, fmt.Errorf("build poll log request: %w", err)
	}
	response, err := c.http.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		return nil, fmt.Errorf("send poll log request: %w", errors.Join(model.ErrScraperUnavailable, err))
	}
	defer response.Body.Close()
	// Lines are bounded on the scraper (message 2,000, trace 8,000 characters), so 8 MiB covers a full page.
	data, err := io.ReadAll(io.LimitReader(response.Body, (8<<20)+1))
	if err != nil || len(data) > 8<<20 {
		return nil, fmt.Errorf("read poll log response: %w", errors.Join(model.ErrScraperUnavailable, err))
	}
	if response.StatusCode == http.StatusNotFound {
		return nil, model.ErrPollNotFound
	}
	if response.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("poll log HTTP status %d: %w", response.StatusCode, model.ErrScraperUnavailable)
	}
	var body pollLogResponse
	if err := json.Unmarshal(data, &body); err != nil {
		return nil, fmt.Errorf("decode poll log response: %w", errors.Join(model.ErrScraperUnavailable, err))
	}
	if body.PollID != pollID {
		return nil, fmt.Errorf("poll log response belongs to another poll: %w", model.ErrScraperUnavailable)
	}
	lines := make([]runlogs.ScraperLine, 0, len(body.Entries))
	previous := after
	for _, entry := range body.Entries {
		if entry.Seq <= previous || entry.Level == "" || entry.At.IsZero() {
			return nil, fmt.Errorf("invalid poll log entry: %w", model.ErrScraperUnavailable)
		}
		previous = entry.Seq
		lines = append(lines, runlogs.ScraperLine{Seq: entry.Seq, At: entry.At, Level: entry.Level, Logger: entry.Logger,
			Message: entry.Message, Fields: entry.Fields, Exception: entry.Exception})
	}
	return lines, nil
}
