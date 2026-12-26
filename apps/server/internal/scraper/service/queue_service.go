package service

import (
	"cmp"
	"context"
	"errors"
	"fmt"
	"log/slog"
	"slices"
	"strings"
	"sync"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// queueLanes groups sources that must not run together. Each lane holds at most one browser: TikTok has
// its own because it is the slowest, Facebook and Threads take turns, and YouTube needs no browser.
var queueLanes = [][]model.Source{
	{model.SourceTikTok},
	{model.SourceFacebook, model.SourceThreads},
	{model.SourceYouTube},
}

// queueSettleWindow bounds how far back finished runs are looked up.
const queueSettleWindow = 48 * time.Hour

// QueueRunStore reads active and finished runs for the crawl queue.
type QueueRunStore interface {
	ListActive(context.Context) ([]model.ScraperRun, error)
	Unsettled(context.Context, model.Source, time.Time) ([]model.ScraperRun, error)
	FinishedSince(context.Context, model.Source, time.Time) ([]model.ScraperRun, error)
	MarkSettled(context.Context, string, time.Time) error
}

// QueueStateStore persists crawl states and per-source queue state.
type QueueStateStore interface {
	States(context.Context, model.Source) (map[string]model.CrawlState, error)
	SaveStates(context.Context, []model.CrawlState) error
	Source(context.Context, model.Source) (model.SourceQueueState, error)
	SaveSource(context.Context, model.SourceQueueState) error
	ResumeSource(context.Context, model.Source) error
}

// QueuedRunCreator starts one batch (RunService).
type QueuedRunCreator interface {
	CreateQueued(context.Context, model.Source, []model.PollTarget, func(*model.RuntimeOverrides)) (model.ScraperRun, error)
}

// QueueDependencies supplies the crawl queue's readers, stores and run creator.
type QueueDependencies struct {
	Configs  ScheduleConfigLister
	Seeds    RunSeedRepository
	Keywords RunKeywordRepository
	Runs     QueueRunStore
	States   QueueStateStore
	Creator  QueuedRunCreator
	Logger   *slog.Logger
}

// QueueService crawls every target on its own schedule in small batches, all day long.
//
// A source runs only while its configuration and its schedule are enabled; the schedule's anchor and
// interval are ignored. All state is stored, so a restarted server continues where it stopped.
type QueueService struct {
	deps QueueDependencies
	// sources use the queue unless their schedule names a mode.
	sources []model.Source
	// starting serializes the queue and the slot scheduler, so both never open a browser in one lane.
	starting sync.Mutex
	// waitingSlots holds sources whose schedule slot waits for its lane; the queue lets them go first.
	waitingSlots map[model.Source]bool
	// searchZone is the timezone whose midnight resets the YouTube search quota.
	searchZone *time.Location
	// tiktok overrides the pace of TikTok batches; zero fields keep the defaults.
	tiktok   TikTokPace
	interval time.Duration
	now      func() time.Time
}

// ParseQueueSources reads a comma-separated source list.
//
// Returns an error for unknown or repeated sources, and for News, which reads feeds on its schedule.
func ParseQueueSources(raw string) ([]model.Source, error) {
	var sources []model.Source
	for part := range strings.SplitSeq(raw, ",") {
		source := model.Source(strings.TrimSpace(part))
		if source == "" {
			continue
		}
		if !source.IsValid() || source == model.SourceNews || slices.Contains(sources, source) {
			return nil, fmt.Errorf("unsupported or repeated queue source %q", source)
		}
		sources = append(sources, source)
	}
	return sources, nil
}

// NewQueueService validates dependencies; it starts no goroutines.
//
// Parameters:
//   - deps: readers, stores, run creator and logger.
//   - sources: sources crawled by the queue while their schedule names no mode.
//   - interval: how often finished runs are settled and new batches are started.
func NewQueueService(deps QueueDependencies, sources []model.Source, interval time.Duration) (*QueueService, error) {
	if deps.Configs == nil || deps.Seeds == nil || deps.Keywords == nil || deps.Runs == nil || deps.States == nil || deps.Creator == nil || deps.Logger == nil {
		return nil, errors.New("crawl queue dependencies are required")
	}
	if interval <= 0 {
		return nil, errors.New("crawl queue interval must be positive")
	}
	zone, err := time.LoadLocation(youtubeSearchZone)
	if err != nil {
		return nil, fmt.Errorf("load YouTube quota timezone: %w", err)
	}
	return &QueueService{deps: deps, sources: sources, waitingSlots: map[model.Source]bool{}, searchZone: zone, interval: interval, now: time.Now}, nil
}

// TikTokPace tunes TikTok batches so that settings can be compared live
// (experiments/tiktok-fewer-challenges). Zero fields keep the default behaviour.
type TikTokPace struct {
	// BatchSize is the largest batch.
	BatchSize int
	// BatchWait is how long a due target waits for the batch to fill up.
	BatchWait time.Duration
	// TargetDelay pins the average pause between targets. The adaptive pause is then still tracked, but not used.
	TargetDelay time.Duration
}

// WithTikTokPace sets the pace of TikTok batches; call it before Run.
func (s *QueueService) WithTikTokPace(pace TikTokPace) { s.tiktok = pace }

// batchRule returns the batch size and gathering time of a source.
func (s *QueueService) batchRule(source model.Source) batchRule {
	rule := defaultBatchRule
	if source == model.SourceTikTok {
		rule.size = cmp.Or(s.tiktok.BatchSize, rule.size)
		rule.wait = cmp.Or(s.tiktok.BatchWait, rule.wait)
	}
	return rule
}

// tiktokTargetDelay returns the average pause of the next TikTok batch in seconds: pinned, or adaptive.
func (s *QueueService) tiktokTargetDelay(state model.SourceQueueState) float64 {
	return cmp.Or(s.tiktok.TargetDelay.Seconds(), tiktokDelay(state))
}

// Queued reports whether the queue, and not the schedule's slots, crawls the configured source.
func (s *QueueService) Queued(cfg model.ScraperConfig) bool {
	return cfg.Source != model.SourceNews && cfg.Schedule.UsesQueue(slices.Contains(s.sources, cfg.Source))
}

// Run ticks immediately and then every interval until ctx is cancelled.
func (s *QueueService) Run(ctx context.Context) {
	s.deps.Logger.InfoContext(ctx, "crawl queue started", "default_sources", s.sources)
	ticker := time.NewTicker(s.interval)
	defer ticker.Stop()
	for {
		if err := s.Tick(ctx); err != nil && ctx.Err() == nil {
			s.deps.Logger.ErrorContext(ctx, "crawl queue tick failed", "error", err)
		}
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

// Tick settles finished runs and starts at most one batch in every idle lane.
//
// Sources in slot mode are settled too, so an admin sees every target's last crawl and switching the mode
// back continues with current due times; only queued sources start batches.
//
// Returns an error when configurations or active runs cannot be read; failures of one source are logged
// and do not stop the others.
func (s *QueueService) Tick(ctx context.Context) error {
	s.starting.Lock()
	defer s.starting.Unlock()
	configs, err := s.deps.Configs.FindAll(ctx)
	if err != nil {
		return fmt.Errorf("list scraper configurations: %w", err)
	}
	enabled, savedAt := map[model.Source]bool{}, map[model.Source]time.Time{}
	for _, cfg := range configs {
		enabled[cfg.Source] = cfg.IsEnabled && cfg.Schedule.IsEnabled && s.Queued(cfg)
		savedAt[cfg.Source] = cfg.UpdatedAt
	}
	// Active runs are read before settling: a run that ends in between still counts as active, so its
	// targets are never picked again before their outcomes are applied.
	active, err := s.deps.Runs.ListActive(ctx)
	if err != nil {
		return fmt.Errorf("list active scraper runs: %w", err)
	}
	for _, lane := range queueLanes {
		var ready []sourceQueue
		for _, source := range lane {
			if _, configured := savedAt[source]; !configured {
				continue
			}
			queue, err := s.load(ctx, source)
			if err != nil {
				s.deps.Logger.ErrorContext(ctx, "crawl queue source failed", "source", source, "error", err)
				continue
			}
			if queue.state.StoppedAt != nil {
				if !savedAt[source].After(*queue.state.StoppedAt) {
					continue
				}
				// An admin saved the source after it stopped: start over with a clean record.
				queue.state.StoppedAt, queue.state.StopReason, queue.state.PausedUntil = nil, "", nil
				queue.state.FailedRuns, queue.state.BlockedRuns = 0, 0
				queue.state.KeywordsPausedUntil, queue.state.BlockedSearchRuns = nil, 0
				queue.limits.pausedUntil = nil
				if err := s.deps.States.SaveSource(ctx, queue.state); err != nil {
					s.deps.Logger.ErrorContext(ctx, "resume crawl queue source failed", "source", source, "error", err)
					continue
				}
				s.deps.Logger.InfoContext(ctx, "crawl queue source resumed", "source", source)
			}
			if enabled[source] && !isAfter(queue.state.PausedUntil, s.now()) && !isAfter(queue.state.NextBatchAt, s.now()) {
				ready = append(ready, queue)
			}
		}
		if slices.ContainsFunc(active, func(run model.ScraperRun) bool { return slices.Contains(lane, run.Source) }) ||
			slices.ContainsFunc(lane, func(source model.Source) bool { return s.waitingSlots[source] }) {
			continue
		}
		// The source that ran least recently goes first, so sources sharing a lane take turns.
		slices.SortStableFunc(ready, func(a, b sourceQueue) int { return lastRun(a.state).Compare(lastRun(b.state)) })
		for _, queue := range ready {
			if s.startBatch(ctx, queue) {
				break
			}
		}
	}
	return nil
}

// sourceQueue is one source's targets and states as loaded for a tick.
type sourceQueue struct {
	state   model.SourceQueueState
	targets map[string]model.PollTarget
	states  map[string]model.CrawlState
	hot     map[string]bool
	limits  searchLimits
}

// isAfter reports whether an optional time lies in the future of now.
func isAfter(at *time.Time, now time.Time) bool { return at != nil && at.After(now) }

// lastRun returns when a source last started a batch, or the zero time.
func lastRun(state model.SourceQueueState) time.Time {
	if state.LastRunAt == nil {
		return time.Time{}
	}
	return *state.LastRunAt
}

// activeTargets returns a source's active seeds and keywords by crawl state ID, and which keywords are hot.
func (s *QueueService) activeTargets(ctx context.Context, source model.Source) (map[string]model.PollTarget, map[string]bool, error) {
	seeds, err := s.deps.Seeds.FindActive(ctx, source)
	if err != nil {
		return nil, nil, err
	}
	keywords, err := s.deps.Keywords.FindActive(ctx, source)
	if err != nil {
		return nil, nil, err
	}
	targets := make(map[string]model.PollTarget, len(seeds)+len(keywords))
	hot := map[string]bool{}
	for _, seed := range seeds {
		targets[model.CrawlStateID(source, model.TargetKindSeed, seed.TargetKey)] = model.PollTarget{Kind: model.TargetKindSeed, TargetKey: seed.TargetKey, DisplayName: seed.DisplayName, ChannelConfig: seed.ChannelConfig}
	}
	for _, keyword := range keywords {
		id := model.CrawlStateID(source, model.TargetKindKeyword, keyword.Query)
		targets[id] = model.PollTarget{Kind: model.TargetKindKeyword, Query: keyword.Query}
		if keywordIsHot(keyword, s.now()) {
			hot[id] = true
		}
	}
	return targets, hot, nil
}

// searchLimits returns the keyword limits of a source: its pause and, for YouTube, today's search budget.
//
// Searches are counted from stored runs instead of a counter, so manual runs count too and a restart or a
// repeated settlement cannot distort the number. A source never starts a batch while a run is active, so
// no search is missing from the count when it matters.
func (s *QueueService) searchLimits(ctx context.Context, state model.SourceQueueState) (searchLimits, error) {
	limits := searchLimits{pausedUntil: state.KeywordsPausedUntil}
	if state.Source != model.SourceYouTube {
		return limits, nil
	}
	start, end := searchDay(s.now(), s.searchZone)
	runs, err := s.deps.Runs.FinishedSince(ctx, state.Source, start)
	if err != nil {
		return limits, err
	}
	limits.used, limits.budget, limits.resetAt = searchesUsed(runs), youtubeSearchBudget, end
	return limits, nil
}

// load reads a source's queue, adds states for new targets and settles its finished runs.
func (s *QueueService) load(ctx context.Context, source model.Source) (sourceQueue, error) {
	var queue sourceQueue
	targets, hot, err := s.activeTargets(ctx, source)
	if err != nil {
		return queue, err
	}
	queue.targets, queue.hot = targets, hot
	if queue.states, err = s.deps.States.States(ctx, source); err != nil {
		return queue, err
	}
	if queue.state, err = s.deps.States.Source(ctx, source); err != nil {
		return queue, err
	}
	now := s.now().UTC().Truncate(time.Millisecond)
	var added []model.CrawlState
	for id, target := range queue.targets {
		if _, known := queue.states[id]; !known {
			state := newCrawlState(source, target.Kind, target.Key(), now)
			queue.states[id] = state
			added = append(added, state)
		}
	}
	if err := s.deps.States.SaveStates(ctx, added); err != nil {
		return queue, err
	}
	var resetAt time.Time
	if source == model.SourceYouTube {
		_, resetAt = searchDay(now, s.searchZone)
	}
	runs, err := s.deps.Runs.Unsettled(ctx, source, now.Add(-queueSettleWindow))
	if err != nil {
		return queue, err
	}
	for _, run := range runs {
		changed := settleTargets(run, queue.states, hot, now)
		if err := s.deps.States.SaveStates(ctx, changed); err != nil {
			return queue, err
		}
		if run.Queued {
			queue.state = settleSource(queue.state, run, resetAt, now)
			if err := s.deps.States.SaveSource(ctx, queue.state); err != nil {
				return queue, err
			}
			s.deps.Logger.InfoContext(ctx, "crawl batch settled", "source", source, "run_id", run.ID, "status", run.Status,
				"targets", len(run.Input.Targets), "failed", run.Counts.TargetsFailed, "not_attempted", run.Counts.TargetsNotAttempted,
				"items", run.Counts.ItemsPublished, "rate_limit_pauses", run.Counts.RateLimitPauses,
				"target_delay_seconds", queue.state.TargetDelaySeconds, "paused_until", queue.state.PausedUntil,
				"keywords_paused_until", queue.state.KeywordsPausedUntil)
			if queue.state.StoppedAt != nil {
				s.deps.Logger.ErrorContext(ctx, "crawl queue source stopped until an admin saves its schedule", "source", source,
					"run_id", run.ID, "reason", queue.state.StopReason)
			}
		}
		if crawled := crawledTargets(run); !run.Queued && crawled > 0 && dailyTargetCap(source) > 0 {
			queue.state = payForTargets(queue.state, crawled, run.RequestedAt)
			if err := s.deps.States.SaveSource(ctx, queue.state); err != nil {
				return queue, err
			}
		}
		if err := s.deps.Runs.MarkSettled(ctx, run.ID, now); err != nil {
			return queue, err
		}
	}
	pullHotKeywords(queue.states, hot)
	queue.limits, err = s.searchLimits(ctx, queue.state)
	return queue, err
}

// startBatch starts the due targets of a source and reports whether its lane is now taken.
func (s *QueueService) startBatch(ctx context.Context, queue sourceQueue) bool {
	source, now := queue.state.Source, s.now().UTC().Truncate(time.Millisecond)
	batch := selectBatch(source, queue.targets, queue.states, queue.hot, queue.limits, s.batchRule(source), now)
	if len(batch) == 0 {
		return false
	}
	var tune func(*model.RuntimeOverrides)
	if source == model.SourceTikTok {
		delay := s.tiktokTargetDelay(queue.state)
		tune = func(options *model.RuntimeOverrides) {
			low, high := delay*0.7, delay*1.3
			options.TargetDelayMinSeconds, options.TargetDelayMaxSeconds = &low, &high
		}
	}
	run, err := s.deps.Creator.CreateQueued(ctx, source, batch, tune)
	if errors.Is(err, model.ErrScraperRunAlreadyActive) {
		return true
	}
	if err != nil {
		// A stored run that could not be dispatched is settled on the next tick, which pauses the source.
		s.deps.Logger.WarnContext(ctx, "crawl batch not started", "source", source, "targets", len(batch), "error", err)
		return false
	}
	queue.state.LastRunAt = &now
	queue.state = payForTargets(queue.state, len(batch), now)
	if err := s.deps.States.SaveSource(ctx, queue.state); err != nil {
		s.deps.Logger.ErrorContext(ctx, "save crawl queue source failed", "source", source, "error", err)
	}
	s.deps.Logger.InfoContext(ctx, "crawl batch started", "source", source, "run_id", run.ID, "targets", len(batch))
	return true
}
