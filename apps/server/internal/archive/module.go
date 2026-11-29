package archive

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"sync"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	"github.com/giakiet05/thesis/apps/server/internal/events"
	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// Loop intervals of the scheduler and the tracker.
const (
	scheduleInterval = 30 * time.Second
	trackInterval    = 3 * time.Second
)

// Module wires the archive service, handler and background loops.
type Module struct {
	service *Service
	handler *Handler
}

// NewModule builds the module without I/O.
//
// Parameters:
//   - cfg: private API of the archiver service and the Drive OAuth client (ADR-0032).
//
// Errors: invalid dependencies or URL.
func NewModule(database *mongo.Database, logger *slog.Logger, cfg config.ArchiverConfig, publisher events.Publisher) (*Module, error) {
	if database == nil || logger == nil {
		return nil, errors.New("MongoDB database and logger are required")
	}
	repository, err := NewRepository(database)
	if err != nil {
		return nil, err
	}
	client, err := NewClient(cfg.URL, cfg.RequestTimeout)
	if err != nil {
		return nil, fmt.Errorf("create archiver client: %w", err)
	}
	logs, err := runlogs.NewRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create run log repository: %w", err)
	}
	service, err := NewService(repository, client, logs, publisher, logger, Options{})
	if err != nil {
		return nil, err
	}
	logHandler, err := runlogs.NewHandler(logs, logger)
	if err != nil {
		return nil, fmt.Errorf("create run log handler: %w", err)
	}
	var oauth DriveOAuth
	redirectURI := ""
	if cfg.DriveConnectEnabled() {
		redirectURI = cfg.PublicURL + DriveCallbackPath
		oauth = NewGoogleDriveOAuth(cfg.DriveClientID, cfg.DriveClientSecret, redirectURI)
	}
	drive, err := NewDriveService(client, oauth, cfg.DriveClientID, cfg.DriveClientSecret, redirectURI)
	if err != nil {
		return nil, err
	}
	handler, err := NewHandler(service, drive, logHandler, logger)
	if err != nil {
		return nil, err
	}
	return &Module{service: service, handler: handler}, nil
}

// RegisterRoutes attaches the endpoints to the `/archive` group.
func (m *Module) RegisterRoutes(group *gin.RouterGroup) error {
	if m == nil {
		return errors.New("archive module is not initialized")
	}
	return RegisterRoutes(group, m.handler)
}

// Run drives the daily schedule and reconciles active runs until ctx is cancelled.
func (m *Module) Run(ctx context.Context) {
	var loops sync.WaitGroup
	loops.Go(func() { m.service.RunSchedule(ctx, scheduleInterval) })
	loops.Go(func() { m.service.RunTracker(ctx, trackInterval) })
	loops.Wait()
}
