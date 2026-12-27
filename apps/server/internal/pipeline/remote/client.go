// Package remote implements the private Processor worker HTTP adapter.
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

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

const maxResponseBytes = 1 << 20

// WorkerClient sends bounded requests to the configured Processor worker.
type WorkerClient struct {
	base string
	http *http.Client
}

// NewWorkerClient validates the worker URL and creates a timeout-bounded client.
// Redirects are rejected so jobs cannot be forwarded to an unrelated host.
func NewWorkerClient(rawURL string, timeout time.Duration) (*WorkerClient, error) {
	if timeout <= 0 {
		return nil, errors.New("processor request timeout must be positive")
	}
	u, err := url.Parse(rawURL)
	if err != nil || u == nil || (u.Scheme != "http" && u.Scheme != "https") || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
		return nil, errors.New("invalid processor URL")
	}
	return &WorkerClient{base: strings.TrimRight(rawURL, "/"), http: &http.Client{Timeout: timeout,
		CheckRedirect: func(_ *http.Request, _ []*http.Request) error { return http.ErrUseLastResponse }}}, nil
}

// Submit sends one immutable job; an identical replay returns the existing snapshot.
func (c *WorkerClient) Submit(ctx context.Context, command model.JobCommand) (model.JobSnapshot, error) {
	body, err := json.Marshal(command)
	if err != nil {
		return model.JobSnapshot{}, fmt.Errorf("encode job command: %w", err)
	}
	return c.request(ctx, http.MethodPost, "/internal/jobs", body)
}

// Get fetches one job snapshot.
func (c *WorkerClient) Get(ctx context.Context, jobID string) (model.JobSnapshot, error) {
	return c.request(ctx, http.MethodGet, "/internal/jobs/"+url.PathEscape(jobID), nil)
}

// Cancel delivers an ordered cancel request.
func (c *WorkerClient) Cancel(ctx context.Context, jobID string, revision int64) (model.JobSnapshot, error) {
	body, err := json.Marshal(map[string]any{"action": "cancel", "control_revision": revision})
	if err != nil {
		return model.JobSnapshot{}, fmt.Errorf("encode cancel: %w", err)
	}
	return c.request(ctx, http.MethodPut, "/internal/jobs/"+url.PathEscape(jobID)+"/control", body)
}

// Watermarks returns Kafka watermarks of the raw topics as read by the worker.
func (c *WorkerClient) Watermarks(ctx context.Context) ([]model.Watermark, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, c.base+"/internal/watermarks", nil)
	if err != nil {
		return nil, fmt.Errorf("build watermark request: %w", err)
	}
	response, err := c.http.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		return nil, fmt.Errorf("send watermark request: %w", errors.Join(model.ErrWorkerUnavailable, err))
	}
	defer response.Body.Close()
	data, err := io.ReadAll(io.LimitReader(response.Body, maxResponseBytes+1))
	if err != nil || len(data) > maxResponseBytes || response.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("watermark response status %d: %w", response.StatusCode, model.ErrWorkerUnavailable)
	}
	var body struct {
		Partitions []model.Watermark `json:"partitions"`
	}
	if err := json.Unmarshal(data, &body); err != nil {
		return nil, fmt.Errorf("decode watermarks: %w", errors.Join(model.ErrWorkerUnavailable, err))
	}
	for _, mark := range body.Partitions {
		if mark.Topic == "" || mark.Partition < 0 || mark.Low < 0 || mark.High < mark.Low {
			return nil, fmt.Errorf("invalid watermark: %w", model.ErrWorkerUnavailable)
		}
	}
	return body.Partitions, nil
}

// OffsetsAt returns, per raw-topic partition, the offset a Kafka read point set to target would start from.
//
// Parameters:
//   - target: "earliest", "latest" or an RFC 3339 time.
//
// Returns the offsets, or an error wrapping ErrWorkerUnavailable when the worker or Kafka cannot answer.
func (c *WorkerClient) OffsetsAt(ctx context.Context, target string) ([]model.PartitionOffset, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, c.base+"/internal/offsets?at="+url.QueryEscape(target), nil)
	if err != nil {
		return nil, fmt.Errorf("build offsets request: %w", err)
	}
	response, err := c.http.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		return nil, fmt.Errorf("send offsets request: %w", errors.Join(model.ErrWorkerUnavailable, err))
	}
	defer response.Body.Close()
	data, err := io.ReadAll(io.LimitReader(response.Body, maxResponseBytes+1))
	if err != nil || len(data) > maxResponseBytes || response.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("offsets response status %d: %w", response.StatusCode, model.ErrWorkerUnavailable)
	}
	var body struct {
		Partitions []model.PartitionOffset `json:"partitions"`
	}
	if err := json.Unmarshal(data, &body); err != nil {
		return nil, fmt.Errorf("decode offsets: %w", errors.Join(model.ErrWorkerUnavailable, err))
	}
	for _, offset := range body.Partitions {
		if offset.Topic == "" || offset.Partition < 0 || offset.Offset < 0 {
			return nil, fmt.Errorf("invalid offset: %w", model.ErrWorkerUnavailable)
		}
	}
	return body.Partitions, nil
}

// Models returns the language models the worker calls, or nil when it runs without one.
//
// Errors wrap ErrWorkerUnavailable when the worker cannot answer.
func (c *WorkerClient) Models(ctx context.Context) (*model.LanguageModels, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, c.base+"/internal/models", nil)
	if err != nil {
		return nil, fmt.Errorf("build models request: %w", err)
	}
	response, err := c.http.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		return nil, fmt.Errorf("send models request: %w", errors.Join(model.ErrWorkerUnavailable, err))
	}
	defer response.Body.Close()
	data, err := io.ReadAll(io.LimitReader(response.Body, maxResponseBytes+1))
	if err != nil || len(data) > maxResponseBytes || response.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("models response status %d: %w", response.StatusCode, model.ErrWorkerUnavailable)
	}
	var body struct {
		LLM *model.LanguageModels `json:"llm"`
	}
	if err := json.Unmarshal(data, &body); err != nil {
		return nil, fmt.Errorf("decode models: %w", errors.Join(model.ErrWorkerUnavailable, err))
	}
	return body.LLM, nil
}

// request bounds the response and maps stable worker error codes to domain errors.
// Remote error text is deliberately excluded from returned errors and logs.
func (c *WorkerClient) request(ctx context.Context, method, path string, body []byte) (model.JobSnapshot, error) {
	var reader io.Reader
	if body != nil {
		reader = bytes.NewReader(body)
	}
	req, err := http.NewRequestWithContext(ctx, method, c.base+path, reader)
	if err != nil {
		return model.JobSnapshot{}, fmt.Errorf("build worker request: %w", err)
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	response, err := c.http.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return model.JobSnapshot{}, ctx.Err()
		}
		return model.JobSnapshot{}, fmt.Errorf("send worker request: %w", errors.Join(model.ErrWorkerUnavailable, err))
	}
	defer response.Body.Close()
	data, err := io.ReadAll(io.LimitReader(response.Body, maxResponseBytes+1))
	if err != nil {
		return model.JobSnapshot{}, fmt.Errorf("read worker response: %w", errors.Join(model.ErrWorkerUnavailable, err))
	}
	if len(data) > maxResponseBytes {
		return model.JobSnapshot{}, fmt.Errorf("worker response exceeds size limit: %w", model.ErrWorkerUnavailable)
	}
	if response.StatusCode == http.StatusOK || (method == http.MethodPost && response.StatusCode == http.StatusAccepted) {
		var snapshot model.JobSnapshot
		if err := json.Unmarshal(data, &snapshot); err != nil {
			return model.JobSnapshot{}, fmt.Errorf("decode job snapshot: %w", errors.Join(model.ErrWorkerUnavailable, err))
		}
		return snapshot, nil
	}
	var failure struct {
		Error struct {
			Code string `json:"code"`
		} `json:"error"`
	}
	code := ""
	if json.Unmarshal(data, &failure) == nil {
		code = failure.Error.Code
	}
	switch {
	case response.StatusCode == http.StatusNotFound && code == "JOB_NOT_FOUND":
		return model.JobSnapshot{}, model.ErrJobNotFound
	case response.StatusCode == http.StatusConflict && code == "WORKER_BUSY":
		return model.JobSnapshot{}, model.ErrWorkerBusy
	case response.StatusCode == http.StatusConflict && code == "CONTROL_CONFLICT":
		return model.JobSnapshot{}, model.ErrControlConflict
	case response.StatusCode == http.StatusConflict && code == "COMMAND_CONFLICT", response.StatusCode == http.StatusUnprocessableEntity:
		return model.JobSnapshot{}, fmt.Errorf("worker HTTP %d %s: %w", response.StatusCode, code, model.ErrJobRejected)
	default:
		return model.JobSnapshot{}, fmt.Errorf("worker HTTP status %d: %w", response.StatusCode, model.ErrWorkerUnavailable)
	}
}
