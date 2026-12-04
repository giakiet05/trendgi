// Package proposal wires admin decisions on keyword proposals derived from topics.
package proposal

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"sync"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/events"
	"github.com/giakiet05/thesis/apps/server/internal/notify"
	proposalhttp "github.com/giakiet05/thesis/apps/server/internal/proposal/http"
	proposalmongo "github.com/giakiet05/thesis/apps/server/internal/proposal/mongo"
	"github.com/giakiet05/thesis/apps/server/internal/proposal/service"
	scrapermongo "github.com/giakiet05/thesis/apps/server/internal/scraper/mongo"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// sweepInterval is how often the keyword expiry sweep runs (ADR-0033).
const sweepInterval = 15 * time.Minute

// Module owns the wired handler, expiry sweeper and LLM auto-approver; the application owns the database client.
type Module struct {
	handler      *proposalhttp.Handler
	sweeper      *service.Sweeper
	autoApprover *service.AutoApprover
	hub          *events.Hub
}

// notifyAdapter bridges proposal/service auto-approve summaries to internal/notify without creating a package cycle.
type notifyAdapter struct {
	notifier *notify.Service
}

func (a notifyAdapter) NotifyAutoApprove(ctx context.Context, runID string, approved []service.AutoApprovedRecord, pendingRemain int64, occurredAt time.Time) {
	if a.notifier == nil || len(approved) == 0 {
		return
	}
	items := make([]notify.AutoApproveItem, 0, len(approved))
	for _, rec := range approved {
		items = append(items, notify.AutoApproveItem{
			ProposalID: rec.ProposalID,
			Query:      rec.Query,
			TopicID:    rec.TopicID,
			TopicName:  rec.TopicName,
			Sources:    rec.Sources,
			Score:      rec.Score,
			Reason:     rec.Reason,
			TTLHours:   rec.TTLHours,
		})
	}
	a.notifier.NotifyAutoApprove(ctx, notify.AutoApproveSummary{
		RunID:         runID,
		Approved:      items,
		PendingRemain: pendingRemain,
		OccurredAt:    occurredAt,
	})
}

// NewModule wires the proposal repository, scraper keyword repository, service, sweeper, auto-approver and handler without I/O.
func NewModule(database *mongo.Database, logger *slog.Logger, hub *events.Hub, notifier *notify.Service) (*Module, error) {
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
	var autoNotifier service.AutoApproveNotifier
	if notifier != nil {
		autoNotifier = notifyAdapter{notifier: notifier}
	}
	autoApprover, err := service.NewAutoApprover(svc, policies, proposals, activity, autoNotifier, logger)
	if err != nil {
		return nil, fmt.Errorf("create keyword auto-approver: %w", err)
	}
	handler, err := proposalhttp.NewHandler(svc, logger)
	if err != nil {
		return nil, fmt.Errorf("create keyword proposal handler: %w", err)
	}
	svc.WithCaps(policies, keywords)
	return &Module{
		handler:      handler.WithPolicy(sweeper),
		sweeper:      sweeper,
		autoApprover: autoApprover,
		hub:          hub,
	}, nil
}

// Run sweeps expired proposals and keywords and listens for completed live runs for LLM auto-approval until ctx is cancelled.
func (m *Module) Run(ctx context.Context) {
	if m == nil {
		return
	}
	var loops sync.WaitGroup
	if m.sweeper != nil {
		loops.Go(func() { m.sweeper.Run(ctx, sweepInterval) })
	}
	if m.autoApprover != nil && m.hub != nil {
		loops.Go(func() { m.autoApprover.RunEventLoop(ctx, m.hub) })
	}
	loops.Wait()
}

// RegisterRoutes attaches the endpoints to the supplied `/keyword-proposals` group.
func (m *Module) RegisterRoutes(group *gin.RouterGroup) error {
	if m == nil || m.handler == nil {
		return errors.New("keyword proposal module is not initialized")
	}
	return proposalhttp.RegisterRoutes(group, m.handler)
}
