package dto

import (
	"bytes"
	"encoding/json"
	"errors"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// ReplaceConfigRequest represents the complete config replacement body.
// Pointer fields preserve the difference between required false or zero values
// and omitted fields.
type ReplaceConfigRequest struct {
	ExpectedRevision *int64          `json:"expected_revision"`
	IsEnabled        *bool           `json:"is_enabled"`
	Schedule         json.RawMessage `json:"schedule"`
	RuntimeOverrides json.RawMessage `json:"runtime_overrides"`
}

// ReplaceScheduleRequest is the body of `PUT /scrapers/{source}/schedule`: the revision the client saw and
// the complete schedule object; parameters and the enabled state are not part of it.
type ReplaceScheduleRequest struct {
	ExpectedRevision *int64          `json:"expected_revision"`
	Schedule         json.RawMessage `json:"schedule"`
}

// DecodeSchedule validates required transport fields and returns the revision and schedule.
func (r ReplaceScheduleRequest) DecodeSchedule() (int64, model.Schedule, error) {
	if r.ExpectedRevision == nil {
		return 0, model.Schedule{}, newRequestValidationError("expected_revision", "is required")
	}
	if len(r.Schedule) == 0 {
		return 0, model.Schedule{}, newRequestValidationError("schedule", "is required")
	}
	schedule, err := decodeSchedule(r.Schedule)
	if err != nil {
		return 0, model.Schedule{}, err
	}
	return *r.ExpectedRevision, schedule, nil
}

// schedulePayload represents the public schedule object in replacement requests.
type schedulePayload struct {
	IsEnabled       *bool   `json:"is_enabled"`
	Timezone        *string `json:"timezone"`
	AnchorTime      *string `json:"anchor_time"`
	IntervalMinutes *int    `json:"interval_minutes"`
	// TargetScope is optional: omitted or null means ALL.
	TargetScope *string `json:"target_scope"`
	// Mode is optional: omitted or null means the server default for the source.
	Mode *string `json:"mode"`
}

// runtimeOverridesPayload represents the shared request and response JSON shape.
type runtimeOverridesPayload struct {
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

// ConfigResponse represents one scraper configuration in the public API.
type ConfigResponse struct {
	Source           model.Source             `json:"source"`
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
	// TargetScope is the effective scope; configs saved before it existed report ALL.
	TargetScope model.RunTargetScope `json:"target_scope"`
	// Mode is null until an admin chose one; the server default then applies.
	Mode *model.ScheduleMode `json:"mode"`
}

// DecodeReplacement validates required transport fields and builds service input.
func (r ReplaceConfigRequest) DecodeReplacement() (int64, model.ConfigReplacement, error) {
	if r.ExpectedRevision == nil {
		return 0, model.ConfigReplacement{}, newRequestValidationError("expected_revision", "is required")
	}
	if r.IsEnabled == nil {
		return 0, model.ConfigReplacement{}, newRequestValidationError("is_enabled", "is required")
	}
	if len(r.Schedule) == 0 {
		return 0, model.ConfigReplacement{}, newRequestValidationError("schedule", "is required")
	}
	if len(r.RuntimeOverrides) == 0 {
		return 0, model.ConfigReplacement{}, newRequestValidationError("runtime_overrides", "is required")
	}

	schedule, err := decodeSchedule(r.Schedule)
	if err != nil {
		return 0, model.ConfigReplacement{}, err
	}
	overrides, err := decodeRuntimeOverrides(r.RuntimeOverrides)
	if err != nil {
		return 0, model.ConfigReplacement{}, err
	}

	return *r.ExpectedRevision, model.ConfigReplacement{
		IsEnabled:        *r.IsEnabled,
		Schedule:         schedule,
		RuntimeOverrides: overrides,
	}, nil
}

// decodeSchedule strictly decodes the required schedule object.
func decodeSchedule(raw json.RawMessage) (model.Schedule, error) {
	var payload schedulePayload
	if err := httpserver.DecodeJSONObject(raw, &payload); err != nil {
		if errors.Is(err, httpserver.ErrMalformedJSON) {
			return model.Schedule{}, &httpserver.JSONTypeError{Field: "schedule"}
		}
		return model.Schedule{}, prefixJSONFieldError(err, "schedule")
	}
	return payload.toModel()
}

// toModel validates required schedule fields and builds the domain schedule.
func (p schedulePayload) toModel() (model.Schedule, error) {
	if p.IsEnabled == nil {
		return model.Schedule{}, newRequestValidationError("schedule.is_enabled", "is required")
	}
	if p.Timezone == nil {
		return model.Schedule{}, newRequestValidationError("schedule.timezone", "is required")
	}
	if p.AnchorTime == nil {
		return model.Schedule{}, newRequestValidationError("schedule.anchor_time", "is required")
	}
	if p.IntervalMinutes == nil {
		return model.Schedule{}, newRequestValidationError("schedule.interval_minutes", "is required")
	}

	scope := model.RunTargetsAll
	if p.TargetScope != nil {
		scope = model.RunTargetScope(*p.TargetScope)
	}
	var mode model.ScheduleMode
	if p.Mode != nil {
		mode = model.ScheduleMode(*p.Mode)
	}
	return model.Schedule{
		IsEnabled:       *p.IsEnabled,
		Timezone:        *p.Timezone,
		AnchorTime:      *p.AnchorTime,
		IntervalMinutes: *p.IntervalMinutes,
		TargetScope:     scope,
		Mode:            mode,
	}, nil
}

// decodeRuntimeOverrides preserves explicit null and strictly decodes objects.
func decodeRuntimeOverrides(raw json.RawMessage) (*model.RuntimeOverrides, error) {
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
func (p runtimeOverridesPayload) toModel() *model.RuntimeOverrides {
	return &model.RuntimeOverrides{
		DownloadImages:        p.DownloadImages,
		FetchTranscript:       p.FetchTranscript,
		FetchComments:         p.FetchComments,
		CommentsPerTarget:     p.CommentsPerTarget,
		CommentsPerPost:       p.CommentsPerPost,
		SeedItemLimit:         p.SeedItemLimit,
		KeywordItemLimit:      p.KeywordItemLimit,
		SeedTimeoutSeconds:    p.SeedTimeoutSeconds,
		KeywordTimeoutSeconds: p.KeywordTimeoutSeconds,
		PollTimeoutSeconds:    p.PollTimeoutSeconds,
		RequestTimeoutSeconds: p.RequestTimeoutSeconds,
		TargetDelaySeconds:    p.TargetDelaySeconds,
		TargetDelayMinSeconds: p.TargetDelayMinSeconds,
		TargetDelayMaxSeconds: p.TargetDelayMaxSeconds,
		CaptchaReloadRounds:   p.CaptchaReloadRounds,
		WorkerCount:           p.WorkerCount,
		ItemLimitPerFeed:      p.ItemLimitPerFeed,
	}
}

// NewConfigResponse converts a domain config to its public representation.
func NewConfigResponse(config model.ScraperConfig) ConfigResponse {
	var mode *model.ScheduleMode
	if config.Schedule.Mode != "" {
		mode = &config.Schedule.Mode
	}
	return ConfigResponse{
		Source:    config.Source,
		IsEnabled: config.IsEnabled,
		Schedule: scheduleResponse{
			IsEnabled:       config.Schedule.IsEnabled,
			Timezone:        config.Schedule.Timezone,
			AnchorTime:      config.Schedule.AnchorTime,
			IntervalMinutes: config.Schedule.IntervalMinutes,
			TargetScope:     config.Schedule.TargetScope.Effective(),
			Mode:            mode,
		},
		RuntimeOverrides: newRuntimeOverridesPayload(config.RuntimeOverrides),
		Revision:         config.Revision,
		CreatedAt:        formatAPITime(config.CreatedAt),
		UpdatedAt:        formatAPITime(config.UpdatedAt),
	}
}

// newRuntimeOverridesPayload converts optional domain overrides to JSON output.
func newRuntimeOverridesPayload(overrides *model.RuntimeOverrides) *runtimeOverridesPayload {
	if overrides == nil {
		return nil
	}
	return &runtimeOverridesPayload{
		DownloadImages:        overrides.DownloadImages,
		FetchTranscript:       overrides.FetchTranscript,
		FetchComments:         overrides.FetchComments,
		CommentsPerTarget:     overrides.CommentsPerTarget,
		CommentsPerPost:       overrides.CommentsPerPost,
		SeedItemLimit:         overrides.SeedItemLimit,
		KeywordItemLimit:      overrides.KeywordItemLimit,
		SeedTimeoutSeconds:    overrides.SeedTimeoutSeconds,
		KeywordTimeoutSeconds: overrides.KeywordTimeoutSeconds,
		PollTimeoutSeconds:    overrides.PollTimeoutSeconds,
		RequestTimeoutSeconds: overrides.RequestTimeoutSeconds,
		TargetDelaySeconds:    overrides.TargetDelaySeconds,
		TargetDelayMinSeconds: overrides.TargetDelayMinSeconds,
		TargetDelayMaxSeconds: overrides.TargetDelayMaxSeconds,
		CaptchaReloadRounds:   overrides.CaptchaReloadRounds,
		WorkerCount:           overrides.WorkerCount,
		ItemLimitPerFeed:      overrides.ItemLimitPerFeed,
	}
}

// formatAPITime returns a UTC RFC 3339 timestamp for the public API.
func formatAPITime(value time.Time) string {
	return value.UTC().Format(time.RFC3339Nano)
}
