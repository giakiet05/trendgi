package archiver

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/archivewire"
)

// maxCommandBytes bounds a job command body.
const maxCommandBytes = 64 << 10

// backupLister lists the Mongo backups on the remote.
type backupLister interface {
	ListBackups(ctx context.Context) ([]archivewire.Backup, error)
}

// driveManager reads and changes the Google Drive connection of the archive remote (ADR-0032).
type driveManager interface {
	Status(ctx context.Context) archivewire.DriveStatus
	Connect(connection archivewire.DriveConnection) error
	Disconnect() (string, error)
	Revoke(ctx context.Context, token string) error
}

// maxDriveBytes bounds a Drive connection body.
const maxDriveBytes = 16 << 10

// API serves the private job endpoints the server calls (never exposed outside the backend network).
type API struct {
	executor *Executor
	backups  backupLister
	drive    driveManager
	logger   *slog.Logger
}

// NewAPI wires the handlers.
func NewAPI(executor *Executor, backups backupLister, drive driveManager, logger *slog.Logger) *API {
	return &API{executor: executor, backups: backups, drive: drive, logger: logger}
}

// Handler returns the routes:
//
//	POST /internal/jobs              submit (202 new, 200 replay of the same command)
//	GET  /internal/jobs/{id}         job snapshot
//	POST /internal/jobs/{id}/cancel  stop before the next step
//	GET  /internal/backups           Mongo backups on the remote, newest first
//	GET  /internal/drive             Drive connection status and quota
//	PUT  /internal/drive             store an OAuth token for the archive remote (refused while a job runs)
//	DELETE /internal/drive           remove it and revoke the refresh token
//	GET  /healthz                    liveness
func (a *API) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("POST /internal/jobs", a.submit)
	mux.HandleFunc("GET /internal/jobs/{id}", a.get)
	mux.HandleFunc("POST /internal/jobs/{id}/cancel", a.cancel)
	mux.HandleFunc("GET /internal/backups", a.listBackups)
	mux.HandleFunc("GET /internal/drive", a.driveStatus)
	mux.HandleFunc("PUT /internal/drive", a.connectDrive)
	mux.HandleFunc("DELETE /internal/drive", a.disconnectDrive)
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	})
	return mux
}

// submit decodes and starts one job.
func (a *API) submit(w http.ResponseWriter, r *http.Request) {
	var command archivewire.Command
	decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, maxCommandBytes))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&command); err != nil {
		writeError(w, http.StatusUnprocessableEntity, archivewire.CodeInvalidCommand, "malformed command")
		return
	}
	job, created, err := a.executor.Submit(command)
	switch {
	case errors.Is(err, ErrBusy):
		writeError(w, http.StatusConflict, archivewire.CodeWorkerBusy, "another job is running")
	case errors.Is(err, ErrCommandConflict):
		writeError(w, http.StatusConflict, archivewire.CodeCommandConflict, "command_id was used for a different command")
	case err != nil:
		writeError(w, http.StatusUnprocessableEntity, archivewire.CodeInvalidCommand, err.Error())
	case created:
		a.logger.InfoContext(r.Context(), "archive job accepted", "job_id", job.ID, "steps", command.Steps)
		writeJSON(w, http.StatusAccepted, job)
	default:
		writeJSON(w, http.StatusOK, job)
	}
}

// get returns one job.
func (a *API) get(w http.ResponseWriter, r *http.Request) {
	job, err := a.executor.Get(r.PathValue("id"))
	if err != nil {
		writeError(w, http.StatusNotFound, archivewire.CodeJobNotFound, "job not found")
		return
	}
	writeJSON(w, http.StatusOK, job)
}

// cancel flags one job for cancellation.
func (a *API) cancel(w http.ResponseWriter, r *http.Request) {
	job, err := a.executor.Cancel(r.PathValue("id"))
	if err != nil {
		writeError(w, http.StatusNotFound, archivewire.CodeJobNotFound, "job not found")
		return
	}
	a.logger.InfoContext(r.Context(), "archive job cancel requested", "job_id", job.ID)
	writeJSON(w, http.StatusOK, job)
}

// listBackups lists the backups with a bounded wait on the remote.
func (a *API) listBackups(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 2*time.Minute)
	defer cancel()
	backups, err := a.backups.ListBackups(ctx)
	if err != nil {
		if r.Context().Err() != nil {
			// The caller gave up (a dashboard refetch replaces the request); nothing went wrong here.
			a.logger.DebugContext(r.Context(), "list backups abandoned by the caller", "error", err)
			return
		}
		a.logger.WarnContext(r.Context(), "list backups failed", "error", err)
		writeError(w, http.StatusBadGateway, archivewire.CodeRemoteFailed, "the archive remote could not be listed")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"items": backups})
}

// driveStatus reports the connection with a bounded wait on `rclone about`.
func (a *API) driveStatus(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 30*time.Second)
	defer cancel()
	writeJSON(w, http.StatusOK, a.drive.Status(ctx))
}

// connectDrive stores the token while no job runs; the token never reaches a log line.
func (a *API) connectDrive(w http.ResponseWriter, r *http.Request) {
	var connection archivewire.DriveConnection
	decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, maxDriveBytes))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&connection); err != nil {
		writeError(w, http.StatusUnprocessableEntity, archivewire.CodeInvalidDrive, "malformed drive connection")
		return
	}
	if err := connection.Validate(); err != nil {
		writeError(w, http.StatusUnprocessableEntity, archivewire.CodeInvalidDrive, err.Error())
		return
	}
	err := a.executor.Exclusive(func() error { return a.drive.Connect(connection) })
	switch {
	case errors.Is(err, ErrBusy):
		writeError(w, http.StatusConflict, archivewire.CodeWorkerBusy, "an archive job is running")
	case errors.Is(err, ErrDriveUnsupported):
		writeError(w, http.StatusConflict, archivewire.CodeDriveUnsupported, err.Error())
	case err != nil:
		a.logger.ErrorContext(r.Context(), "store drive connection failed", "error", err)
		writeError(w, http.StatusInternalServerError, archivewire.CodeRemoteFailed, "the drive connection could not be stored")
	default:
		a.logger.InfoContext(r.Context(), "drive connected", "email", connection.Email, "connected_by", connection.ConnectedBy)
		ctx, cancel := context.WithTimeout(r.Context(), 30*time.Second)
		defer cancel()
		writeJSON(w, http.StatusOK, a.drive.Status(ctx))
	}
}

// disconnectDrive removes the remote while no job runs, then revokes the refresh token at Google.
func (a *API) disconnectDrive(w http.ResponseWriter, r *http.Request) {
	var refresh string
	err := a.executor.Exclusive(func() error {
		var err error
		refresh, err = a.drive.Disconnect()
		return err
	})
	switch {
	case errors.Is(err, ErrBusy):
		writeError(w, http.StatusConflict, archivewire.CodeWorkerBusy, "an archive job is running")
		return
	case errors.Is(err, ErrDriveUnsupported):
		writeError(w, http.StatusConflict, archivewire.CodeDriveUnsupported, err.Error())
		return
	case err != nil:
		a.logger.ErrorContext(r.Context(), "remove drive connection failed", "error", err)
		writeError(w, http.StatusInternalServerError, archivewire.CodeRemoteFailed, "the drive connection could not be removed")
		return
	}
	if err := a.drive.Revoke(r.Context(), refresh); err != nil {
		// The local token is gone either way; a token Google cannot revoke expires on its own.
		a.logger.WarnContext(r.Context(), "revoke drive token failed", "error", err)
	}
	a.logger.InfoContext(r.Context(), "drive disconnected")
	writeJSON(w, http.StatusOK, a.drive.Status(r.Context()))
}

// writeJSON writes a JSON body; an encoding failure can only be logged by the caller's server.
func writeJSON(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(body) // the status line is already sent; nothing useful remains to do
}

// writeError writes the private API error envelope.
func writeError(w http.ResponseWriter, status int, code, message string) {
	var body archivewire.ErrorBody
	body.Error.Code, body.Error.Message = code, message
	writeJSON(w, status, body)
}
