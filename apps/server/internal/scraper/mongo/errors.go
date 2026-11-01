package scrapermongo

import (
	"context"
	"errors"
	"fmt"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// classifyMongoError preserves context errors and maps transient database
// failures to the stable domain error used by the HTTP adapter.
func classifyMongoError(ctx context.Context, operation string, err error) error {
	switch {
	case ctx.Err() != nil:
		return fmt.Errorf("%s: %w", operation, ctx.Err())
	case mongo.IsNetworkError(err), mongo.IsTimeout(err):
		return fmt.Errorf(
			"%s: %w",
			operation,
			errors.Join(model.ErrDatabaseUnavailable, err),
		)
	default:
		return fmt.Errorf("%s: %w", operation, err)
	}
}

// classifySeedWriteError maps duplicate targets while preserving the driver error.
func classifySeedWriteError(ctx context.Context, operation string, err error) error {
	if mongo.IsDuplicateKeyError(err) {
		return fmt.Errorf("%s: %w", operation, errors.Join(model.ErrDuplicateSeedChannel, err))
	}
	return classifyMongoError(ctx, operation, err)
}
