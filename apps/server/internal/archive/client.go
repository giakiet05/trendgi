package archive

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

	"github.com/giakiet05/thesis/apps/server/internal/archivewire"
)

// maxResponseBytes bounds an archiver response.
const maxResponseBytes = 1 << 20

// backupListTimeout is the longer wait for listing backups on Drive.
const backupListTimeout = 2*time.Minute + 10*time.Second

// Archiver is the private job API of the archiver service.
type Archiver interface {
	Submit(ctx context.Context, command archivewire.Command) (archivewire.Job, error)
	Get(ctx context.Context, id string) (archivewire.Job, error)
	Cancel(ctx context.Context, id string) (archivewire.Job, error)
	Backups(ctx context.Context) ([]archivewire.Backup, error)
}

// Client calls the archiver over HTTP.
type Client struct {
	base    string
	http    *http.Client
	backups *http.Client
}

// NewClient validates the archiver URL and creates timeout-bounded clients without redirects.
//
// Errors: an invalid URL or a non-positive timeout.
func NewClient(rawURL string, timeout time.Duration) (*Client, error) {
	if timeout <= 0 {
		return nil, errors.New("archiver request timeout must be positive")
	}
	u, err := url.Parse(rawURL)
	if err != nil || u == nil || (u.Scheme != "http" && u.Scheme != "https") || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
		return nil, errors.New("invalid archiver URL")
	}
	noRedirect := func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
	return &Client{base: strings.TrimRight(rawURL, "/"), http: &http.Client{Timeout: timeout, CheckRedirect: noRedirect},
		backups: &http.Client{Timeout: backupListTimeout, CheckRedirect: noRedirect}}, nil
}

// Submit sends a job; a replay of the same command returns the existing job.
func (c *Client) Submit(ctx context.Context, command archivewire.Command) (archivewire.Job, error) {
	body, err := json.Marshal(command)
	if err != nil {
		return archivewire.Job{}, fmt.Errorf("encode archive command: %w", err)
	}
	var job archivewire.Job
	return job, c.do(ctx, c.http, http.MethodPost, "/internal/jobs", body, &job)
}

// Get fetches a job snapshot.
func (c *Client) Get(ctx context.Context, id string) (archivewire.Job, error) {
	var job archivewire.Job
	return job, c.do(ctx, c.http, http.MethodGet, "/internal/jobs/"+url.PathEscape(id), nil, &job)
}

// Cancel asks the archiver to stop a job before its next step.
func (c *Client) Cancel(ctx context.Context, id string) (archivewire.Job, error) {
	var job archivewire.Job
	return job, c.do(ctx, c.http, http.MethodPost, "/internal/jobs/"+url.PathEscape(id)+"/cancel", nil, &job)
}

// Backups lists the Mongo backups on the remote.
func (c *Client) Backups(ctx context.Context) ([]archivewire.Backup, error) {
	var body struct {
		Items []archivewire.Backup `json:"items"`
	}
	return body.Items, c.do(ctx, c.backups, http.MethodGet, "/internal/backups", nil, &body)
}

// DriveStatus reads the Drive connection of the archive remote (waits for `rclone about`).
func (c *Client) DriveStatus(ctx context.Context) (archivewire.DriveStatus, error) {
	var status archivewire.DriveStatus
	return status, c.do(ctx, c.backups, http.MethodGet, "/internal/drive", nil, &status)
}

// ConnectDrive hands an OAuth token to the archiver; the body is never logged.
func (c *Client) ConnectDrive(ctx context.Context, connection archivewire.DriveConnection) (archivewire.DriveStatus, error) {
	body, err := json.Marshal(connection) // #nosec G117 -- the archiver must receive the client secret and token (ADR-0032)
	if err != nil {
		return archivewire.DriveStatus{}, fmt.Errorf("encode drive connection: %w", err)
	}
	var status archivewire.DriveStatus
	return status, c.do(ctx, c.backups, http.MethodPut, "/internal/drive", body, &status)
}

// DisconnectDrive removes the token from the archiver, which revokes it at Google.
func (c *Client) DisconnectDrive(ctx context.Context) (archivewire.DriveStatus, error) {
	var status archivewire.DriveStatus
	return status, c.do(ctx, c.backups, http.MethodDelete, "/internal/drive", nil, &status)
}

// do sends one request and maps the archiver's error codes to domain errors.
// Remote error text is kept out of returned errors except for validation rejections.
func (c *Client) do(ctx context.Context, client *http.Client, method, path string, body []byte, out any) error {
	var reader io.Reader
	if body != nil {
		reader = bytes.NewReader(body)
	}
	request, err := http.NewRequestWithContext(ctx, method, c.base+path, reader)
	if err != nil {
		return fmt.Errorf("build archiver request: %w", err)
	}
	if body != nil {
		request.Header.Set("Content-Type", "application/json")
	}
	response, err := client.Do(request)
	if err != nil {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		return fmt.Errorf("send archiver request: %w", errors.Join(ErrArchiverUnavailable, err))
	}
	defer response.Body.Close()
	data, err := io.ReadAll(io.LimitReader(response.Body, maxResponseBytes+1))
	if err != nil || len(data) > maxResponseBytes {
		return fmt.Errorf("read archiver response: %w", ErrArchiverUnavailable)
	}
	if response.StatusCode == http.StatusOK || response.StatusCode == http.StatusAccepted {
		if err := json.Unmarshal(data, out); err != nil {
			return fmt.Errorf("decode archiver response: %w", errors.Join(ErrArchiverUnavailable, err))
		}
		return nil
	}
	var failure archivewire.ErrorBody
	_ = json.Unmarshal(data, &failure) // an unparsable body maps to the status below
	switch failure.Error.Code {
	case archivewire.CodeJobNotFound:
		return ErrJobNotFound
	case archivewire.CodeWorkerBusy:
		return ErrArchiverBusy
	case archivewire.CodeDriveUnsupported:
		return ErrDriveUnsupported
	case archivewire.CodeCommandConflict, archivewire.CodeInvalidCommand, archivewire.CodeInvalidDrive:
		return fmt.Errorf("%w: %s", ErrArchiverRejected, failure.Error.Message)
	}
	return fmt.Errorf("archiver HTTP status %d: %w", response.StatusCode, ErrArchiverUnavailable)
}
