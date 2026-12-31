// Package pipelinehttp exposes pipeline run control and Processor data endpoints.
package pipelinehttp

import (
	"net/url"
	"slices"
	"strconv"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// OffsetResponse is one sealed half-open Kafka range.
type OffsetResponse = model.Offset

// CriteriaResponse is the selection window of a REPROCESS run.
type CriteriaResponse struct {
	Sources       []string `json:"sources"`
	LastSeenFrom  string   `json:"last_seen_from"`
	LastSeenUntil string   `json:"last_seen_until"`
}

// SealedResponse is the frozen input of a run.
type SealedResponse struct {
	Offsets     []OffsetResponse  `json:"offsets"`
	Criteria    *CriteriaResponse `json:"criteria"`
	EvaluatedAt *string           `json:"evaluated_at"`
	// SourceLastSuccess is the last successful crawl per source; null for evaluations of the past.
	SourceLastSuccess map[string]time.Time `json:"source_last_success"`
}

// AttemptResponse is one worker job of a step.
type AttemptResponse struct {
	Number     int64            `json:"number"`
	JobID      string           `json:"job_id"`
	Status     model.StepStatus `json:"status"`
	AcceptedAt *string          `json:"accepted_at"`
	StartedAt  *string          `json:"started_at"`
	FinishedAt *string          `json:"finished_at"`
	Progress   map[string]int64 `json:"progress"`
	Counts     map[string]int64 `json:"counts"`
	PeakRSSMB  *int64           `json:"peak_rss_mb,omitempty"`
	Error      *model.RunError  `json:"error"`
}

// StepResponse is one step box of the CI view.
type StepResponse struct {
	Name     model.StepName    `json:"name"`
	Status   model.StepStatus  `json:"status"`
	Attempts []AttemptResponse `json:"attempts"`
}

// StageResponse groups steps; an empty step list means the stage is not configured yet.
type StageResponse struct {
	Name  model.Stage    `json:"name"`
	Steps []StepResponse `json:"steps"`
}

// RunResponse is the public shape of one pipeline run.
type RunResponse struct {
	ID        string     `json:"id"`
	CommandID string     `json:"command_id"`
	Kind      model.Kind `json:"kind"`
	Trigger   string     `json:"trigger"`
	// ScheduledFor is the schedule slot of a SCHEDULED run; null for manual runs.
	ScheduledFor         *string                     `json:"scheduled_for"`
	Status               model.RunStatus             `json:"status"`
	Criteria             *CriteriaResponse           `json:"criteria"`
	EvaluatedAt          *string                     `json:"evaluated_at"`
	Parameters           *model.ProcessingParameters `json:"parameters"`
	ConfigRevision       int64                       `json:"config_revision"`
	Overrides            []model.ConfigChange        `json:"overrides"`
	Sealed               *SealedResponse             `json:"sealed"`
	PreprocessingVersion *string                     `json:"preprocessing_version"`
	Stages               []StageResponse             `json:"stages"`
	ControlRevision      int64                       `json:"control_revision"`
	ControlAction        string                      `json:"control_action"`
	ControlRequestedAt   *string                     `json:"control_requested_at"`
	Error                *model.RunError             `json:"error"`
	RequestedAt          string                      `json:"requested_at"`
	StartedAt            *string                     `json:"started_at"`
	FinishedAt           *string                     `json:"finished_at"`
	// Worked is how long the steps ran, without pauses and the time before a retry.
	model.Worked
	// Pinned and DetailsExpiredAt describe the run's documents, clusters and map, which live runs keep for 7 days.
	Pinned           bool           `json:"pinned"`
	DetailsExpiredAt *string        `json:"details_expired_at"`
	AutoRetries      int64           `json:"auto_retries"`
	AutoRetriedStep  model.StepName  `json:"auto_retried_step,omitempty"`
	Report           model.RunReport `json:"report"`
}

// NewRunResponse maps a run into stages from its stored steps, in stored order.
//
// The stored steps are the definition snapshotted when the run was created, so
// runs created before a step was renamed or retired still show what they ran.
// Both stages are always present; an empty Processing stage means it was not configured.
func NewRunResponse(run model.PipelineRun) RunResponse {
	return NewRunResponseWithLimits(run, model.DefaultProcessorMemoryLimitMB, model.DefaultMemoryAlertThresholdPercent)
}

// NewRunResponseWithLimits maps a run and evaluates its RunReport against the configured memory ceiling and warning threshold.
func NewRunResponseWithLimits(run model.PipelineRun, memoryLimitMB int64, memoryThresholdPct int) RunResponse {
	stages := []StageResponse{{Name: model.StagePreprocessing, Steps: []StepResponse{}}, {Name: model.StageProcessing, Steps: []StepResponse{}}}
	for _, step := range run.Steps {
		index := slices.IndexFunc(stages, func(stage StageResponse) bool { return stage.Name == step.Stage })
		if index < 0 {
			stages = append(stages, StageResponse{Name: step.Stage, Steps: []StepResponse{}})
			index = len(stages) - 1
		}
		stages[index].Steps = append(stages[index].Steps, newStepResponse(step))
	}
	response := RunResponse{ID: run.ID, CommandID: run.CommandID, Kind: run.Kind, Trigger: run.Trigger, ScheduledFor: optionalTime(run.ScheduledFor), Status: run.Status,
		Criteria: criteriaResponse(run.Criteria), EvaluatedAt: optionalTime(run.EvaluatedAt), Parameters: run.Parameters, ConfigRevision: run.ConfigRevision, Overrides: overridesOrEmpty(run.Overrides), Stages: stages, ControlRevision: run.ControlRevision, ControlAction: run.ControlAction,
		ControlRequestedAt: optionalTime(run.ControlRequestedAt), Error: run.Error, RequestedAt: formatTime(run.RequestedAt),
		StartedAt: optionalTime(run.StartedAt), FinishedAt: optionalTime(run.FinishedAt), Worked: model.WorkedTime(run.Steps), Pinned: run.Pinned, DetailsExpiredAt: optionalTime(run.DetailsExpiredAt),
		AutoRetries: run.AutoRetries, AutoRetriedStep: run.AutoRetriedStep,
		Report: model.BuildRunReport(run, memoryLimitMB, memoryThresholdPct)}
	if run.Parameters != nil && run.Parameters.IsRetired() {
		// Runs from before the pipeline overhaul used rules that no longer exist.
		response.Parameters = nil
	}
	if run.PreprocessingVersion != "" {
		version := run.PreprocessingVersion
		response.PreprocessingVersion = &version
	}
	if run.Sealed != nil {
		response.Sealed = &SealedResponse{Offsets: append([]OffsetResponse{}, run.Sealed.Offsets...), Criteria: criteriaResponse(run.Sealed.Criteria), EvaluatedAt: optionalTime(run.Sealed.EvaluatedAt),
			SourceLastSuccess: run.Sealed.SourceLastSuccess}
	}
	return response
}

// overridesOrEmpty keeps `overrides` a JSON array for runs without any.
func overridesOrEmpty(changes []model.ConfigChange) []model.ConfigChange {
	if changes == nil {
		return []model.ConfigChange{}
	}
	return changes
}

// newStepResponse maps one stored step and its attempts; an unset status reads as PENDING.
func newStepResponse(step model.Step) StepResponse {
	response := StepResponse{Name: step.Name, Status: step.Status, Attempts: make([]AttemptResponse, 0, len(step.Attempts))}
	if response.Status == "" {
		response.Status = model.StepPending
	}
	for _, a := range step.Attempts {
		response.Attempts = append(response.Attempts, AttemptResponse{Number: a.Number, JobID: a.JobID, Status: a.Status,
			AcceptedAt: optionalTime(a.AcceptedAt), StartedAt: optionalTime(a.StartedAt), FinishedAt: optionalTime(a.FinishedAt),
			Progress: a.Progress, Counts: a.Counts, PeakRSSMB: a.PeakRSSMB, Error: a.Error})
	}
	return response
}

// criteriaResponse formats stored criteria.
func criteriaResponse(c *model.Criteria) *CriteriaResponse {
	if c == nil {
		return nil
	}
	return &CriteriaResponse{Sources: c.Sources, LastSeenFrom: formatTime(c.LastSeenFrom), LastSeenUntil: formatTime(c.LastSeenUntil)}
}

// CreateRunRequest is the closed body of `POST /pipeline/runs`.
type CreateRunRequest struct {
	Kind        *model.Kind `json:"kind"`
	EvaluatedAt *time.Time  `json:"evaluated_at"`
	Criteria    *struct {
		Sources       []string   `json:"sources"`
		LastSeenFrom  *time.Time `json:"last_seen_from"`
		LastSeenUntil *time.Time `json:"last_seen_until"`
	} `json:"criteria"`
	// Parameters overrides processing parameters for this run only (keys of GET /pipeline/config fields).
	Parameters map[string]any `json:"parameters"`
}

// Domain converts the request into kind, criteria and the optional evaluation time.
func (r CreateRunRequest) Domain() (model.Kind, *model.Criteria, *time.Time, error) {
	if r.Kind == nil {
		return "", nil, nil, model.NewValidationError("kind", "is required")
	}
	var evaluatedAt *time.Time
	if r.EvaluatedAt != nil {
		value := r.EvaluatedAt.UTC().Truncate(time.Millisecond)
		evaluatedAt = &value
	}
	if r.Criteria == nil {
		return *r.Kind, nil, evaluatedAt, nil
	}
	if r.Criteria.LastSeenFrom == nil || r.Criteria.LastSeenUntil == nil {
		return "", nil, nil, model.NewValidationError("criteria", "requires last_seen_from and last_seen_until")
	}
	return *r.Kind, &model.Criteria{Sources: r.Criteria.Sources, LastSeenFrom: r.Criteria.LastSeenFrom.UTC().Truncate(time.Millisecond),
		LastSeenUntil: r.Criteria.LastSeenUntil.UTC().Truncate(time.Millisecond)}, evaluatedAt, nil
}

// DocumentResponse is the public shape of one item document.
type DocumentResponse struct {
	ID                   string  `json:"id"`
	ContentItemID        string  `json:"content_item_id"`
	PreprocessingVersion string  `json:"preprocessing_version"`
	ObservationID        string  `json:"observation_id"`
	Source               string  `json:"source"`
	PublishedAt          *string `json:"published_at"`
	CollectedAt          string  `json:"collected_at"`
	AnalysisText         string  `json:"analysis_text"`
	// Parts are the cleaned, uncut content parts (ADR-0035); null for documents built before they existed.
	Parts        *PartsResponse `json:"parts"`
	CharLength   int64          `json:"char_length"`
	BuiltByRunID string         `json:"built_by_run_id"`
	BuiltAt      string         `json:"built_at"`
}

// PartsResponse is the public shape of a document's cleaned content parts.
type PartsResponse struct {
	Title      *string  `json:"title"`
	Text       *string  `json:"text"`
	Transcript *string  `json:"transcript"`
	OCR        *string  `json:"ocr"`
	Hashtags   []string `json:"hashtags"`
	// Sources names the observation each part was taken from.
	Sources map[string]string `json:"sources"`
}

// NewDocumentResponse maps one document.
func NewDocumentResponse(d model.ItemDocument) DocumentResponse {
	return DocumentResponse{ID: d.ID, ContentItemID: d.ContentItemID, PreprocessingVersion: d.PreprocessingVersion,
		ObservationID: d.ObservationID, Source: d.Source, PublishedAt: optionalTime(d.PublishedAt),
		CollectedAt: formatTime(d.CollectedAt), AnalysisText: d.AnalysisText, Parts: partsResponse(d.Parts),
		CharLength:   d.CharLength,
		BuiltByRunID: d.BuiltByRunID, BuiltAt: formatTime(d.BuiltAt)}
}

// partsResponse maps stored parts; nil stays nil and missing hashtags become an empty list.
func partsResponse(parts *model.DocumentParts) *PartsResponse {
	if parts == nil {
		return nil
	}
	hashtags := parts.Hashtags
	if hashtags == nil {
		hashtags = []string{}
	}
	return &PartsResponse{Title: parts.Title, Text: parts.Text, Transcript: parts.Transcript, OCR: parts.OCR, Hashtags: hashtags, Sources: parts.Sources}
}

// ItemResponse is the public shape of one content item.
type ItemResponse struct {
	ID                  string  `json:"id"`
	Source              string  `json:"source"`
	ExternalID          string  `json:"external_id"`
	ContentType         string  `json:"content_type"`
	CanonicalURL        string  `json:"canonical_url"`
	PublishedAt         *string `json:"published_at"`
	AuthorExternalID    *string `json:"author_external_id"`
	FirstSeenAt         string  `json:"first_seen_at"`
	LastSeenAt          string  `json:"last_seen_at"`
	ObservationCount    int64   `json:"observation_count"`
	LatestObservationID string  `json:"latest_observation_id"`
}

// ObservationResponse is the traceability subset of one raw observation.
type ObservationResponse struct {
	ID          string                    `json:"id"`
	URL         string                    `json:"url"`
	PublishedAt *string                   `json:"published_at"`
	CollectedAt string                    `json:"collected_at"`
	Title       *string                   `json:"title"`
	Text        *string                   `json:"text"`
	Tags        []string                  `json:"tags"`
	Language    *string                   `json:"language"`
	Transcript  *model.Transcript         `json:"transcript"`
	Author      ObservationAuthorResponse `json:"author"`
	Metrics     *ObservationMetricsResp   `json:"metrics"`
	Discovery   ObservationDiscoveryResp  `json:"discovery"`
	Kafka       KafkaResponse             `json:"kafka"`
}

// ObservationAuthorResponse is the observed author snapshot.
type ObservationAuthorResponse struct {
	ExternalID  *string `json:"external_id"`
	Username    *string `json:"username"`
	DisplayName *string `json:"display_name"`
	Followers   *int64  `json:"followers"`
}

// ObservationMetricsResp is one engagement snapshot; null fields were not observed.
type ObservationMetricsResp struct {
	ObservedAt string `json:"observed_at"`
	Method     string `json:"method"`
	Views      *int64 `json:"views"`
	Likes      *int64 `json:"likes"`
	Comments   *int64 `json:"comments"`
	Shares     *int64 `json:"shares"`
	Reposts    *int64 `json:"reposts"`
	Quotes     *int64 `json:"quotes"`
	Saves      *int64 `json:"saves"`
}

// ObservationDiscoveryResp records how the item was found.
type ObservationDiscoveryResp struct {
	Method string  `json:"method"`
	Scope  string  `json:"scope"`
	Target *string `json:"target"`
	Query  *string `json:"query"`
}

// KafkaResponse locates the raw record.
type KafkaResponse struct {
	Topic     string `json:"topic"`
	Partition int64  `json:"partition"`
	Offset    int64  `json:"offset"`
}

// DocumentDetailResponse joins a document with its item and observations.
type DocumentDetailResponse struct {
	Document     DocumentResponse      `json:"document"`
	Item         *ItemResponse         `json:"item"`
	Observations []ObservationResponse `json:"observations"`
}

// NewDocumentDetailResponse maps the joined detail.
func NewDocumentDetailResponse(detail model.DocumentDetail) DocumentDetailResponse {
	response := DocumentDetailResponse{Document: NewDocumentResponse(detail.Document), Observations: make([]ObservationResponse, 0, len(detail.Observations))}
	if item := detail.Item; item != nil {
		response.Item = &ItemResponse{ID: item.ID, Source: item.Source, ExternalID: item.ExternalID, ContentType: item.ContentType,
			CanonicalURL: item.CanonicalURL, PublishedAt: optionalTime(item.PublishedAt), AuthorExternalID: item.AuthorExternalID,
			FirstSeenAt: formatTime(item.FirstSeenAt), LastSeenAt: formatTime(item.LastSeenAt),
			ObservationCount: item.ObservationCount, LatestObservationID: item.LatestObservationID}
	}
	for _, o := range detail.Observations {
		observation := ObservationResponse{ID: o.ID, URL: o.URL, PublishedAt: o.PublishedAt, CollectedAt: o.CollectedAt,
			Title: o.Content.Title, Text: o.Content.Text, Tags: o.Content.Tags, Language: o.Content.Language, Transcript: o.Content.Transcript,
			Author:    ObservationAuthorResponse{ExternalID: o.Author.ExternalID, Username: o.Author.Username, DisplayName: o.Author.DisplayName, Followers: o.Author.Followers},
			Discovery: ObservationDiscoveryResp{Method: o.Discovery.Method, Scope: o.Discovery.Scope, Target: o.Discovery.Target, Query: o.Discovery.Query},
			Kafka:     KafkaResponse{Topic: o.Kafka.Topic, Partition: o.Kafka.Partition, Offset: o.Kafka.Offset}}
		if m := o.Metrics; m != nil {
			observation.Metrics = &ObservationMetricsResp{ObservedAt: m.ObservedAt, Method: m.Method, Views: m.Views, Likes: m.Likes,
				Comments: m.Comments, Shares: m.Shares, Reposts: m.Reposts, Quotes: m.Quotes, Saves: m.Saves}
		}
		response.Observations = append(response.Observations, observation)
	}
	return response
}

// VersionCountResponse summarizes one preprocessing version.
type VersionCountResponse struct {
	Version   string `json:"version"`
	Documents int64  `json:"documents"`
}

// SummaryResponse is the pipeline overview.
type SummaryResponse struct {
	Observations int64                  `json:"observations"`
	Items        int64                  `json:"items"`
	Documents    []VersionCountResponse `json:"documents"`
	LatestRun    *RunResponse           `json:"latest_run"`
	ActiveRun    *RunResponse           `json:"active_run"`
	Backlog      BacklogResponse        `json:"backlog"`
}

// BacklogResponse is the Kafka ingest backlog; `available` is false when Kafka could not be read.
type BacklogResponse struct {
	Available  bool                       `json:"available"`
	Pending    int64                      `json:"pending"`
	Expired    int64                      `json:"expired"`
	Partitions []PartitionBacklogResponse `json:"partitions"`
}

// PartitionBacklogResponse is the backlog of one partition.
type PartitionBacklogResponse struct {
	Topic     string `json:"topic"`
	Partition int64  `json:"partition"`
	Low       int64  `json:"low"`
	High      int64  `json:"high"`
	Next      int64  `json:"next"`
	Pending   int64  `json:"pending"`
	Expired   int64  `json:"expired"`
}

// NewSummaryResponse maps the overview.
func NewSummaryResponse(s model.RunSummary) SummaryResponse {
	response := SummaryResponse{Observations: s.Data.Observations, Items: s.Data.Items, Documents: make([]VersionCountResponse, 0, len(s.Data.Documents)),
		Backlog: BacklogResponse{Available: s.Backlog.Available, Pending: s.Backlog.Pending, Expired: s.Backlog.Expired, Partitions: make([]PartitionBacklogResponse, 0, len(s.Backlog.Partitions))}}
	for _, p := range s.Backlog.Partitions {
		response.Backlog.Partitions = append(response.Backlog.Partitions, PartitionBacklogResponse(p))
	}
	for _, v := range s.Data.Documents {
		response.Documents = append(response.Documents, VersionCountResponse(v))
	}
	if s.LatestRun != nil {
		run := NewRunResponse(*s.LatestRun)
		response.LatestRun = &run
	}
	if s.ActiveRun != nil {
		run := NewRunResponse(*s.ActiveRun)
		response.ActiveRun = &run
	}
	return response
}

// ParseRunQuery parses the closed run filter: filter[kind], filter[status], page[number], page[size].
func ParseRunQuery(raw string) (model.RunListOptions, error) {
	query := model.RunListOptions{PageNumber: 1, PageSize: 20}
	err := parseQuery(raw, map[string]func(string) error{
		"filter[kind]":   func(v string) error { query.Kind = model.Kind(v); return nil },
		"filter[status]": func(v string) error { query.Status = model.RunStatus(v); return nil },
		"page[number]":   intSetter("page[number]", &query.PageNumber),
		"page[size]":     intSetter("page[size]", &query.PageSize),
	})
	if err != nil {
		return query, err
	}
	return query, model.ValidateRunListOptions(query)
}

// ParseDocumentQuery parses the closed document filter.
func ParseDocumentQuery(raw string) (model.DocumentListOptions, error) {
	query := model.DocumentListOptions{PageNumber: 1, PageSize: 20}
	err := parseQuery(raw, map[string]func(string) error{
		"filter[source]":  func(v string) error { query.Source = v; return nil },
		"filter[version]": func(v string) error { query.Version = v; return nil },
		"filter[q]":       func(v string) error { query.Search = v; return nil },
		"filter[run_id]": func(v string) error {
			if !isCanonicalUUID(v) {
				return model.NewValidationError("filter[run_id]", "must be a canonical UUID")
			}
			query.RunID = v
			return nil
		},
		"page[number]": intSetter("page[number]", &query.PageNumber),
		"page[size]":   intSetter("page[size]", &query.PageSize),
	})
	if err != nil {
		return query, err
	}
	return query, model.ValidateDocumentListOptions(query)
}

// parseQuery rejects repeated or unknown keys and applies each known key once.
func parseQuery(raw string, setters map[string]func(string) error) error {
	values, err := url.ParseQuery(raw)
	if err != nil {
		return model.NewValidationError("query", "must use valid query encoding")
	}
	for key, entries := range values {
		setter, ok := setters[key]
		if !ok {
			return model.NewValidationError(key, "is not allowed")
		}
		if len(entries) != 1 {
			return model.NewValidationError(key, "must appear only once")
		}
		if err := setter(entries[0]); err != nil {
			return err
		}
	}
	return nil
}

// intSetter parses a base-10 integer into target.
func intSetter(field string, target *int64) func(string) error {
	return func(value string) error {
		number, err := strconv.ParseInt(value, 10, 64)
		if err != nil {
			return model.NewValidationError(field, "must be a positive integer")
		}
		*target = number
		return nil
	}
}

// formatTime renders UTC RFC 3339 with sub-second precision, like other Backend endpoints.
func formatTime(value time.Time) string { return value.UTC().Format(time.RFC3339Nano) }

// optionalTime keeps null for unobserved timestamps.
func optionalTime(value *time.Time) *string {
	if value == nil {
		return nil
	}
	formatted := formatTime(*value)
	return &formatted
}
