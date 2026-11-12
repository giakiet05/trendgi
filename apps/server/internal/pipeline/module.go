// Package pipeline wires Backend-orchestrated pipeline runs and Processor data reads.
package pipeline

import (
	"context"
	"errors"
	"fmt"
	"log/slog"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	pipelinehttp "github.com/giakiet05/thesis/apps/server/internal/pipeline/http"
	pipelinemongo "github.com/giakiet05/thesis/apps/server/internal/pipeline/mongo"
	"github.com/giakiet05/thesis/apps/server/internal/pipeline/remote"
	"github.com/giakiet05/thesis/apps/server/internal/pipeline/service"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// Module owns the wired handler and run tracker; the application owns the database client.
type Module struct {
	handler *pipelinehttp.Handler
	service *service.Service
}

// NewModule wires repositories, the worker client, the service and the handler without I/O.
func NewModule(database *mongo.Database, logger *slog.Logger, processor config.ProcessorConfig, tracker config.ScraperConfig) (*Module, error) {
	if database == nil || logger == nil {
		return nil, errors.New("MongoDB database and logger are required")
	}
	runs, err := pipelinemongo.NewRunRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create pipeline run repository: %w", err)
	}
	documents, err := pipelinemongo.NewDocumentRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create document repository: %w", err)
	}
	worker, err := remote.NewWorkerClient(processor.URL, processor.RequestTimeout)
	if err != nil {
		return nil, fmt.Errorf("create processor worker client: %w", err)
	}
	svc, err := service.New(runs, documents, worker, logger, service.Options{PollInterval: tracker.PollInterval, UnavailableTimeout: tracker.UnavailableTimeout})
	if err != nil {
		return nil, fmt.Errorf("create pipeline service: %w", err)
	}
	handler, err := pipelinehttp.NewHandler(svc, logger)
	if err != nil {
		return nil, fmt.Errorf("create pipeline handler: %w", err)
	}
	return &Module{handler: handler, service: svc}, nil
}

// RegisterRoutes attaches the endpoints to the supplied `/pipeline` group.
func (m *Module) RegisterRoutes(group *gin.RouterGroup) error {
	if m == nil || m.handler == nil {
		return errors.New("pipeline module is not initialized")
	}
	return pipelinehttp.RegisterRoutes(group, m.handler)
}

// Run reconciles active pipeline runs until ctx is cancelled.
func (m *Module) Run(ctx context.Context) { m.service.Run(ctx) }
