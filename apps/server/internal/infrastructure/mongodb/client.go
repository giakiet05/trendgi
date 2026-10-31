// Package mongodb owns the shared MongoDB client and database lifecycle.
package mongodb

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Config contains the settings required to create the shared MongoDB client.
type Config struct {
	URI              string
	Database         string
	ConnectTimeout   time.Duration
	OperationTimeout time.Duration
	MaxPoolSize      uint64
}

// Client owns one process-wide MongoDB connection pool and selected database.
type Client struct {
	client   *mongo.Client
	database *mongo.Database
}

// Connect validates config and creates a lazy process-wide MongoDB client.
// Reachability is checked separately through Check so temporary database
// outages make the server unready without preventing its process from starting.
func Connect(config Config) (*Client, error) {
	if err := validateConfig(config); err != nil {
		return nil, err
	}

	clientOptions := options.Client().
		ApplyURI(config.URI).
		SetConnectTimeout(config.ConnectTimeout).
		SetServerSelectionTimeout(config.ConnectTimeout).
		SetTimeout(config.OperationTimeout).
		SetMaxPoolSize(config.MaxPoolSize)

	client, err := mongo.Connect(clientOptions)
	if err != nil {
		return nil, fmt.Errorf("create MongoDB client: %w", err)
	}

	return &Client{
		client:   client,
		database: client.Database(config.Database),
	}, nil
}

// Database returns the selected database for module-specific repositories.
func (c *Client) Database() *mongo.Database {
	if c == nil {
		return nil
	}

	return c.database
}

// Name returns the dependency name exposed by readiness diagnostics.
func (c *Client) Name() string {
	return "mongodb"
}

// Check pings MongoDB within the caller's deadline.
func (c *Client) Check(ctx context.Context) error {
	if c == nil || c.client == nil {
		return errors.New("MongoDB client is not initialized")
	}
	if err := c.client.Ping(ctx, nil); err != nil {
		return fmt.Errorf("ping MongoDB: %w", err)
	}

	return nil
}

// Disconnect closes the shared MongoDB connection pool within the deadline.
func (c *Client) Disconnect(ctx context.Context) error {
	if c == nil || c.client == nil {
		return nil
	}
	if err := c.client.Disconnect(ctx); err != nil {
		return fmt.Errorf("disconnect MongoDB: %w", err)
	}

	return nil
}

// validateConfig rejects incomplete or nonpositive MongoDB client settings.
func validateConfig(config Config) error {
	if strings.TrimSpace(config.URI) == "" {
		return errors.New("MongoDB URI is required")
	}
	if strings.TrimSpace(config.Database) == "" {
		return errors.New("MongoDB database is required")
	}
	if config.ConnectTimeout <= 0 {
		return errors.New("MongoDB connect timeout must be positive")
	}
	if config.OperationTimeout <= 0 {
		return errors.New("MongoDB operation timeout must be positive")
	}
	if config.MaxPoolSize == 0 {
		return errors.New("MongoDB max pool size must be positive")
	}

	return nil
}
