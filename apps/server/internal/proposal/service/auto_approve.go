package service

import (
	"context"
	"errors"
	"log/slog"
	"sort"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/events"
	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

const autoApproveRunTimeout = 30 * time.Second

// PendingProposalReader lists live pending proposals eligible for auto-approval.
type PendingProposalReader interface {
	PendingProposals(ctx context.Context) ([]model.KeywordProposal, error)
}

// LiveRunChecker verifies that a completed pipeline run belongs to the live namespace (not backtest).
type LiveRunChecker interface {
	IsLivePipelineRun(ctx context.Context, runID string) (bool, error)
}

// AutoApprovedRecord describes one proposal automatically approved by the LLM in a run.
type AutoApprovedRecord struct {
	ProposalID string
	Query      string
	TopicID    string
	TopicName  string
	Sources    []string
	Score      int
	Reason     string
	TTLHours   int
}

// AutoApproveNotifier delivers one grouped notification per run after automatic approvals complete.
type AutoApproveNotifier interface {
	NotifyAutoApprove(ctx context.Context, runID string, approved []AutoApprovedRecord, pendingRemain int64, occurredAt time.Time)
}

// AutoApproveOutcome reports what one auto-approve pass decided.
type AutoApproveOutcome struct {
	Approved      int
	SkippedCap    bool
	PendingRemain int64
}

// AutoApprover evaluates live reviewed PENDING proposals after each completed processing run (plan v0.9 3.14, ADR-0041).
// It keeps the existing batch cadence: keywords become active for the next scheduled scrape without starting an immediate loop.
type AutoApprover struct {
	service  *Service
	policies PolicyStore
	pending  PendingProposalReader
	runs     LiveRunChecker
	notifier AutoApproveNotifier
	logger   *slog.Logger
	now      func() time.Time
}

// NewAutoApprover builds an AutoApprover; policies, service, pending reader and logger are required.
func NewAutoApprover(
	service *Service,
	policies PolicyStore,
	pending PendingProposalReader,
	runs LiveRunChecker,
	notifier AutoApproveNotifier,
	logger *slog.Logger,
) (*AutoApprover, error) {
	if service == nil || policies == nil || pending == nil || logger == nil {
		return nil, errors.New("proposal service, policy store, pending reader and logger are required")
	}
	return &AutoApprover{
		service:  service,
		policies: policies,
		pending:  pending,
		runs:     runs,
		notifier: notifier,
		logger:   logger,
		now:      time.Now,
	}, nil
}

// RunEventLoop listens for completed pipeline runs on hub and evaluates auto-approval until ctx is cancelled.
func (a *AutoApprover) RunEventLoop(ctx context.Context, hub *events.Hub) {
	if a == nil || hub == nil {
		return
	}
	ch, stop := hub.Subscribe()
	defer stop()
	for {
		select {
		case <-ctx.Done():
			return
		case ev := <-ch:
			if ev.Type != events.TypePipelineRun || ev.Status != "COMPLETED" || ev.ID == "" {
				continue
			}
			runCtx, cancel := context.WithTimeout(ctx, autoApproveRunTimeout)
			_, err := a.ProcessRun(runCtx, ev.ID)
			cancel()
			if err != nil && !errors.Is(err, context.Canceled) {
				a.logger.WarnContext(ctx, "llm auto-approve pass failed", "run_id", ev.ID, "error", err)
			}
		}
	}
}

// ProcessRun approves eligible live PENDING proposals after a live pipeline run completes and emits one grouped notification.
func (a *AutoApprover) ProcessRun(ctx context.Context, runID string) (AutoApproveOutcome, error) {
	now := a.now().UTC()
	policy, err := a.policies.Current(ctx, now)
	if err != nil {
		return AutoApproveOutcome{}, err
	}
	if !policy.AutoApprove {
		return AutoApproveOutcome{}, nil
	}
	if a.runs != nil {
		live, err := a.runs.IsLivePipelineRun(ctx, runID)
		if err != nil {
			return AutoApproveOutcome{}, err
		}
		if !live {
			a.logger.DebugContext(ctx, "skipping llm auto-approve for non-live run", "run_id", runID)
			return AutoApproveOutcome{}, nil
		}
	}

	pending, err := a.pending.PendingProposals(ctx)
	if err != nil {
		return AutoApproveOutcome{}, err
	}
	candidates := make([]model.KeywordProposal, 0, len(pending))
	for _, p := range pending {
		if eligibleForAutoApprove(p, policy.AutoApproveMinScore) {
			candidates = append(candidates, p)
		}
	}
	if len(candidates) == 0 {
		return AutoApproveOutcome{PendingRemain: int64(len(pending))}, nil
	}

	// Highest LLM score first so system-wide caps always favor the strongest proposals.
	sort.SliceStable(candidates, func(i, j int) bool {
		si, sj := *candidates[i].Review.Score, *candidates[j].Review.Score
		if si != sj {
			return si > sj
		}
		return candidates[i].CreatedAt.Before(candidates[j].CreatedAt)
	})

	sources := policy.AutoApproveSources
	if len(sources) == 0 {
		sources = model.DefaultAutoApproveSources()
	}
	approved := make([]AutoApprovedRecord, 0, len(candidates))
	skippedCap := false
	for _, p := range candidates {
		decided, err := a.service.ApproveAsLLM(ctx, p.ID, sources, p.Revision)
		if err != nil {
			switch {
			case errors.Is(err, model.ErrKeywordCapReached):
				skippedCap = true
				a.logger.InfoContext(ctx, "llm auto-approve stopped at system keyword cap", "run_id", runID, "proposal_id", p.ID, "query", p.Query)
			case errors.Is(err, model.ErrDecisionConflict), errors.Is(err, model.ErrNotLive):
				a.logger.DebugContext(ctx, "llm auto-approve skipped proposal", "run_id", runID, "proposal_id", p.ID, "reason", err)
			default:
				a.logger.WarnContext(ctx, "llm auto-approve failed for proposal", "run_id", runID, "proposal_id", p.ID, "query", p.Query, "error", err)
			}
			if skippedCap {
				break
			}
			continue
		}
		approved = append(approved, AutoApprovedRecord{
			ProposalID: decided.ID,
			Query:      decided.Query,
			TopicID:    decided.TopicID,
			TopicName:  decided.TopicName,
			Sources:    sourceStrings(sources),
			Score:      *p.Review.Score,
			Reason:     p.Review.Reason,
			TTLHours:   policy.KeywordTTLHours,
		})
	}

	remain := int64(len(pending) - len(approved))
	if remain < 0 {
		remain = 0
	}
	if len(approved) > 0 && a.notifier != nil {
		a.notifier.NotifyAutoApprove(ctx, runID, approved, remain, a.now().UTC())
	}
	return AutoApproveOutcome{
		Approved:      len(approved),
		SkippedCap:    skippedCap,
		PendingRemain: remain,
	}, nil
}

func eligibleForAutoApprove(p model.KeywordProposal, minScore int) bool {
	if !p.IsLive() || p.Status != model.StatusPending || p.Review == nil {
		return false
	}
	if p.Review.Status != "OK" || p.Review.Decision != "APPROVE" || p.Review.Score == nil {
		return false
	}
	return *p.Review.Score >= minScore
}

func sourceStrings(sources []scrapermodel.Source) []string {
	out := make([]string, 0, len(sources))
	for _, s := range sources {
		out = append(out, string(s))
	}
	return out
}
