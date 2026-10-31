// Package scraperhttp exposes the scraper module through HTTP and JSON.
package scraperhttp

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/scraper"
)

// replaceConfigRequest represents the complete config replacement body.
// Pointer fields preserve the difference between required false or zero values
// and omitted fields.
type replaceConfigRequest struct {
	ExpectedRevision *int64          `json:"expected_revision"`
	IsEnabled        *bool           `json:"is_enabled"`
	Schedule         json.RawMessage `json:"schedule"`
	RuntimeOverrides json.RawMessage `json:"runtime_overrides"`
}

// schedulePayload represents the public schedule object in replacement requests.
type schedulePayload struct {
	IsEnabled       *bool   `json:"is_enabled"`
	Timezone        *string `json:"timezone"`
	AnchorTime      *string `json:"anchor_time"`
	IntervalMinutes *int    `json:"interval_minutes"`
}

// runtimeOverridesPayload represents the shared request and response JSON shape.
type runtimeOverridesPayload struct {
	SeedItemLimit         *int     `json:"seed_item_limit,omitempty"`
	KeywordItemLimit      *int     `json:"keyword_item_limit,omitempty"`
	SeedTimeoutSeconds    *float64 `json:"seed_timeout_seconds,omitempty"`
	KeywordTimeoutSeconds *float64 `json:"keyword_timeout_seconds,omitempty"`
	PollTimeoutSeconds    *float64 `json:"poll_timeout_seconds,omitempty"`
	RequestTimeoutSeconds *float64 `json:"request_timeout_seconds,omitempty"`
	TargetDelaySeconds    *float64 `json:"target_delay_seconds,omitempty"`
	TargetDelayMinSeconds *float64 `json:"target_delay_min_seconds,omitempty"`
	TargetDelayMaxSeconds *float64 `json:"target_delay_max_seconds,omitempty"`
	WorkerCount           *int     `json:"worker_count,omitempty"`
	ItemLimitPerFeed      *int     `json:"item_limit_per_feed,omitempty"`
}

// configResponse represents one scraper configuration in the public API.
type configResponse struct {
	Source           scraper.Source           `json:"source"`
	IsEnabled        bool                     `json:"is_enabled"`
	Schedule         scheduleResponse         `json:"schedule"`
	RuntimeOverrides *runtimeOverridesPayload `json:"runtime_overrides"`
	Revision         int64                    `json:"revision"`
	CreatedAt        string                   `json:"created_at"`
	UpdatedAt        string                   `json:"updated_at"`
}

// scheduleResponse represents a validated schedule in the public API.
type scheduleResponse struct {
	IsEnabled       bool   `json:"is_enabled"`
	Timezone        string `json:"timezone"`
	AnchorTime      string `json:"anchor_time"`
	IntervalMinutes int    `json:"interval_minutes"`
}

// requestValidationError identifies a required HTTP request field that is absent.
type requestValidationError struct {
	Field   string
	Message string
}

// Error returns the request field and validation failure description.
func (e *requestValidationError) Error() string {
	return fmt.Sprintf("%s: %s", e.Field, e.Message)
}

// decodeReplacement validates required transport fields and builds service input.
func (r replaceConfigRequest) decodeReplacement() (int64, scraper.ConfigReplacement, error) {
	if r.ExpectedRevision == nil {
		return 0, scraper.ConfigReplacement{}, newRequestValidationError("expected_revision", "is required")
	}
	if r.IsEnabled == nil {
		return 0, scraper.ConfigReplacement{}, newRequestValidationError("is_enabled", "is required")
	}
	if len(r.Schedule) == 0 {
		return 0, scraper.ConfigReplacement{}, newRequestValidationError("schedule", "is required")
	}
	if len(r.RuntimeOverrides) == 0 {
		return 0, scraper.ConfigReplacement{}, newRequestValidationError("runtime_overrides", "is required")
	}

	schedule, err := decodeSchedule(r.Schedule)
	if err != nil {
		return 0, scraper.ConfigReplacement{}, err
	}
	overrides, err := decodeRuntimeOverrides(r.RuntimeOverrides)
	if err != nil {
		return 0, scraper.ConfigReplacement{}, err
	}

	return *r.ExpectedRevision, scraper.ConfigReplacement{
		IsEnabled:        *r.IsEnabled,
		Schedule:         schedule,
		RuntimeOverrides: overrides,
	}, nil
}

// decodeSchedule strictly decodes the required schedule object.
func decodeSchedule(raw json.RawMessage) (scraper.Schedule, error) {
	var payload schedulePayload
	if err := httpserver.DecodeJSONObject(raw, &payload); err != nil {
		if errors.Is(err, httpserver.ErrMalformedJSON) {
			return scraper.Schedule{}, &httpserver.JSONTypeError{Field: "schedule"}
		}
		return scraper.Schedule{}, prefixJSONFieldError(err, "schedule")
	}
	return payload.toModel()
}

// toModel validates required schedule fields and builds the domain schedule.
func (p schedulePayload) toModel() (scraper.Schedule, error) {
	if p.IsEnabled == nil {
		return scraper.Schedule{}, newRequestValidationError("schedule.is_enabled", "is required")
	}
	if p.Timezone == nil {
		return scraper.Schedule{}, newRequestValidationError("schedule.timezone", "is required")
	}
	if p.AnchorTime == nil {
		return scraper.Schedule{}, newRequestValidationError("schedule.anchor_time", "is required")
	}
	if p.IntervalMinutes == nil {
		return scraper.Schedule{}, newRequestValidationError("schedule.interval_minutes", "is required")
	}

	return scraper.Schedule{
		IsEnabled:       *p.IsEnabled,
		Timezone:        *p.Timezone,
		AnchorTime:      *p.AnchorTime,
		IntervalMinutes: *p.IntervalMinutes,
	}, nil
}

// decodeRuntimeOverrides preserves explicit null and strictly decodes objects.
func decodeRuntimeOverrides(raw json.RawMessage) (*scraper.RuntimeOverrides, error) {
	if bytes.Equal(bytes.TrimSpace(raw), []byte("null")) {
		return nil, nil
	}

	var payload runtimeOverridesPayload
	if err := httpserver.DecodeJSONObject(raw, &payload); err != nil {
		if errors.Is(err, httpserver.ErrMalformedJSON) {
			return nil, &httpserver.JSONTypeError{Field: "runtime_overrides"}
		}
		return nil, prefixJSONFieldError(err, "runtime_overrides")
	}
	return payload.toModel(), nil
}

// toModel converts the public runtime override payload to the domain model.
func (p runtimeOverridesPayload) toModel() *scraper.RuntimeOverrides {
	return &scraper.RuntimeOverrides{
		SeedItemLimit:         p.SeedItemLimit,
		KeywordItemLimit:      p.KeywordItemLimit,
		SeedTimeoutSeconds:    p.SeedTimeoutSeconds,
		KeywordTimeoutSeconds: p.KeywordTimeoutSeconds,
		PollTimeoutSeconds:    p.PollTimeoutSeconds,
		RequestTimeoutSeconds: p.RequestTimeoutSeconds,
		TargetDelaySeconds:    p.TargetDelaySeconds,
		TargetDelayMinSeconds: p.TargetDelayMinSeconds,
		TargetDelayMaxSeconds: p.TargetDelayMaxSeconds,
		WorkerCount:           p.WorkerCount,
		ItemLimitPerFeed:      p.ItemLimitPerFeed,
	}
}

// newConfigResponse converts a domain config to its public representation.
func newConfigResponse(config scraper.ScraperConfig) configResponse {
	return configResponse{
		Source:    config.Source,
		IsEnabled: config.IsEnabled,
		Schedule: scheduleResponse{
			IsEnabled:       config.Schedule.IsEnabled,
			Timezone:        config.Schedule.Timezone,
			AnchorTime:      config.Schedule.AnchorTime,
			IntervalMinutes: config.Schedule.IntervalMinutes,
		},
		RuntimeOverrides: newRuntimeOverridesPayload(config.RuntimeOverrides),
		Revision:         config.Revision,
		CreatedAt:        formatAPITime(config.CreatedAt),
		UpdatedAt:        formatAPITime(config.UpdatedAt),
	}
}

// newRuntimeOverridesPayload converts optional domain overrides to JSON output.
func newRuntimeOverridesPayload(overrides *scraper.RuntimeOverrides) *runtimeOverridesPayload {
	if overrides == nil {
		return nil
	}
	return &runtimeOverridesPayload{
		SeedItemLimit:         overrides.SeedItemLimit,
		KeywordItemLimit:      overrides.KeywordItemLimit,
		SeedTimeoutSeconds:    overrides.SeedTimeoutSeconds,
		KeywordTimeoutSeconds: overrides.KeywordTimeoutSeconds,
		PollTimeoutSeconds:    overrides.PollTimeoutSeconds,
		RequestTimeoutSeconds: overrides.RequestTimeoutSeconds,
		TargetDelaySeconds:    overrides.TargetDelaySeconds,
		TargetDelayMinSeconds: overrides.TargetDelayMinSeconds,
		TargetDelayMaxSeconds: overrides.TargetDelayMaxSeconds,
		WorkerCount:           overrides.WorkerCount,
		ItemLimitPerFeed:      overrides.ItemLimitPerFeed,
	}
}

// prefixJSONFieldError adds a nested object path to classified JSON field errors.
func prefixJSONFieldError(err error, prefix string) error {
	var unknownField *httpserver.UnknownJSONFieldError
	if errors.As(err, &unknownField) {
		return &httpserver.UnknownJSONFieldError{Field: prefix + "." + unknownField.Field}
	}

	var typeError *httpserver.JSONTypeError
	if errors.As(err, &typeError) {
		return &httpserver.JSONTypeError{Field: prefix + "." + typeError.Field}
	}
	return err
}

// newRequestValidationError creates one field-level transport validation error.
func newRequestValidationError(field string, message string) error {
	return &requestValidationError{Field: field, Message: message}
}

// formatAPITime returns a UTC RFC 3339 timestamp for the public API.
func formatAPITime(value time.Time) string {
	return value.UTC().Format(time.RFC3339Nano)
}
