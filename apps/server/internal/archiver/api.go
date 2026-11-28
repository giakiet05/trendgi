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

// API serves the private job endpoints the server calls (never exposed outside the backend network).
type API struct {
	executor *Executor
	backups  backupLister
	logger   *slog.Logger
}

// NewAPI wires the handlers.
func NewAPI(executor *Executor, backups backupLister, logger *slog.Logger) *API {
	return &API{executor: executor, backups: backups, logger: logger}
}

// Handler returns the routes:
//
//	POST /internal/jobs              submit (202 new, 200 replay of the same command)
//	GET  /internal/jobs/{id}         job snapshot
//	POST /internal/jobs/{id}/cancel  stop before the next step
//	GET  /internal/backups           Mongo backups on the remote, newest first
//	GET  /healthz                    liveness
func (a *API) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("POST /internal/jobs", a.submit)
	mux.HandleFunc("GET /internal/jobs/{id}", a.get)
	mux.HandleFunc("POST /internal/jobs/{id}/cancel", a.cancel)
	mux.HandleFunc("GET /internal/backups", a.listBackups)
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
		a.logger.WarnContext(r.Context(), "list backups failed", "error", err)
		writeError(w, http.StatusBadGateway, archivewire.CodeRemoteFailed, "the archive remote could not be listed")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"items": backups})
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
