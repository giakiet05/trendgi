package service

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// topicDormantAfter mirrors the Processor's DORMANT_AFTER: a topic not continued for 24 hours is no longer ACTIVE.
const topicDormantAfter = 24 * time.Hour

// PolicyStore reads and replaces the keyword policy.
type PolicyStore interface {
	// Current returns the stored policy, seeding defaults on first read.
	Current(context.Context, time.Time) (model.Policy, error)
	// Replace stores a policy at the expected revision or returns ErrPolicyConflict.
	Replace(context.Context, int64, model.Policy, time.Time) (model.Policy, error)
}

// PendingSource lists pending and expired proposals, closes pending ones, and removes expired ones past retention.
type PendingSource interface {
	// PendingProposals returns every live PENDING proposal, oldest first.
	PendingProposals(context.Context) ([]model.KeywordProposal, error)
	// ExpiredProposals returns every live EXPIRED proposal for archive retention cleanup.
	ExpiredProposals(context.Context) ([]model.KeywordProposal, error)
	// Decide applies a decision to a PENDING proposal at the expected revision.
	Decide(context.Context, string, int64, model.Decision) (model.KeywordProposal, error)
	// Delete removes one expired proposal past its archive retention window.
	Delete(context.Context, string) error
}

// LifecycleKeywords reads and updates scraper keywords for the sweep.
type LifecycleKeywords interface {
	// FindAll returns every keyword.
	FindAll(context.Context) ([]scrapermodel.ScraperKeyword, error)
	// SaveLifecycle writes the activation and lifecycle fields of one keyword.
	SaveLifecycle(context.Context, scrapermodel.ScraperKeyword) error
	// Delete removes one keyword.
	Delete(context.Context, string) error
}

// ActivityReader reads topic, crawl and processing state.
type ActivityReader interface {
	// TopicsLastSeen returns `last_seen_at` of live topics.
	TopicsLastSeen(context.Context, []string) (map[string]time.Time, error)
	// ProcessedUntil returns the start of the newest completed live processing run, or nil.
	ProcessedUntil(context.Context) (*time.Time, error)
	// FinishedCrawls returns completed crawls of a source finished in (after, until].
	FinishedCrawls(context.Context, scrapermodel.Source, time.Time, time.Time) ([]model.Crawl, error)
	// TopicHits counts items one keyword's crawl pulled into the topic.
	TopicHits(context.Context, scrapermodel.Source, string, model.Crawl, string) (int64, error)
}

// SweepResult counts what one sweep changed.
type SweepResult struct {
	ProposalsExpired int
	ProposalsDeleted int
	KeywordsFlagged  int
	KeywordsDisabled int
	KeywordsDeleted  int
	CrawlsEvaluated  int
}

// Sweeper applies the keyword policy: it expires pending proposals and flags, disables or deletes keywords (ADR-0033).
type Sweeper struct {
	policies  PolicyStore
	proposals PendingSource
	keywords  LifecycleKeywords
	activity  ActivityReader
	logger    *slog.Logger
	now       func() time.Time
}

// NewSweeper constructs a sweeper; nil dependencies return an error.
func NewSweeper(policies PolicyStore, proposals PendingSource, keywords LifecycleKeywords, activity ActivityReader, logger *slog.Logger) (*Sweeper, error) {
	if policies == nil || proposals == nil || keywords == nil || activity == nil || logger == nil {
		return nil, errors.New("policy store, proposals, keywords, activity reader and logger are required")
	}
	return &Sweeper{policies: policies, proposals: proposals, keywords: keywords, activity: activity, logger: logger, now: time.Now}, nil
}

// Policy returns the current policy.
func (s *Sweeper) Policy(ctx context.Context) (model.Policy, error) {
	policy, err := s.policies.Current(ctx, s.now())
	if err != nil {
		return model.Policy{}, fmt.Errorf("read keyword policy: %w", err)
	}
	return policy, nil
}

// ActiveTopicKeywords returns how many topic keywords count toward the policy's `max_topic_keywords`, by the same
// rule approvals use.
func (s *Sweeper) ActiveTopicKeywords(ctx context.Context) (int, error) {
	keywords, err := s.keywords.FindAll(ctx)
	if err != nil {
		return 0, fmt.Errorf("list keywords: %w", err)
	}
	return len(activeTopicQueries(keywords)), nil
}

// UpdatePolicy validates and stores a policy at the expected revision.
func (s *Sweeper) UpdatePolicy(ctx context.Context, expected int64, policy model.Policy) (model.Policy, error) {
	if err := policy.Validate(); err != nil {
		return model.Policy{}, err
	}
	if _, err := s.policies.Current(ctx, s.now()); err != nil {
		return model.Policy{}, fmt.Errorf("read keyword policy: %w", err)
	}
	stored, err := s.policies.Replace(ctx, expected, policy, s.now())
	if err != nil {
		return model.Policy{}, fmt.Errorf("replace keyword policy: %w", err)
	}
	s.logger.InfoContext(ctx, "keyword policy updated", "revision", stored.Revision, "action", stored.Action)
	return stored, nil
}

// Run sweeps once immediately and then every interval until ctx is cancelled.
func (s *Sweeper) Run(ctx context.Context, interval time.Duration) {
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		if result, err := s.Sweep(ctx); err != nil {
			s.logger.WarnContext(ctx, "keyword expiry sweep failed", "error", err)
		} else if result != (SweepResult{}) {
			s.logger.InfoContext(ctx, "keyword expiry sweep", "proposals_expired", result.ProposalsExpired,
				"proposals_deleted", result.ProposalsDeleted, "keywords_flagged", result.KeywordsFlagged,
				"keywords_disabled", result.KeywordsDisabled, "keywords_deleted", result.KeywordsDeleted,
				"crawls_evaluated", result.CrawlsEvaluated)
		}
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

// Sweep applies the policy once; it does nothing while the policy's sweep is disabled.
func (s *Sweeper) Sweep(ctx context.Context) (SweepResult, error) {
	var result SweepResult
	now := s.now().UTC().Truncate(time.Millisecond)
	policy, err := s.policies.Current(ctx, now)
	if err != nil {
		return result, fmt.Errorf("read keyword policy: %w", err)
	}
	if !policy.SweepEnabled {
		return result, nil
	}
	if err := s.sweepProposals(ctx, policy, now, &result); err != nil {
		return result, err
	}
	if err := s.sweepKeywords(ctx, policy, now, &result); err != nil {
		return result, err
	}
	return result, nil
}

// sweepProposals expires live PENDING proposals by TTL, inactive topic, or a newer analysis of the same topic.
//
// Backtest proposals are skipped: their topics live in a series namespace and they are never decided (ADR-0038).
func (s *Sweeper) sweepProposals(ctx context.Context, policy model.Policy, now time.Time, result *SweepResult) error {
	listed, err := s.proposals.PendingProposals(ctx)
	if err != nil {
		return fmt.Errorf("list pending proposals: %w", err)
	}
	pending := make([]model.KeywordProposal, 0, len(listed))
	for _, proposal := range listed {
		if proposal.IsLive() {
			pending = append(pending, proposal)
		}
	}
	if len(pending) > 0 {
		lastSeen, err := s.activity.TopicsLastSeen(ctx, topicIDsOf(pending))
		if err != nil {
			return fmt.Errorf("read proposal topics: %w", err)
		}
		newest := newestRunByTopic(pending)
		for _, proposal := range pending {
			reason := proposalExpiry(proposal, policy, now, lastSeen, newest)
			if reason == "" {
				continue
			}
			_, err := s.proposals.Decide(ctx, proposal.ID, proposal.Revision,
				model.Decision{Status: model.StatusExpired, DecidedAt: now, ExpiredReason: reason})
			if errors.Is(err, model.ErrDecisionConflict) {
				continue
			}
			if err != nil {
				return fmt.Errorf("expire keyword proposal %q: %w", proposal.ID, err)
			}
			result.ProposalsExpired++
			s.logger.InfoContext(ctx, "keyword proposal expired", "proposal_id", proposal.ID, "topic_id", proposal.TopicID,
				"query", proposal.Query, "reason", reason)
		}
	}
	if policy.ProposalArchiveRetentionDays > 0 {
		expired, err := s.proposals.ExpiredProposals(ctx)
		if err != nil {
			return fmt.Errorf("list expired proposals: %w", err)
		}
		retention := time.Duration(policy.ProposalArchiveRetentionDays) * 24 * time.Hour
		for _, proposal := range expired {
			if !proposal.IsLive() || proposal.DecidedAt == nil || now.Before(proposal.DecidedAt.Add(retention)) {
				continue
			}
			if err := s.proposals.Delete(ctx, proposal.ID); err != nil && !errors.Is(err, model.ErrProposalNotFound) {
				return fmt.Errorf("delete expired keyword proposal %q: %w", proposal.ID, err)
			}
			result.ProposalsDeleted++
			s.logger.InfoContext(ctx, "archived keyword proposal deleted", "proposal_id", proposal.ID, "query", proposal.Query)
		}
	}
	return nil
}

// proposalExpiry returns why a pending proposal expires now, or "" when it stays pending.
func proposalExpiry(proposal model.KeywordProposal, policy model.Policy, now time.Time, lastSeen map[string]time.Time,
	newest map[string]model.KeywordProposal) model.ExpiredReason {
	if !now.Before(proposal.PendingSince().Add(time.Duration(policy.ProposalTTLHours) * time.Hour)) {
		return model.ExpiredTTL
	}
	if seen, ok := lastSeen[proposal.TopicID]; ok && policy.ExpireProposalsWhenTopicInactive && !now.Before(seen.Add(topicDormantAfter)) {
		return model.ExpiredTopicInactive
	}
	if latest, ok := newest[proposal.TopicID]; ok && latest.CreatedByRunID != proposal.CreatedByRunID && latest.CreatedAt.After(proposal.CreatedAt) {
		return model.ExpiredSuperseded
	}
	return ""
}

// newestRunByTopic returns the newest pending proposal of each topic.
func newestRunByTopic(pending []model.KeywordProposal) map[string]model.KeywordProposal {
	newest := map[string]model.KeywordProposal{}
	for _, proposal := range pending {
		if current, ok := newest[proposal.TopicID]; !ok || proposal.CreatedAt.After(current.CreatedAt) {
			newest[proposal.TopicID] = proposal
		}
	}
	return newest
}

// topicIDsOf returns the distinct topic IDs of proposals.
func topicIDsOf(proposals []model.KeywordProposal) []string {
	seen := map[string]bool{}
	ids := []string{}
	for _, proposal := range proposals {
		if !seen[proposal.TopicID] {
			seen[proposal.TopicID] = true
			ids = append(ids, proposal.TopicID)
		}
	}
	return ids
}

// sweepKeywords updates crawl statistics of TOPIC keywords, applies the expiry action, and deletes keywords past their wait.
func (s *Sweeper) sweepKeywords(ctx context.Context, policy model.Policy, now time.Time, result *SweepResult) error {
	keywords, err := s.keywords.FindAll(ctx)
	if err != nil {
		return fmt.Errorf("list keywords: %w", err)
	}
	topicIDs := []string{}
	for _, keyword := range keywords {
		if topicID := topicOf(keyword); topicID != "" {
			topicIDs = append(topicIDs, topicID)
		}
	}
	lastSeen, err := s.activity.TopicsLastSeen(ctx, topicIDs)
	if err != nil {
		return fmt.Errorf("read keyword topics: %w", err)
	}
	processedUntil, err := s.activity.ProcessedUntil(ctx)
	if err != nil {
		return fmt.Errorf("read latest processing run: %w", err)
	}
	crawls := map[scrapermodel.Source][]model.Crawl{}
	for _, keyword := range keywords {
		if deletable(keyword, policy, now) {
			if err := s.keywords.Delete(ctx, keyword.ID); err != nil && !errors.Is(err, scrapermodel.ErrKeywordNotFound) {
				return fmt.Errorf("delete keyword %q: %w", keyword.ID, err)
			}
			result.KeywordsDeleted++
			s.logger.InfoContext(ctx, "keyword deleted", "keyword_id", keyword.ID, "source", keyword.Source, "query", keyword.Query)
			continue
		}
		if !keyword.IsActive {
			continue
		}
		updated := keyword
		if topicID := topicOf(keyword); topicID != "" && processedUntil != nil {
			evaluated, err := s.evaluateCrawls(ctx, &updated, topicID, *processedUntil, crawls)
			if err != nil {
				return err
			}
			result.CrawlsEvaluated += evaluated
		}
		if reason := keywordExpiry(updated, policy, now, lastSeen); reason != "" {
			applyAction(&updated, policy.Action, reason, now)
		}
		if lifecycleChanged(keyword, updated) {
			updated.UpdatedAt = now
			if err := s.keywords.SaveLifecycle(ctx, updated); err != nil {
				return fmt.Errorf("save keyword %q lifecycle: %w", keyword.ID, err)
			}
			switch {
			case keyword.IsActive && !updated.IsActive:
				result.KeywordsDisabled++
				s.logger.InfoContext(ctx, "keyword disabled", "keyword_id", keyword.ID, "source", keyword.Source, "query", keyword.Query, "reason", updated.DisabledReason)
			case keyword.FlaggedReason == "" && updated.FlaggedReason != "":
				result.KeywordsFlagged++
				s.logger.InfoContext(ctx, "keyword flagged", "keyword_id", keyword.ID, "source", keyword.Source, "query", keyword.Query, "reason", updated.FlaggedReason)
			}
		}
	}
	return nil
}

// evaluateCrawls judges the completed crawls of a TOPIC keyword that finished before the newest processing run started.
//
// Each crawl that searched the query either resets the empty streak (items now in the topic) or extends it.
// Crawls of a source are loaded once per sweep into cache.
func (s *Sweeper) evaluateCrawls(ctx context.Context, keyword *scrapermodel.ScraperKeyword, topicID string, until time.Time,
	cache map[scrapermodel.Source][]model.Crawl) (int, error) {
	since := keyword.LiveSince()
	if keyword.EvaluatedUntil != nil && keyword.EvaluatedUntil.After(since) {
		since = *keyword.EvaluatedUntil
	}
	if !until.After(since) {
		return 0, nil
	}
	crawls, ok := cache[keyword.Source]
	if !ok {
		loaded, err := s.activity.FinishedCrawls(ctx, keyword.Source, time.Time{}, until)
		if err != nil {
			return 0, fmt.Errorf("read %s crawls: %w", keyword.Source, err)
		}
		cache[keyword.Source], crawls = loaded, loaded
	}
	evaluated := 0
	for _, crawl := range crawls {
		if !crawl.FinishedAt.After(since) || !crawl.Queries[keyword.Query] {
			continue
		}
		hits, err := s.activity.TopicHits(ctx, keyword.Source, keyword.Query, crawl, topicID)
		if err != nil {
			return evaluated, fmt.Errorf("count hits of keyword %q: %w", keyword.ID, err)
		}
		finished := crawl.FinishedAt
		if hits > 0 {
			keyword.EmptyCrawls = 0
			keyword.LastHitAt = &finished
			keyword.ItemsIntoTopic += hits
		} else {
			keyword.EmptyCrawls++
		}
		keyword.EvaluatedUntil = &finished
		evaluated++
	}
	return evaluated, nil
}

// keywordExpiry returns why an active keyword stops now, or "" when it keeps running.
//
// An explicit ExpiresAt applies to every keyword; the TTL, inactive-topic and empty-crawl rules apply to TOPIC keywords.
func keywordExpiry(keyword scrapermodel.ScraperKeyword, policy model.Policy, now time.Time, lastSeen map[string]time.Time) scrapermodel.KeywordStopReason {
	if keyword.ExpiresAt != nil && !now.Before(*keyword.ExpiresAt) {
		return scrapermodel.KeywordStopTTL
	}
	topicID := topicOf(keyword)
	if topicID == "" {
		return ""
	}
	if !now.Before(keyword.LiveSince().Add(time.Duration(policy.KeywordTTLHours) * time.Hour)) {
		return scrapermodel.KeywordStopTTL
	}
	if seen, ok := lastSeen[topicID]; ok {
		inactiveFor := now.Sub(seen.Add(topicDormantAfter))
		if inactiveFor >= time.Duration(policy.KeywordAfterTopicInactiveHours)*time.Hour {
			return scrapermodel.KeywordStopTopicInactive
		}
	}
	if keyword.EmptyCrawls >= policy.KeywordMaxEmptyCrawls {
		return scrapermodel.KeywordStopEmptyCrawls
	}
	return ""
}

// applyAction flags (NOTIFY) or archives (ARCHIVE) a keyword that met an expiry rule.
func applyAction(keyword *scrapermodel.ScraperKeyword, action model.ExpiryAction, reason scrapermodel.KeywordStopReason, now time.Time) {
	if action == model.ActionNotify {
		if keyword.FlaggedReason == "" {
			keyword.FlaggedReason = reason
		}
		return
	}
	stopped := now
	keyword.IsActive = false
	keyword.ArchivedAt = &stopped
	keyword.DisabledAt = &stopped
	keyword.DisabledReason = reason
	keyword.FlaggedReason = ""
}

// deletable reports whether an archived keyword has waited past KeywordArchiveRetentionDays.
//
// Keywords an admin disabled manually (MANUAL) are never deleted automatically; retention 0 keeps archives indefinitely.
func deletable(keyword scrapermodel.ScraperKeyword, policy model.Policy, now time.Time) bool {
	if policy.KeywordArchiveRetentionDays <= 0 || keyword.IsActive || keyword.ArchivedAt == nil || keyword.DisabledReason == scrapermodel.KeywordStopManual {
		return false
	}
	return !now.Before(keyword.ArchivedAt.Add(time.Duration(policy.KeywordArchiveRetentionDays) * 24 * time.Hour))
}

// topicOf returns the topic of a TOPIC keyword, or "" for user keywords.
func topicOf(keyword scrapermodel.ScraperKeyword) string {
	if keyword.Origin.Type != scrapermodel.KeywordOriginTopic || keyword.Origin.TopicID == nil {
		return ""
	}
	return *keyword.Origin.TopicID
}

// lifecycleChanged reports whether the sweep changed any field it owns.
func lifecycleChanged(before, after scrapermodel.ScraperKeyword) bool {
	return before.IsActive != after.IsActive || before.DisabledReason != after.DisabledReason || before.FlaggedReason != after.FlaggedReason ||
		before.EmptyCrawls != after.EmptyCrawls || before.ItemsIntoTopic != after.ItemsIntoTopic ||
		!sameTime(before.EvaluatedUntil, after.EvaluatedUntil) || !sameTime(before.LastHitAt, after.LastHitAt) ||
		!sameTime(before.DisabledAt, after.DisabledAt) || !sameTime(before.ArchivedAt, after.ArchivedAt)
}

// sameTime compares two optional times.
func sameTime(a, b *time.Time) bool {
	if a == nil || b == nil {
		return a == b
	}
	return a.Equal(*b)
}
