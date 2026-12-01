// Package proposal wires admin decisions on keyword proposals derived from topics.
package proposal

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"time"

	proposalhttp "github.com/giakiet05/thesis/apps/server/internal/proposal/http"
	proposalmongo "github.com/giakiet05/thesis/apps/server/internal/proposal/mongo"
	"github.com/giakiet05/thesis/apps/server/internal/proposal/service"
	scrapermongo "github.com/giakiet05/thesis/apps/server/internal/scraper/mongo"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// sweepInterval is how often the keyword expiry sweep runs (ADR-0033).
const sweepInterval = 15 * time.Minute

// Module owns the wired handler and the expiry sweeper; the application owns the database client.
type Module struct {
	handler *proposalhttp.Handler
	sweeper *service.Sweeper
}

// NewModule wires the proposal repository, the scraper keyword repository, the service and the handler without I/O.
func NewModule(database *mongo.Database, logger *slog.Logger) (*Module, error) {
	if database == nil || logger == nil {
		return nil, errors.New("MongoDB database and logger are required")
	}
	proposals, err := proposalmongo.NewRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create keyword proposal repository: %w", err)
	}
	keywords, err := scrapermongo.NewKeywordRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create scraper keyword repository: %w", err)
	}
	svc, err := service.New(proposals, keywords, logger)
	if err != nil {
		return nil, fmt.Errorf("create keyword proposal service: %w", err)
	}
	policies, err := proposalmongo.NewPolicyStore(database)
	if err != nil {
		return nil, fmt.Errorf("create keyword policy store: %w", err)
	}
	activity, err := proposalmongo.NewActivity(database)
	if err != nil {
		return nil, fmt.Errorf("create keyword activity reader: %w", err)
	}
	sweeper, err := service.NewSweeper(policies, proposals, keywords, activity, logger)
	if err != nil {
		return nil, fmt.Errorf("create keyword expiry sweeper: %w", err)
	}
	handler, err := proposalhttp.NewHandler(svc, logger)
	if err != nil {
		return nil, fmt.Errorf("create keyword proposal handler: %w", err)
	}
	svc.WithCaps(policies, keywords)
	return &Module{handler: handler.WithPolicy(sweeper), sweeper: sweeper}, nil
}

// Run sweeps expired proposals and keywords until ctx is cancelled.
func (m *Module) Run(ctx context.Context) {
	if m == nil || m.sweeper == nil {
		return
	}
	m.sweeper.Run(ctx, sweepInterval)
}

// RegisterRoutes attaches the endpoints to the supplied `/keyword-proposals` group.
func (m *Module) RegisterRoutes(group *gin.RouterGroup) error {
	if m == nil || m.handler == nil {
		return errors.New("keyword proposal module is not initialized")
	}
	return proposalhttp.RegisterRoutes(group, m.handler)
}
