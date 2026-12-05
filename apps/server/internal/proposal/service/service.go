// Package service decides keyword proposals and turns approved ones into scraper keywords.
package service

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/google/uuid"
)

// Repository persists proposals with compare-and-set decisions.
type Repository interface {
	// List returns a page of proposals newest first.
	List(context.Context, model.ListOptions) (model.Page, error)
	// FindByID returns one proposal or ErrProposalNotFound.
	FindByID(context.Context, string) (model.KeywordProposal, error)
	// Decide applies a decision to a PENDING proposal at the expected revision,
	// or returns ErrDecisionConflict with the current proposal.
	Decide(context.Context, string, int64, model.Decision) (model.KeywordProposal, error)
	// Restore moves an EXPIRED proposal back to PENDING at the expected revision.
	Restore(context.Context, string, int64, time.Time) (model.KeywordProposal, error)
}

// KeywordStore creates and reactivates scraper keywords; it is the scraper module's keyword repository.
type KeywordStore interface {
	// Create inserts a keyword; a duplicate source/query returns scrapermodel.ErrDuplicateKeyword.
	Create(context.Context, scrapermodel.ScraperKeyword) (scrapermodel.ScraperKeyword, error)
	// FindByQuery returns the keyword of a source with this normalized query, or scrapermodel.ErrKeywordNotFound.
	FindByQuery(context.Context, scrapermodel.Source, string) (scrapermodel.ScraperKeyword, error)
	// SaveLifecycle updates activation and lifecycle fields when reactivating an existing keyword.
	SaveLifecycle(context.Context, scrapermodel.ScraperKeyword) error
}

// Service validates admin decisions on keyword proposals.
type Service struct {
	proposals Repository
	keywords  KeywordStore
	policies  PolicyStore
	lifecycle LifecycleKeywords
	logger    *slog.Logger
	now       func() time.Time
}

// New constructs a service; nil dependencies return an error.
func New(proposals Repository, keywords KeywordStore, logger *slog.Logger) (*Service, error) {
	if proposals == nil || keywords == nil || logger == nil {
		return nil, errors.New("proposal repository, keyword store and logger are required")
	}
	return &Service{proposals: proposals, keywords: keywords, logger: logger, now: time.Now}, nil
}

// List validates the filter and returns one page.
func (s *Service) List(ctx context.Context, options model.ListOptions) (model.Page, error) {
	if err := model.ValidateListOptions(options); err != nil {
		return model.Page{}, err
	}
	page, err := s.proposals.List(ctx, options)
	if err != nil {
		return model.Page{}, fmt.Errorf("list keyword proposals: %w", err)
	}
	return page, nil
}

// Approve creates one active TOPIC keyword per source and marks the proposal APPROVED.
//
// A source that already has the query keeps its keyword, which is linked instead of
// duplicated. Keywords are created before the compare-and-set, so a retry after a
// failed decision finds and links them. Replaying the approval that produced
// `expected+1` returns the proposal unchanged.
//
// Returns validation errors, ErrInvalidID, ErrProposalNotFound, ErrNotLive, ErrDecisionConflict
// or wrapped persistence errors.
func (s *Service) Approve(ctx context.Context, id string, sources []scrapermodel.Source, expected int64) (model.KeywordProposal, error) {
	return s.approveWithActor(ctx, id, sources, expected, model.DecidedByAdmin, nil)
}

// ApproveReplacing approves like Approve, first turning off the topic's active queries in replace (the admin's
// choice when the topic is at its keyword cap). An empty replace falls back to replacing the oldest queries.
//
// Returns the errors of Approve, and a `replace_queries` validation error when replace names a query that is
// not an active keyword of the proposal's topic.
func (s *Service) ApproveReplacing(ctx context.Context, id string, sources []scrapermodel.Source, expected int64, replace []string) (model.KeywordProposal, error) {
	return s.approveWithActor(ctx, id, sources, expected, model.DecidedByAdmin, replace)
}

// ApproveAsLLM approves one live pending proposal on behalf of LLM auto-approve (plan v0.9 3.14, ADR-0041).
// It reuses the exact same validation, live-only guard, caps and keyword activation logic as Approve.
func (s *Service) ApproveAsLLM(ctx context.Context, id string, sources []scrapermodel.Source, expected int64) (model.KeywordProposal, error) {
	return s.approveWithActor(ctx, id, sources, expected, model.DecidedByLLM, nil)
}

// approveWithActor runs the shared approval: validation, caps (replacing the chosen or oldest topic queries),
// keyword activation and the compare-and-set decision recorded under actor.
func (s *Service) approveWithActor(ctx context.Context, id string, sources []scrapermodel.Source, expected int64, actor string, replace []string) (model.KeywordProposal, error) {
	if err := validateID(id); err != nil {
		return model.KeywordProposal{}, err
	}
	if err := model.ValidateSources(sources); err != nil {
		return model.KeywordProposal{}, err
	}
	proposal, err := s.pending(ctx, id, expected, model.ActionApprove)
	if err != nil || proposal.Status == model.StatusApproved {
		return proposal, err
	}
	now := s.now().UTC().Truncate(time.Millisecond)
	if err := s.enforceCaps(ctx, proposal, now, replace); err != nil {
		return model.KeywordProposal{}, err
	}
	linked := make([]model.LinkedKeyword, 0, len(sources))
	for _, source := range sources {
		keyword, err := s.ensureKeyword(ctx, proposal, source, now)
		if err != nil {
			return model.KeywordProposal{}, err
		}
		linked = append(linked, keyword)
	}
	decided, err := s.proposals.Decide(ctx, id, expected, model.Decision{
		Status:    model.StatusApproved,
		DecidedAt: now,
		DecidedBy: actor,
		Keywords:  linked,
	})
	if err != nil {
		return decided, fmt.Errorf("approve keyword proposal %q: %w", id, err)
	}
	s.logger.InfoContext(ctx, "keyword proposal approved", "proposal_id", id, "topic_id", proposal.TopicID, "query", proposal.Query, "keywords", len(linked), "decided_by", actor)
	return decided, nil
}

// Reject marks a pending proposal REJECTED so the Processor never proposes its query again.
//
// Replaying the rejection that produced `expected+1` returns the proposal unchanged.
func (s *Service) Reject(ctx context.Context, id string, expected int64) (model.KeywordProposal, error) {
	if err := validateID(id); err != nil {
		return model.KeywordProposal{}, err
	}
	proposal, err := s.pending(ctx, id, expected, model.ActionReject)
	if err != nil || proposal.Status == model.StatusRejected {
		return proposal, err
	}
	now := s.now().UTC().Truncate(time.Millisecond)
	decided, err := s.proposals.Decide(ctx, id, expected, model.Decision{Status: model.StatusRejected, DecidedAt: now, DecidedBy: model.DecidedByAdmin})
	if err != nil {
		return decided, fmt.Errorf("reject keyword proposal %q: %w", id, err)
	}
	s.logger.InfoContext(ctx, "keyword proposal rejected", "proposal_id", id, "topic_id", proposal.TopicID, "query", proposal.Query)
	return decided, nil
}

// Restore moves an EXPIRED (archived) live proposal back to PENDING with a fresh TTL.
//
// Replaying the restore that produced `expected+1` returns the proposal unchanged.
func (s *Service) Restore(ctx context.Context, id string, expected int64) (model.KeywordProposal, error) {
	if err := validateID(id); err != nil {
		return model.KeywordProposal{}, err
	}
	proposal, err := s.proposals.FindByID(ctx, id)
	if err != nil {
		return model.KeywordProposal{}, fmt.Errorf("load keyword proposal %q: %w", id, err)
	}
	if !proposal.IsLive() {
		return proposal, fmt.Errorf("restore keyword proposal %q of series %q: %w", id, *proposal.Namespace, model.ErrNotLive)
	}
	if proposal.Revision == expected+1 && proposal.Status == model.StatusPending {
		return proposal, nil
	}
	if proposal.Revision != expected {
		return proposal, model.ErrDecisionConflict
	}
	if _, err := model.Transition(proposal.Status, model.ActionRestore); err != nil {
		return proposal, err
	}
	now := s.now().UTC().Truncate(time.Millisecond)
	restored, err := s.proposals.Restore(ctx, id, expected, now)
	if err != nil {
		return restored, fmt.Errorf("restore keyword proposal %q: %w", id, err)
	}
	s.logger.InfoContext(ctx, "keyword proposal restored", "proposal_id", id, "topic_id", proposal.TopicID, "query", proposal.Query)
	return restored, nil
}

// pending loads a proposal and checks that it is live, the expected revision and the transition.
//
// A proposal already decided by this same action at `expected+1` is returned as is
// (status equals the action's target), so a lost HTTP response can be retried safely.
// A backtest proposal returns ErrNotLive: deciding it would let an experiment change live scraping (ADR-0038).
func (s *Service) pending(ctx context.Context, id string, expected int64, action string) (model.KeywordProposal, error) {
	proposal, err := s.proposals.FindByID(ctx, id)
	if err != nil {
		return model.KeywordProposal{}, fmt.Errorf("load keyword proposal %q: %w", id, err)
	}
	if !proposal.IsLive() {
		return proposal, fmt.Errorf("decide keyword proposal %q of series %q: %w", id, *proposal.Namespace, model.ErrNotLive)
	}
	target, err := model.Transition(model.StatusPending, action)
	if err != nil {
		return model.KeywordProposal{}, err
	}
	if proposal.Revision == expected+1 && proposal.Status == target {
		return proposal, nil
	}
	if proposal.Revision != expected {
		return proposal, model.ErrDecisionConflict
	}
	if _, err := model.Transition(proposal.Status, action); err != nil {
		return proposal, err
	}
	return proposal, nil
}

// ensureKeyword creates the TOPIC keyword of one source or links the existing one.
func (s *Service) ensureKeyword(ctx context.Context, proposal model.KeywordProposal, source scrapermodel.Source, now time.Time) (model.LinkedKeyword, error) {
	keywordID, err := uuid.NewV7()
	if err != nil {
		return model.LinkedKeyword{}, fmt.Errorf("create keyword ID: %w", err)
	}
	topicID := proposal.TopicID
	origin := scrapermodel.KeywordOrigin{Type: scrapermodel.KeywordOriginTopic, TopicID: &topicID}
	// Keep the topic name of the approval moment; later analyses may rename the topic.
	if proposal.TopicName != "" {
		topicName := proposal.TopicName
		origin.TopicName = &topicName
	}
	created, err := s.keywords.Create(ctx, scrapermodel.ScraperKeyword{
		ID: keywordID.String(), Source: source, Query: proposal.Query, IsActive: true,
		Origin: origin, CreatedAt: now, UpdatedAt: now, ActivatedAt: &now,
	})
	if err == nil {
		return model.LinkedKeyword{Source: source, KeywordID: created.ID, Created: true}, nil
	}
	if !errors.Is(err, scrapermodel.ErrDuplicateKeyword) {
		return model.LinkedKeyword{}, keywordError(fmt.Sprintf("create %s keyword for proposal %q", source, proposal.ID), err)
	}
	existing, err := s.keywords.FindByQuery(ctx, source, proposal.Query)
	if err != nil {
		return model.LinkedKeyword{}, keywordError(fmt.Sprintf("find existing %s keyword for proposal %q", source, proposal.ID), err)
	}
	if existing.IsActive {
		return model.LinkedKeyword{Source: source, KeywordID: existing.ID, Created: false}, nil
	}
	// Reactivating an expired, archived or disabled keyword resets its TTL from now while preserving hit history (plan v0.9 3.13).
	activated := now
	existing.IsActive = true
	existing.ActivatedAt = &activated
	existing.ArchivedAt = nil
	existing.DisabledAt = nil
	existing.DisabledReason = ""
	existing.FlaggedReason = ""
	existing.EmptyCrawls = 0
	existing.UpdatedAt = now
	if err := s.keywords.SaveLifecycle(ctx, existing); err != nil {
		return model.LinkedKeyword{}, keywordError(fmt.Sprintf("reactivate %s keyword for proposal %q", source, proposal.ID), err)
	}
	return model.LinkedKeyword{Source: source, KeywordID: existing.ID, Created: false, Reactivated: true}, nil
}

// keywordError wraps a scraper keyword failure and maps its unavailable database to this module's error.
func keywordError(operation string, err error) error {
	if errors.Is(err, scrapermodel.ErrDatabaseUnavailable) {
		return fmt.Errorf("%s: %w", operation, errors.Join(model.ErrDatabaseUnavailable, err))
	}
	return fmt.Errorf("%s: %w", operation, err)
}

// validateID accepts canonical RFC 4122 UUIDs of any version (the Processor writes UUIDv5).
func validateID(id string) error {
	parsed, err := uuid.Parse(id)
	if err != nil || parsed.Variant() != uuid.RFC4122 || parsed.String() != id {
		return model.ErrInvalidID
	}
	return nil
}
