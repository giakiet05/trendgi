// Package scraper assembles scraper control services and their adapters.
package scraper

import (
	"errors"
	"fmt"
	"log/slog"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/http/handler"
	scraperrouter "github.com/giakiet05/thesis/apps/server/internal/scraper/http/router"
	scrapermongo "github.com/giakiet05/thesis/apps/server/internal/scraper/mongo"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/service"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// Module owns the wired scraper HTTP handlers; the application owns shared resources.
type Module struct {
	configHandler      *handler.ConfigHandler
	seedChannelHandler *handler.SeedChannelHandler
	keywordHandler     *handler.KeywordHandler
}

// NewModule wires scraper repositories, services, and handlers from shared dependencies.
// Nil database/logger or constructor failures return an error. It performs no
// MongoDB operations and does not own or close the supplied database client.
func NewModule(database *mongo.Database, logger *slog.Logger) (*Module, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	if logger == nil {
		return nil, errors.New("logger is required")
	}
	configRepository, err := scrapermongo.NewConfigRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create scraper config repository: %w", err)
	}
	configService, err := service.NewConfigService(configRepository)
	if err != nil {
		return nil, fmt.Errorf("create scraper config service: %w", err)
	}
	configHandler, err := handler.NewConfigHandler(configService, logger)
	if err != nil {
		return nil, fmt.Errorf("create scraper config handler: %w", err)
	}
	seedRepository, err := scrapermongo.NewSeedChannelRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create seed channel repository: %w", err)
	}
	seedService, err := service.NewSeedChannelService(seedRepository)
	if err != nil {
		return nil, fmt.Errorf("create seed channel service: %w", err)
	}
	seedHandler, err := handler.NewSeedChannelHandler(seedService, logger)
	if err != nil {
		return nil, fmt.Errorf("create seed channel handler: %w", err)
	}
	keywordRepository, err := scrapermongo.NewKeywordRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create keyword repository: %w", err)
	}
	keywordService, err := service.NewKeywordService(keywordRepository)
	if err != nil {
		return nil, fmt.Errorf("create keyword service: %w", err)
	}
	keywordHandler, err := handler.NewKeywordHandler(keywordService, logger)
	if err != nil {
		return nil, fmt.Errorf("create keyword handler: %w", err)
	}
	return &Module{configHandler: configHandler, seedChannelHandler: seedHandler, keywordHandler: keywordHandler}, nil
}

// RegisterRoutes attaches source-scoped endpoints to the supplied scraper group.
// Nil groups or incomplete modules fail before registering any endpoint.
func (m *Module) RegisterRoutes(scrapers *gin.RouterGroup) error {
	if scrapers == nil {
		return errors.New("scraper route group is required")
	}
	if m == nil || m.configHandler == nil || m.seedChannelHandler == nil || m.keywordHandler == nil {
		return errors.New("scraper module is not initialized")
	}
	sourceRoutes := scrapers.Group("/:source")
	if err := scraperrouter.RegisterConfigRoutes(sourceRoutes, m.configHandler); err != nil {
		return fmt.Errorf("register scraper config routes: %w", err)
	}
	if err := scraperrouter.RegisterSeedChannelRoutes(sourceRoutes, m.seedChannelHandler); err != nil {
		return fmt.Errorf("register seed channel routes: %w", err)
	}
	if err := scraperrouter.RegisterKeywordRoutes(sourceRoutes, m.keywordHandler); err != nil {
		return fmt.Errorf("register keyword routes: %w", err)
	}
	return nil
}
