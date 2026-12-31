package notify

import (
	"context"
	"errors"
	"log/slog"
	"sync"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	"github.com/giakiet05/thesis/apps/server/internal/events"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

const digestCheckInterval = time.Minute

// Module wires the notification service, HTTP handler and background loops.
type Module struct {
	service             *Service
	handler             *Handler
	hub                 *events.Hub
	memoryAlertInterval time.Duration
}

// NewModule builds the notification module without performing network I/O.
func NewModule(database *mongo.Database, logger *slog.Logger, cfg config.NotifyConfig, hub *events.Hub) (*Module, error) {
	if database == nil || logger == nil {
		return nil, errors.New("MongoDB database and logger are required")
	}
	repo, err := NewRepository(database)
	if err != nil {
		return nil, err
	}
	repo.SetReportLimits(cfg.ProcessorMemoryLimitMB, cfg.MemoryAlertThresholdPercent)
	email := NewEmailNotifier(cfg)
	telegram := NewTelegramNotifier(cfg, "", nil)
	var publisher events.Publisher = events.Nop{}
	if hub != nil {
		publisher = hub
	}
	service, err := NewService(repo, repo, email, telegram, publisher, logger, Options{
		PublicURL:                   cfg.PublicURL,
		EnvMode:                     string(cfg.Mode),
		PrometheusURL:               cfg.PrometheusURL,
		MemoryAlertThresholdPercent: cfg.MemoryAlertThresholdPercent,
		MemoryAlertInterval:         cfg.MemoryAlertInterval,
		MemoryAlertCooldown:         cfg.MemoryAlertCooldown,
	})
	if err != nil {
		return nil, err
	}
	handler, err := NewHandler(service, logger)
	if err != nil {
		return nil, err
	}
	return &Module{service: service, handler: handler, hub: hub, memoryAlertInterval: cfg.MemoryAlertInterval}, nil
}

// Service returns the underlying Service so other modules (such as 3.14 auto-approve) can emit grouped summaries.
func (m *Module) Service() *Service {
	if m == nil {
		return nil
	}
	return m.service
}

// RegisterRoutes attaches the notification endpoints under `/notifications`.
func (m *Module) RegisterRoutes(group *gin.RouterGroup) error {
	if m == nil {
		return errors.New("notification module is not initialized")
	}
	return RegisterRoutes(group, m.handler)
}

// Run starts the scheduled digest loop and the hub event alert listener until ctx is cancelled.
func (m *Module) Run(ctx context.Context) {
	if m == nil || m.service == nil {
		return
	}
	var loops sync.WaitGroup
	loops.Go(func() { m.service.RunDigestLoop(ctx, digestCheckInterval) })
	loops.Go(func() { m.service.RunMemoryMonitorLoop(ctx, m.memoryAlertInterval) })
	if m.hub != nil {
		loops.Go(func() { m.service.RunEventLoop(ctx, m.hub) })
	}
	loops.Wait()
}
