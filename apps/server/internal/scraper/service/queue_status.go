package service

import (
	"context"
	"fmt"
	"maps"
	"slices"
	"sort"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// Status describes what the queue is doing with a source, without changing anything.
//
// Parameters:
//   - cfg: current configuration of the source.
//
// Returns nil for a source the queue does not crawl, or an error when its state cannot be read.
func (s *QueueService) Status(ctx context.Context, cfg model.ScraperConfig) (*model.QueueStatus, error) {
	if !s.Queued(cfg) {
		return nil, nil
	}
	active, err := s.deps.Runs.ListActive(ctx)
	if err != nil {
		return nil, fmt.Errorf("list active scraper runs: %w", err)
	}
	return s.StatusWithActive(ctx, cfg, active)
}

// ActiveRuns lists active scraper runs once so callers checking several sources avoid repeated queries.
func (s *QueueService) ActiveRuns(ctx context.Context) ([]model.ScraperRun, error) {
	active, err := s.deps.Runs.ListActive(ctx)
	if err != nil {
		return nil, fmt.Errorf("list active scraper runs: %w", err)
	}
	return active, nil
}

// StatusWithActive describes what the queue is doing with a source using a pre-fetched active run list.
func (s *QueueService) StatusWithActive(ctx context.Context, cfg model.ScraperConfig, active []model.ScraperRun) (*model.QueueStatus, error) {
	source := cfg.Source
	if !s.Queued(cfg) {
		return nil, nil
	}
	settings, _, err := s.settings(ctx, source)
	if err != nil {
		return nil, err
	}
	targets, hot, err := s.activeTargets(ctx, settings, source)
	if err != nil {
		return nil, fmt.Errorf("read crawl queue targets: %w", err)
	}
	stored, err := s.deps.States.States(ctx, source)
	if err != nil {
		return nil, fmt.Errorf("read crawl states: %w", err)
	}
	queue, err := s.deps.States.Source(ctx, source)
	if err != nil {
		return nil, fmt.Errorf("read queue source state: %w", err)
	}
	limits, err := s.searchLimits(ctx, settings, queue)
	if err != nil {
		return nil, fmt.Errorf("count keyword searches: %w", err)
	}
	now := s.now().UTC()
	states := maps.Clone(stored)
	pullHotKeywords(settings, states, hot)
	status := &model.QueueStatus{SearchesUsed: limits.used, SearchBudget: limits.budget}
	if !limits.resetAt.IsZero() {
		status.SearchResetAt = &limits.resetAt
	}
	if limits.pausedUntil != nil && limits.pausedUntil.After(now) {
		status.KeywordsPausedUntil = limits.pausedUntil
	}
	for id, target := range targets {
		state, known := states[id]
		if !known {
			state = newCrawlState(settings, source, target.Kind, target.Key(), now)
			states[id] = state
		}
		counts := &status.Seeds
		if target.Kind == model.TargetKindKeyword {
			counts = &status.Keywords
		}
		countTarget(counts, state, now)
	}
	if source == model.SourceTikTok {
		status.TargetDelaySeconds = tiktokDelay(settings, queue)
	}
	next := nextBatchAt(settings, targets, states, hot, limits, now)
	if next != nil && isAfter(queue.NextBatchAt, *next) {
		next = queue.NextBatchAt
	}
	switch {
	case !cfg.IsEnabled || !cfg.Schedule.IsEnabled:
		status.State = model.QueueOff
	case queue.StoppedAt != nil && !cfg.UpdatedAt.After(*queue.StoppedAt):
		status.State, status.StoppedAt, status.StopReason = model.QueueStopped, queue.StoppedAt, queue.StopReason
	case slices.ContainsFunc(active, func(run model.ScraperRun) bool { return run.Source == source }):
		status.State = model.QueueRunning
	case queue.StoppedAt == nil && queue.PausedUntil != nil && queue.PausedUntil.After(now):
		status.State, status.PausedUntil = model.QueuePaused, queue.PausedUntil
		if next != nil && next.Before(*queue.PausedUntil) {
			next = queue.PausedUntil
		}
		status.NextBatchAt = next
	case next != nil && !next.After(now):
		status.State, status.NextBatchAt = model.QueueWaiting, next
		status.WaitingFor = laneOccupant(source, active)
	default:
		status.State, status.NextBatchAt = model.QueueIdle, next
	}
	return status, nil
}

// Resume clears the stop and pause of a source so the next check may start a batch.
//
// Returns a validation error for News, which the queue never crawls, or the store's error.
func (s *QueueService) Resume(ctx context.Context, source model.Source) error {
	if err := checkQueueSource(source); err != nil {
		return err
	}
	if err := s.deps.States.ResumeSource(ctx, source); err != nil {
		return fmt.Errorf("resume crawl queue source %q: %w", source, err)
	}
	s.deps.Logger.InfoContext(ctx, "crawl queue source resumed by an admin", "source", source)
	return nil
}

// countTarget adds one active target to the counts of its kind.
func countTarget(counts *model.QueueTargetCounts, state model.CrawlState, now time.Time) {
	counts.Active++
	if !state.NextDueAt.After(now) {
		counts.Due++
	}
	if state.LastAttemptAt != nil && now.Sub(*state.LastAttemptAt) < 24*time.Hour {
		counts.CrawledLastDay++
	}
	if state.ConsecutiveFailures > 0 {
		counts.Failing++
	}
}

// laneOccupant returns another source whose active run blocks the lane of source, or an empty source.
func laneOccupant(source model.Source, active []model.ScraperRun) model.Source {
	for _, lane := range queueLanes {
		if !slices.Contains(lane, source) {
			continue
		}
		for _, run := range active {
			if run.Source != source && slices.Contains(lane, run.Source) {
				return run.Source
			}
		}
	}
	return ""
}

// nextBatchAt returns the earliest time selectBatch would pick a batch, now when one is ready, or nil
// without targets. A batch only becomes possible when a target falls due, has waited long enough, or
// keyword searches are allowed again; once possible it stays so, which allows a binary search over those times.
func nextBatchAt(cfg model.QueueSettings, targets map[string]model.PollTarget, states map[string]model.CrawlState, hot map[string]bool, limits searchLimits, now time.Time) *time.Time {
	times := []time.Time{now}
	add := func(at time.Time) {
		if at.After(now) {
			times = append(times, at)
		}
	}
	for id := range targets {
		add(states[id].NextDueAt)
		add(states[id].NextDueAt.Add(cfg.BatchWait))
	}
	if limits.pausedUntil != nil {
		add(*limits.pausedUntil)
	}
	add(limits.resetAt)
	slices.SortFunc(times, time.Time.Compare)
	index := sort.Search(len(times), func(i int) bool { return selectBatch(cfg, targets, states, hot, limits, times[i]) != nil })
	if index == len(times) {
		return nil
	}
	return &times[index]
}
