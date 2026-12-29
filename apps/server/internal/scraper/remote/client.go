// Package remote implements the private scraper HTTP control adapter.
package remote

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/google/uuid"
)

// Client sends bounded requests to a fixed set of configured scraper services.
type Client struct {
	urls map[model.Source]string
	http *http.Client
}

// NewClient validates HTTP service URLs and creates a timeout-bounded client.
// Redirects are rejected so commands cannot be forwarded to an unrelated host.
func NewClient(urls map[model.Source]string, timeout time.Duration) (*Client, error) {
	if timeout <= 0 {
		return nil, errors.New("scraper request timeout must be positive")
	}
	baseURLs := make(map[model.Source]string, 5)
	for _, source := range model.Sources() {
		raw := urls[source]
		u, err := url.Parse(raw)
		if err != nil || u == nil || (u.Scheme != "http" && u.Scheme != "https") || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
			return nil, fmt.Errorf("invalid %s scraper URL", source)
		}
		baseURLs[source] = strings.TrimRight(raw, "/")
	}
	return &Client{urls: baseURLs, http: &http.Client{Timeout: timeout, CheckRedirect: func(_ *http.Request, _ []*http.Request) error { return http.ErrUseLastResponse }}}, nil
}

// channelPayload serializes only source-specific seed settings.
type channelPayload struct {
	Group            *string  `json:"group,omitempty"`
	PublisherID      string   `json:"publisher_id,omitempty"`
	RSSIndexURL      *string  `json:"rss_index_url,omitempty"`
	FeedURLs         []string `json:"feed_urls,omitempty"`
	DefaultTimezone  *string  `json:"default_timezone,omitempty"`
	FeedPathPrefixes []string `json:"feed_path_prefixes,omitempty"`
}

// targetPayload carries a discriminated complete seed or keyword definition.
type targetPayload struct {
	Kind          string          `json:"kind"`
	TargetKey     string          `json:"target_key,omitempty"`
	DisplayName   string          `json:"display_name,omitempty"`
	ChannelConfig *channelPayload `json:"channel_config,omitempty"`
	Query         string          `json:"query,omitempty"`
}

// optionsPayload omits unspecified overrides so scraper environment defaults apply.
type optionsPayload struct {
	SeedItemLimit         *int     `json:"seed_item_limit,omitempty"`
	DownloadImages        *bool    `json:"download_images,omitempty"`
	FetchTranscript       *bool    `json:"fetch_transcript,omitempty"`
	FetchComments         *bool    `json:"fetch_comments,omitempty"`
	CommentsPerTarget     *int     `json:"comments_per_target,omitempty"`
	CommentsPerPost       *int     `json:"comments_per_post,omitempty"`
	KeywordItemLimit      *int     `json:"keyword_item_limit,omitempty"`
	SeedTimeoutSeconds    *float64 `json:"seed_timeout_seconds,omitempty"`
	KeywordTimeoutSeconds *float64 `json:"keyword_timeout_seconds,omitempty"`
	PollTimeoutSeconds    *float64 `json:"poll_timeout_seconds,omitempty"`
	RequestTimeoutSeconds *float64 `json:"request_timeout_seconds,omitempty"`
	TargetDelaySeconds    *float64 `json:"target_delay_seconds,omitempty"`
	TargetDelayMinSeconds *float64 `json:"target_delay_min_seconds,omitempty"`
	TargetDelayMaxSeconds *float64 `json:"target_delay_max_seconds,omitempty"`
	CaptchaReloadRounds   *int     `json:"captcha_reload_rounds,omitempty"`
	WorkerCount           *int     `json:"worker_count,omitempty"`
	ItemLimitPerFeed      *int     `json:"item_limit_per_feed,omitempty"`
}

// commandPayload is independent of MongoDB and public API DTO representations.
type commandPayload struct {
	CommandID string          `json:"command_id"`
	Targets   []targetPayload `json:"targets"`
	Options   *optionsPayload `json:"options,omitempty"`
}

// Submit sends one immutable command and returns its accepted/replayed snapshot.
func (c *Client) Submit(ctx context.Context, source model.Source, commandID string, input model.PollInput) (model.PollSnapshot, error) {
	payload := commandPayload{CommandID: commandID, Targets: make([]targetPayload, 0, len(input.Targets))}
	for _, target := range input.Targets {
		item := targetPayload{Kind: target.Kind, TargetKey: target.TargetKey, DisplayName: target.DisplayName, Query: target.Query}
		if v := target.ChannelConfig; v != nil {
			item.ChannelConfig = &channelPayload{Group: v.Group, PublisherID: v.PublisherID, RSSIndexURL: v.RSSIndexURL, FeedURLs: v.FeedURLs, DefaultTimezone: v.DefaultTimezone, FeedPathPrefixes: v.FeedPathPrefixes}
		}
		payload.Targets = append(payload.Targets, item)
	}
	if v := input.Options; v != nil {
		payload.Options = &optionsPayload{SeedItemLimit: v.SeedItemLimit, KeywordItemLimit: v.KeywordItemLimit, SeedTimeoutSeconds: v.SeedTimeoutSeconds, KeywordTimeoutSeconds: v.KeywordTimeoutSeconds, PollTimeoutSeconds: v.PollTimeoutSeconds, RequestTimeoutSeconds: v.RequestTimeoutSeconds, TargetDelaySeconds: v.TargetDelaySeconds, TargetDelayMinSeconds: v.TargetDelayMinSeconds, TargetDelayMaxSeconds: v.TargetDelayMaxSeconds, WorkerCount: v.WorkerCount, ItemLimitPerFeed: v.ItemLimitPerFeed}
		payload.Options.DownloadImages = v.DownloadImages
		payload.Options.CaptchaReloadRounds = v.CaptchaReloadRounds
		payload.Options.FetchTranscript = v.FetchTranscript
		payload.Options.FetchComments = v.FetchComments
		payload.Options.CommentsPerTarget = v.CommentsPerTarget
		payload.Options.CommentsPerPost = v.CommentsPerPost
	}
	body, err := json.Marshal(payload)
	if err != nil {
		return model.PollSnapshot{}, fmt.Errorf("encode poll command: %w", err)
	}
	snapshot, err := c.request(ctx, source, http.MethodPost, "/internal/polls", body)
	if err == nil && snapshot.CommandID != commandID {
		return model.PollSnapshot{}, fmt.Errorf("submit returned another command: %w", model.ErrScraperUnavailable)
	}
	return snapshot, err
}

// Get fetches one poll and rejects a response belonging to another poll ID.
func (c *Client) Get(ctx context.Context, source model.Source, pollID string) (model.PollSnapshot, error) {
	snapshot, err := c.request(ctx, source, http.MethodGet, "/internal/polls/"+url.PathEscape(pollID), nil)
	if err == nil && snapshot.PollID != pollID {
		return model.PollSnapshot{}, fmt.Errorf("get returned another poll: %w", model.ErrScraperUnavailable)
	}
	return snapshot, err
}

// Control delivers one durable intent and verifies the returned poll identity.
func (c *Client) Control(ctx context.Context, source model.Source, pollID, action string, revision int64) (model.PollSnapshot, error) {
	body, err := json.Marshal(struct {
		Action   string `json:"action"`
		Revision int64  `json:"control_revision"`
	}{action, revision})
	if err != nil {
		return model.PollSnapshot{}, fmt.Errorf("encode poll control: %w", err)
	}
	snapshot, err := c.request(ctx, source, http.MethodPut, "/internal/polls/"+url.PathEscape(pollID)+"/control", body)
	if err == nil && snapshot.PollID != pollID {
		return model.PollSnapshot{}, model.ErrScraperUnavailable
	}
	return snapshot, err
}

// request limits response size and accepts only known private response shapes.
// Remote error text is deliberately excluded from returned errors and logs.
func (c *Client) request(ctx context.Context, source model.Source, method, path string, body []byte) (model.PollSnapshot, error) {
	base, exists := c.urls[source]
	if !exists {
		return model.PollSnapshot{}, model.ErrScraperNotFound
	}
	req, err := http.NewRequestWithContext(ctx, method, base+path, bytes.NewReader(body))
	if err != nil {
		return model.PollSnapshot{}, fmt.Errorf("build poll request: %w", err)
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	response, err := c.http.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return model.PollSnapshot{}, ctx.Err()
		}
		return model.PollSnapshot{}, fmt.Errorf("send private poll request: %w", errors.Join(model.ErrScraperUnavailable, err))
	}
	defer response.Body.Close()
	data, err := io.ReadAll(io.LimitReader(response.Body, (1<<20)+1))
	if err != nil {
		return model.PollSnapshot{}, fmt.Errorf("read private poll response: %w", errors.Join(model.ErrScraperUnavailable, err))
	}
	if len(data) > 1<<20 {
		return model.PollSnapshot{}, fmt.Errorf("private poll response exceeds size limit: %w", model.ErrScraperUnavailable)
	}
	if response.StatusCode != http.StatusOK && (method != http.MethodPost || response.StatusCode != http.StatusAccepted) {
		var failure struct {
			Detail struct {
				Code string `json:"code"`
			} `json:"detail"`
		}
		if json.Unmarshal(data, &failure) == nil {
			code := failure.Detail.Code
			if method == http.MethodPut && response.StatusCode == 409 && code == "CONTROL_CONFLICT" {
				return model.PollSnapshot{}, model.ErrControlConflict
			}
			if response.StatusCode == 404 && code == "POLL_NOT_FOUND" {
				return model.PollSnapshot{}, model.ErrPollNotFound
			}
			if method == http.MethodPost && ((response.StatusCode == 409 && (code == "SCRAPER_BUSY" || code == "COMMAND_ID_REUSED")) || (response.StatusCode == 422 && code == "INVALID_TARGET") || (response.StatusCode == 503 && code == "SCRAPER_NOT_READY")) {
				return model.PollSnapshot{}, &model.PollRejection{Code: code}
			}
		}
		return model.PollSnapshot{}, fmt.Errorf("private poll HTTP status %d: %w", response.StatusCode, model.ErrScraperUnavailable)
	}
	var snapshot model.PollSnapshot
	if err := json.Unmarshal(data, &snapshot); err != nil {
		return model.PollSnapshot{}, fmt.Errorf("decode private poll snapshot: %w", errors.Join(model.ErrScraperUnavailable, err))
	}
	if !validSnapshot(snapshot, source) {
		return model.PollSnapshot{}, fmt.Errorf("invalid private poll snapshot: %w", model.ErrScraperUnavailable)
	}
	return snapshot, nil
}

// validSnapshot validates identity, execution state, timestamps, and counters.
func validSnapshot(s model.PollSnapshot, source model.Source) bool {
	poll, pollErr := uuid.Parse(s.PollID)
	command, commandErr := uuid.Parse(s.CommandID)
	if pollErr != nil || commandErr != nil || poll.Version() != 7 || command.Version() != 7 || poll.Variant() != uuid.RFC4122 || command.Variant() != uuid.RFC4122 || poll.String() != s.PollID || command.String() != s.CommandID || s.Source != source || s.AcceptedAt.IsZero() {
		return false
	}
	if (!s.State.IsValid() || s.State == model.RunUnknown) || s.SnapshotRevision < 0 || s.ControlRevision < 0 {
		return false
	}
	if s.State == model.RunRunning && s.StartedAt == nil {
		return false
	}
	if (s.State == model.RunCompleted || s.State == model.RunFailed || s.State == model.RunCancelled) && s.FinishedAt == nil {
		return false
	}
	if s.State == model.RunCompleted && s.Result == nil {
		return false
	}
	if s.Result != nil {
		r := s.Result
		if r.HealthStatus != "HEALTHY" && r.HealthStatus != "DEGRADED" && r.HealthStatus != "DOWN" {
			return false
		}
		if r.TargetsRequested < 0 || r.TargetsFailed < 0 || r.TargetsNotAttempted < 0 || r.TargetsFailed+r.TargetsNotAttempted > r.TargetsRequested || r.ItemsPublished < 0 {
			return false
		}
		if !validMediaCounts(r.MediaCounts) {
			return false
		}
	}
	if s.Progress != nil && (s.Progress.ItemsPublished < 0 || !validMediaCounts(s.Progress.MediaCounts)) {
		return false
	}
	return true
}

// validMediaCounts rejects negative archive counts and impossible reference totals.
func validMediaCounts(c model.MediaCounts) bool {
	for _, value := range []*int64{c.MediaDiscovered, c.MediaStored, c.MediaFailed, c.MediaBytesStored, c.ItemsMediaIncomplete} {
		if value != nil && *value < 0 {
			return false
		}
	}
	if c.MediaDiscovered != nil && c.MediaStored != nil && c.MediaFailed != nil {
		return *c.MediaStored <= *c.MediaDiscovered && *c.MediaFailed <= *c.MediaDiscovered-*c.MediaStored
	}
	return true
}
