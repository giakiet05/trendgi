package remote

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// Readiness classifies a bounded private probe without forwarding private reasons.
func (c *Client) Readiness(ctx context.Context, source model.Source) (model.ServiceStatus, error) {
	base, exists := c.urls[source]
	if !exists {
		return model.ServiceUnreachable, model.ErrScraperNotFound
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, base+"/readyz", nil)
	if err != nil {
		return model.ServiceUnreachable, fmt.Errorf("build readiness probe: %w", err)
	}
	response, err := c.http.Do(req)
	if err != nil {
		return model.ServiceUnreachable, fmt.Errorf("send readiness probe: %w", err)
	}
	defer response.Body.Close()
	data, err := io.ReadAll(io.LimitReader(response.Body, 4097))
	if err != nil {
		return model.ServiceUnreachable, fmt.Errorf("read readiness probe: %w", err)
	}
	var payload struct {
		Status string `json:"status"`
	}
	if len(data) > 4096 || json.Unmarshal(data, &payload) != nil {
		return model.ServiceUnreachable, model.ErrScraperUnavailable
	}
	if response.StatusCode == http.StatusOK && payload.Status == "ready" {
		return model.ServiceReady, nil
	}
	if response.StatusCode == http.StatusServiceUnavailable && payload.Status == "not_ready" {
		return model.ServiceNotReady, nil
	}
	return model.ServiceUnreachable, model.ErrScraperUnavailable
}
