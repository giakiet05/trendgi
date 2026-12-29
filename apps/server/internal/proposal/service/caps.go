package service

import (
	"context"
	"fmt"
	"sort"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// WithCaps enforces the keyword policy's caps on approval (ADR-0034): a topic keeps at most
// `max_keywords_per_topic` active queries (approving one more replaces the oldest), and the system keeps at most
// `max_topic_keywords` active topic queries.
func (s *Service) WithCaps(policies PolicyStore, keywords LifecycleKeywords) *Service {
	s.policies, s.lifecycle = policies, keywords
	return s
}

// activeTopicQueries returns the distinct queries that count toward the system-wide topic keyword cap: a query
// crawled on several sources counts once, and keywords added by users do not count.
func activeTopicQueries(keywords []scrapermodel.ScraperKeyword) map[string]bool {
	queries := map[string]bool{}
	for _, keyword := range keywords {
		if keyword.IsActive && topicOf(keyword) != "" {
			queries[keyword.Query] = true
		}
	}
	return queries
}

// enforceCaps checks the caps for approving a proposal and turns off the topic queries it replaces.
//
// chosen lists active queries of the proposal's topic the admin picked to replace; they are replaced even when
// the topic is below its cap. When the topic is still at its cap after them, the oldest remaining queries are
// replaced too, which is the whole rule for LLM auto-approve (chosen is nil).
//
// Nothing changes when the query already runs (the approval only links it), when the system-wide cap refuses
// the approval, or when chosen names a query that is not an active query of the topic. Returns
// ErrKeywordCapReached or a `replace_queries` validation error in those cases.
func (s *Service) enforceCaps(ctx context.Context, proposal model.KeywordProposal, now time.Time, chosen []string) error {
	if s.policies == nil || s.lifecycle == nil {
		return nil
	}
	policy, err := s.policies.Current(ctx, now)
	if err != nil {
		return fmt.Errorf("read keyword policy: %w", err)
	}
	keywords, err := s.lifecycle.FindAll(ctx)
	if err != nil {
		return fmt.Errorf("list keywords: %w", err)
	}
	global := activeTopicQueries(keywords)
	ownSince := map[string]time.Time{}
	own := map[string][]scrapermodel.ScraperKeyword{}
	for _, keyword := range keywords {
		topicID := topicOf(keyword)
		if !keyword.IsActive || topicID == "" {
			continue
		}
		if topicID != proposal.TopicID {
			continue
		}
		own[keyword.Query] = append(own[keyword.Query], keyword)
		if since, ok := ownSince[keyword.Query]; !ok || keyword.LiveSince().Before(since) {
			ownSince[keyword.Query] = keyword.LiveSince()
		}
	}
	if global[proposal.Query] {
		return nil
	}
	queries := make([]string, 0, len(own))
	for query := range own {
		queries = append(queries, query)
	}
	sort.Slice(queries, func(i, j int) bool {
		if !ownSince[queries[i]].Equal(ownSince[queries[j]]) {
			return ownSince[queries[i]].Before(ownSince[queries[j]])
		}
		return queries[i] < queries[j]
	})
	picked := map[string]bool{}
	for _, query := range chosen {
		if _, ok := own[query]; !ok {
			return model.NewValidationError("replace_queries", fmt.Sprintf("%q is not an active keyword of this topic", query))
		}
		picked[query] = true
	}
	replaced := []string{}
	for _, query := range queries {
		if picked[query] {
			replaced = append(replaced, query)
		}
	}
	for _, query := range queries {
		if len(queries)-len(replaced) < policy.MaxKeywordsPerTopic {
			break
		}
		if !picked[query] {
			replaced = append(replaced, query)
		}
	}
	if len(global)-len(replaced)+1 > policy.MaxTopicKeywords {
		return model.ErrKeywordCapReached
	}
	for _, query := range replaced {
		for _, keyword := range own[query] {
			stopped := now
			keyword.IsActive, keyword.ArchivedAt, keyword.DisabledAt, keyword.DisabledReason, keyword.FlaggedReason, keyword.UpdatedAt =
				false, &stopped, &stopped, scrapermodel.KeywordStopReplaced, "", now
			if err := s.lifecycle.SaveLifecycle(ctx, keyword); err != nil {
				return fmt.Errorf("replace keyword %q: %w", keyword.ID, err)
			}
		}
		s.logger.InfoContext(ctx, "topic keyword replaced", "topic_id", proposal.TopicID, "replaced_query", query, "new_query", proposal.Query, "chosen", picked[query])
	}
	return nil
}
