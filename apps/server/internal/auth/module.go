package auth

import (
	"errors"
	"fmt"
	"log/slog"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// CallbackPath is where the provider returns the browser; register it as a redirect URI.
const CallbackPath = "/api/v1/auth/callback"

// Module owns the auth service, handler and middleware.
type Module struct {
	handler    *Handler
	middleware gin.HandlerFunc
}

// NewModule wires the store, provider, service and handler without I/O (the provider discovers lazily).
func NewModule(database *mongo.Database, cfg config.AuthConfig, logger *slog.Logger) (*Module, error) {
	if database == nil || logger == nil {
		return nil, errors.New("MongoDB database and logger are required")
	}
	store, err := NewMongoStore(database)
	if err != nil {
		return nil, fmt.Errorf("create auth store: %w", err)
	}
	disabled := cfg.Mode == config.AuthModeOff
	var provider Provider
	if !disabled {
		provider = NewOIDCProvider(cfg.Issuer, cfg.ClientID, cfg.ClientSecret, cfg.PublicURL+CallbackPath)
	} else {
		logger.Warn("authentication is off: every request acts as an admin (AUTH_MODE=off, dev mode only)")
	}
	service, err := NewService(store, provider, Options{Disabled: disabled, BootstrapAdmin: cfg.BootstrapAdminEmail,
		SessionTTL: cfg.SessionTTL, ServiceToken: cfg.ServiceToken}, logger)
	if err != nil {
		return nil, fmt.Errorf("create auth service: %w", err)
	}
	handler, err := NewHandler(service, logger, cfg.SecureCookies(), cfg.SessionTTL)
	if err != nil {
		return nil, fmt.Errorf("create auth handler: %w", err)
	}
	return &Module{handler: handler, middleware: Middleware(service, cfg.PublicURL, logger)}, nil
}

// Middleware returns the access check for the `/api/v1/admin` group.
func (m *Module) Middleware() gin.HandlerFunc { return m.middleware }

// RegisterRoutes attaches sign-in routes to `/api/v1/auth` and the Access tab to `/api/v1/admin/system/access`.
func (m *Module) RegisterRoutes(public, access *gin.RouterGroup) {
	RegisterPublicRoutes(public, m.handler)
	RegisterAccessRoutes(access, m.handler)
}
