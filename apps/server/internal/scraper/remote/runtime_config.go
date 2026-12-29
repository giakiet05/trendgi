package remote

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"math"
	"net/http"
	"strings"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// RuntimeDefaults reads a bounded, closed numeric/boolean projection from the scraper.
// Unknown fields, incomplete settings, identity mismatches, and invalid numbers
// return ErrScraperUnavailable; caller cancellation retains its identity.
func (c *Client) RuntimeDefaults(ctx context.Context, source model.Source) (map[string]any, error) {
	if !source.IsValid() {
		return nil, model.ErrScraperNotFound
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, c.urls[source]+"/internal/runtime-config", nil)
	if err != nil {
		return nil, fmt.Errorf("build runtime config request: %w", err)
	}
	response, err := c.http.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		return nil, fmt.Errorf("fetch runtime defaults: %w", model.ErrScraperUnavailable)
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, 4097))
	if err != nil || len(body) > 4096 || response.StatusCode != http.StatusOK {
		return nil, model.ErrScraperUnavailable
	}
	var payload struct {
		Source   model.Source               `json:"source"`
		Defaults map[string]json.RawMessage `json:"defaults"`
	}
	decoder := json.NewDecoder(bytes.NewReader(body))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&payload) != nil || decoder.Decode(new(any)) != io.EOF || payload.Source != source {
		return nil, model.ErrScraperUnavailable
	}
	fields := runtimeFields(source)
	if len(payload.Defaults) != len(fields) {
		return nil, model.ErrScraperUnavailable
	}
	result := make(map[string]any, len(fields))
	for _, field := range fields {
		if field == "download_images" || field == "fetch_transcript" || field == "fetch_comments" {
			var value *bool
			if json.Unmarshal(payload.Defaults[field], &value) != nil || value == nil {
				return nil, model.ErrScraperUnavailable
			}
			result[field] = *value
			continue
		}
		var number *float64
		if json.Unmarshal(payload.Defaults[field], &number) != nil || number == nil || math.IsNaN(*number) || math.IsInf(*number, 0) {
			return nil, model.ErrScraperUnavailable
		}
		value := *number
		allowsZero := strings.Contains(field, "delay") || field == "captcha_reload_rounds" || (source == model.SourceNews && field == "item_limit_per_feed")
		integer := field == "seed_item_limit" || field == "keyword_item_limit" || field == "worker_count" || field == "captcha_reload_rounds" || field == "item_limit_per_feed" || field == "comments_per_target" || field == "comments_per_post"
		if value < 0 || (!allowsZero && value == 0) || (integer && math.Trunc(value) != value) {
			return nil, model.ErrScraperUnavailable
		}
		result[field] = value
	}
	if (source == model.SourceTikTok || source == model.SourceFacebook) && result["target_delay_min_seconds"].(float64) > result["target_delay_max_seconds"].(float64) {
		return nil, model.ErrScraperUnavailable
	}
	return result, nil
}

// runtimeFields lists every required operational field for one source response.
func runtimeFields(source model.Source) []string {
	common := []string{"seed_item_limit", "keyword_item_limit", "seed_timeout_seconds", "keyword_timeout_seconds", "poll_timeout_seconds"}
	switch source {
	case model.SourceThreads:
		return append(common, "target_delay_seconds", "download_images")
	case model.SourceTikTok:
		return append(common, "target_delay_min_seconds", "target_delay_max_seconds", "download_images", "fetch_transcript", "captcha_reload_rounds")
	case model.SourceYouTube:
		return append(common, "request_timeout_seconds", "target_delay_seconds", "download_images", "fetch_transcript", "fetch_comments", "comments_per_target", "comments_per_post")
	case model.SourceNews:
		return []string{"request_timeout_seconds", "worker_count", "item_limit_per_feed"}
	case model.SourceFacebook:
		return append(common, "target_delay_min_seconds", "target_delay_max_seconds", "download_images")
	default:
		return nil
	}
}
