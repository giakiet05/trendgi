package service

import (
	"cmp"
	"hash/fnv"
	"slices"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// Crawl queue policy (ADR-0057; docs/v0.9.22-plan.md, sections 2.5 and 2.6). Its numbers are
// model.QueueSettings, which admins change per source.

// youtubeSearchZone is the timezone whose midnight resets the YouTube search quota.
const youtubeSearchZone = "America/Los_Angeles"

// newCrawlState schedules a target the queue has not seen: keywords at once because their topic is hot,
// seeds spread over SeedSpread by a stable hash so they do not all become due together.
func newCrawlState(cfg model.QueueSettings, source model.Source, kind, key string, now time.Time) model.CrawlState {
	id := model.CrawlStateID(source, kind, key)
	due := now
	if kind == model.TargetKindSeed {
		due = now.Add(spreadOffset(id, cfg.SeedSpread))
	}
	return model.CrawlState{ID: id, Source: source, Kind: kind, Key: key, NextDueAt: due, CreatedAt: now, UpdatedAt: now}
}

// spreadOffset maps a crawl state ID to a stable offset in [0, width), in whole seconds.
func spreadOffset(id string, width time.Duration) time.Duration {
	hash := fnv.New32a()
	_, _ = hash.Write([]byte(id)) // hash.Hash.Write never fails.
	return time.Duration(hash.Sum32()) % (width / time.Second) * time.Second
}

// keywordIsHot reports whether a keyword is new or recently pulled items into its topic.
func keywordIsHot(cfg model.QueueSettings, keyword model.ScraperKeyword, now time.Time) bool {
	return now.Sub(keyword.LiveSince()) < cfg.KeywordNewFor || (keyword.LastHitAt != nil && now.Sub(*keyword.LastHitAt) < cfg.KeywordHotFor)
}

// keywordInterval returns how often a source searches one keyword: always after KeywordInterval, except on
// YouTube. YouTube allows few searches a day: a keyword takes the slowest step, or NormalInterval at most while
// it is hot, at which a search is not expected to find more than VideosPerSearch new videos.
func keywordInterval(cfg model.QueueSettings, state model.CrawlState, hot bool) time.Duration {
	if state.Source != model.SourceYouTube {
		return cfg.KeywordInterval
	}
	if state.PostsPerDay == nil {
		return cfg.NormalInterval
	}
	for _, interval := range []time.Duration{cfg.SlowestInterval, cfg.SlowInterval, cfg.NormalInterval, cfg.ActiveInterval} {
		if (!hot || interval <= cfg.NormalInterval) && *state.PostsPerDay*interval.Hours()/24 <= cfg.VideosPerSearch {
			return interval
		}
	}
	return cfg.BusyInterval
}

// pullHotKeywords brings forward keywords that became hot after their next search was scheduled: the
// pipeline finds out whether a search fed its topic only hours after the search was settled.
func pullHotKeywords(cfg model.QueueSettings, states map[string]model.CrawlState, hot map[string]bool) {
	for id := range hot {
		state, known := states[id]
		if !known || state.LastAttemptAt == nil {
			continue
		}
		due := state.LastAttemptAt.Add(keywordInterval(cfg, state, true))
		// A keyword settled moments ago, for example cancelled, keeps its short rest.
		if rested := state.UpdatedAt.Add(cfg.CancelDelay); rested.After(due) {
			due = rested
		}
		if due.Before(state.NextDueAt) {
			state.NextDueAt = due
			states[id] = state
		}
	}
}

// seedInterval chooses how often a seed is crawled: busy seeds by their posts per day, quiet ones by the
// time since their last post. A seed that posts again returns to NormalInterval with its next crawl. Facebook
// seeds that post are paced by how fast their few visible posts are replaced instead.
func seedInterval(cfg model.QueueSettings, state model.CrawlState, now time.Time) time.Duration {
	switch {
	case state.Dormant:
		return cfg.SlowestInterval
	case state.PostsPerDay == nil:
		return cfg.NormalInterval
	case state.Source == model.SourceFacebook && state.VisiblePosts > 0 && state.LatestPublishedAt != nil && now.Sub(*state.LatestPublishedAt) < cfg.QuietAfter:
		return visibleInterval(cfg, state.VisiblePosts, *state.PostsPerDay)
	case *state.PostsPerDay >= cfg.BusyPostsPerDay:
		return cfg.BusyInterval
	case *state.PostsPerDay >= cfg.ActivePostsPerDay:
		return cfg.ActiveInterval
	case state.LatestPublishedAt == nil:
		// No crawl has found a post yet. One empty crawl may be a silent failure, so wait for a second.
		if now.Sub(state.CreatedAt) < cfg.QuietAfter {
			return cfg.SlowInterval
		}
		return cfg.SlowestInterval
	case now.Sub(*state.LatestPublishedAt) >= cfg.SilentAfter:
		return cfg.SlowestInterval
	case now.Sub(*state.LatestPublishedAt) >= cfg.QuietAfter:
		return cfg.SlowInterval
	default:
		return cfg.NormalInterval
	}
}

// visibleInterval returns when to visit a seed again so that its visible posts are not all replaced by then.
//
// Parameters:
//   - cfg: settings of the source.
//   - visible: posts the latest visit saw.
//   - postsPerDay: how often the seed posts.
func visibleInterval(cfg model.QueueSettings, visible int64, postsPerDay float64) time.Duration {
	if postsPerDay <= 0 {
		return cfg.VisibleMaxInterval
	}
	replaced := float64(visible) / postsPerDay * 24 * float64(time.Hour)
	return time.Duration(min(max(replaced*cfg.VisibleShare, float64(cfg.VisibleMinInterval)), float64(cfg.VisibleMaxInterval))).Truncate(time.Minute)
}

// payForTargets moves the earliest next batch of a capped source behind the share of the day that count
// targets use up, at most one day. Spreading the cap this way also keeps a long backlog from hitting the
// platform at once. After a block the share is stretched by the pace factor.
//
// Parameters:
//   - cfg: settings of the source.
//   - state: queue state of the source.
//   - count: targets of the batch or manual run.
//   - from: when the targets were requested.
func payForTargets(cfg model.QueueSettings, state model.SourceQueueState, count int, from time.Time) model.SourceQueueState {
	limit := cfg.TargetsPerDay
	if limit == 0 {
		return state
	}
	gap := time.Duration(min(count, limit)) * 24 * time.Hour / time.Duration(limit)
	next := from.Add(min(time.Duration(float64(gap)*max(state.PaceFactor, 1)), 24*time.Hour))
	if state.NextBatchAt == nil || next.After(*state.NextBatchAt) {
		state.NextBatchAt = &next
	}
	return state
}

// crawledTargets counts the targets a finished run tried; a run cancelled early costs only those.
func crawledTargets(run model.ScraperRun) int {
	count := 0
	for _, result := range run.TargetResults {
		if result.State != model.TargetNotAttempted {
			count++
		}
	}
	return count
}

// lateness returns how many of its own intervals a target is overdue. Under a backlog a seed due every
// three hours goes before one due every other day, although the slow one has waited longer.
func lateness(cfg model.QueueSettings, state model.CrawlState, now time.Time) float64 {
	hours := state.IntervalHours
	if hours == 0 {
		hours = int(cfg.NormalInterval / time.Hour)
	}
	return now.Sub(state.NextDueAt).Hours() / float64(hours)
}

// searchLimits bounds the keyword searches a source may start; the zero value allows full batches.
type searchLimits struct {
	// pausedUntil rests all keywords after the platform blocked a search.
	pausedUntil *time.Time
	// used and budget count searches until resetAt; a zero resetAt means there is no daily budget.
	used, budget int
	resetAt      time.Time
}

// allowed returns how many keywords one batch may hold at the given time, perBatch at most.
func (l searchLimits) allowed(perBatch int, at time.Time) int {
	if l.pausedUntil != nil && l.pausedUntil.After(at) {
		return 0
	}
	if l.resetAt.IsZero() || !at.Before(l.resetAt) {
		return perBatch
	}
	return min(perBatch, max(0, l.budget-l.used))
}

// searchDay returns the start and end of the YouTube quota day holding the given time. Quota resets at
// midnight Pacific time, so a day lasts 23 or 25 hours when daylight saving time changes.
func searchDay(now time.Time, zone *time.Location) (time.Time, time.Time) {
	local := now.In(zone)
	start := time.Date(local.Year(), local.Month(), local.Day(), 0, 0, 0, 0, zone)
	return start.UTC(), start.AddDate(0, 0, 1).UTC()
}

// searchesUsed counts the searches of finished runs. The scraper requests one page per keyword and never
// retries it, so every keyword it tried is one search. A run that ended without outcomes counts in full.
func searchesUsed(runs []model.ScraperRun) int {
	used := 0
	for _, run := range runs {
		if len(run.TargetResults) == 0 {
			if run.StartedAt != nil {
				for _, target := range run.Input.Targets {
					if target.Kind == model.TargetKindKeyword {
						used++
					}
				}
			}
			continue
		}
		for _, result := range run.TargetResults {
			if result.Kind == model.TargetKindKeyword && result.State != model.TargetNotAttempted {
				used++
			}
		}
	}
	return used
}

// selectBatch picks the due targets of one run, hot keywords first, then other keywords and then the seeds
// that are latest for their own pace.
//
// Parameters:
//   - cfg: settings of the source.
//   - targets: active targets by crawl state ID.
//   - states: crawl states of the source, including inactive targets.
//   - hot: hot keywords by crawl state ID.
//   - limits: pause and daily budget of keyword searches.
//   - now: current time.
//
// Returns nil while fewer than a full batch is due and nothing has waited longer than the gathering time.
func selectBatch(cfg model.QueueSettings, targets map[string]model.PollTarget, states map[string]model.CrawlState, hot map[string]bool, limits searchLimits, now time.Time) []model.PollTarget {
	var keywords, seeds []model.CrawlState
	for id := range targets {
		state, known := states[id]
		if !known || state.NextDueAt.After(now) {
			continue
		}
		if state.Kind == model.TargetKindKeyword {
			keywords = append(keywords, state)
		} else {
			seeds = append(seeds, state)
		}
	}
	byDue := func(a, b model.CrawlState) int {
		if order := a.NextDueAt.Compare(b.NextDueAt); order != 0 {
			return order
		}
		return strings.Compare(a.ID, b.ID)
	}
	slices.SortFunc(keywords, func(a, b model.CrawlState) int {
		if hot[a.ID] != hot[b.ID] {
			if hot[a.ID] {
				return -1
			}
			return 1
		}
		return byDue(a, b)
	})
	slices.SortFunc(seeds, func(a, b model.CrawlState) int {
		if order := cmp.Compare(lateness(cfg, b, now), lateness(cfg, a, now)); order != 0 {
			return order
		}
		return strings.Compare(a.ID, b.ID)
	})
	chosen := slices.Clone(keywords[:min(len(keywords), limits.allowed(cfg.KeywordsPerBatch, now))])
	chosen = append(chosen, seeds[:min(len(seeds), cfg.BatchSize-len(chosen))]...)
	waited := slices.ContainsFunc(chosen, func(state model.CrawlState) bool { return now.Sub(state.NextDueAt) >= cfg.BatchWait })
	if len(chosen) < cfg.BatchSize && !waited {
		return nil
	}
	batch := make([]model.PollTarget, 0, len(chosen))
	for _, state := range chosen {
		batch = append(batch, targets[state.ID])
	}
	return batch
}

// settleTargets reschedules the targets of one terminal run and returns the changed states.
//
// Parameters:
//   - cfg: settings of the source.
//   - run: terminal run.
//   - states: crawl states of the source by ID.
//   - hot: hot keywords by crawl state ID.
//   - now: current time.
func settleTargets(cfg model.QueueSettings, run model.ScraperRun, states map[string]model.CrawlState, hot map[string]bool, now time.Time) []model.CrawlState {
	results := make(map[string]model.TargetResult, len(run.TargetResults))
	for _, result := range run.TargetResults {
		results[model.CrawlStateID(run.Source, result.Kind, result.Key)] = result
	}
	var changed []model.CrawlState
	for _, target := range run.Input.Targets {
		id := model.CrawlStateID(run.Source, target.Kind, target.Key())
		state, known := states[id]
		if !known || state.LastRunID == run.ID {
			continue
		}
		result, reported := results[id]
		switch {
		case !reported && run.Status == model.RunCancelled:
			state.NextDueAt = now.Add(cfg.CancelDelay)
		case !reported && (!run.Queued || run.StartedAt == nil):
			// Nothing ran (scraper unreachable), or an older run without outcomes: keep the due time.
			continue
		case !reported:
			// The scraper died mid-batch, or did not mention this target. A target that keeps crashing the
			// browser returns to its usual interval and cannot occupy the queue.
			state.ConsecutiveFailures++
			state.LastError, state.LastAttemptAt = "OUTCOME_UNKNOWN", &now
			state.NextDueAt = now.Add(retryDelay(cfg, state, hot[id], cfg.LostRetry, now))
		case result.State == model.TargetNotAttempted:
			continue
		case result.State == model.TargetFailed && result.ItemCount == 0:
			state.ConsecutiveFailures++
			state.LastError, state.LastAttemptAt = "", &now
			if result.ErrorCode != nil {
				state.LastError = *result.ErrorCode
			}
			if state.Kind == model.TargetKindKeyword && isSearchBlockCode(state.LastError) {
				// The platform refused searching, not this keyword: it only goes to the back of the line.
				state.NextDueAt = now.Add(cfg.BlockedPause)
			} else {
				state.NextDueAt = now.Add(retryDelay(cfg, state, hot[id], cfg.FailedRetry, now))
			}
		default:
			settleSuccess(cfg, &state, result, run, hot[id], now)
		}
		state.LastRunID, state.UpdatedAt = run.ID, now
		states[id] = state
		changed = append(changed, state)
	}
	return changed
}

// settleSuccess updates the posting rate of a collected target and schedules its next crawl.
//
// A large run started by a person or a schedule slot collects targets the queue would have crawled hours
// apart. Its next due times are spread over one interval, centred on the usual time, so they do not all
// become due together.
func settleSuccess(cfg model.QueueSettings, state *model.CrawlState, result model.TargetResult, run model.ScraperRun, hot bool, now time.Time) {
	state.ConsecutiveFailures, state.LastError = 0, ""
	state.LastAttemptAt, state.LastSuccessAt = &now, &now
	if result.LatestPublishedAt != nil && (state.LatestPublishedAt == nil || result.LatestPublishedAt.After(*state.LatestPublishedAt)) {
		state.LatestPublishedAt = result.LatestPublishedAt
	}
	rate := result.PostsPerDay
	var interval time.Duration
	if state.Kind == model.TargetKindKeyword {
		// A topic can rest for a day and burst again, so the average of the window counts as well.
		rate = max(rate, float64(result.ItemCount)/(cfg.SearchWindow.Hours()/24))
		state.PostsPerDay = &rate
		interval = keywordInterval(cfg, *state, hot)
	} else {
		// A Facebook visit that broke off saw fewer posts than the wall lets through and guessed its rate
		// from those, so it does not change the pace.
		cutShort := state.Source == model.SourceFacebook && result.State == model.TargetFailed
		switch {
		case state.PostsPerDay != nil && cutShort:
			rate = *state.PostsPerDay
		case state.PostsPerDay != nil:
			rate = *state.PostsPerDay*(1-cfg.RateWeight) + rate*cfg.RateWeight
		}
		state.PostsPerDay = &rate
		if !cutShort {
			state.VisiblePosts = result.ItemCount
		}
		lastPost := state.CreatedAt
		if state.LatestPublishedAt != nil && state.LatestPublishedAt.After(lastPost) {
			lastPost = *state.LatestPublishedAt
		}
		state.Dormant = now.Sub(lastPost) >= cfg.DormantAfter
		interval = seedInterval(cfg, *state, now)
	}
	state.IntervalHours = int(interval / time.Hour)
	state.NextDueAt = now.Add(interval)
	if !run.Queued && len(run.Input.Targets) > cfg.BatchSize {
		state.NextDueAt = now.Add(interval/2 + spreadOffset(state.ID, interval))
	}
}

// runErrorCodes returns the error codes of a run and of its failed targets, the run's own code first.
func runErrorCodes(run model.ScraperRun) []string {
	var codes []string
	if run.Error != nil {
		codes = append(codes, run.Error.Code)
	}
	for _, result := range run.TargetResults {
		if result.ErrorCode != nil {
			codes = append(codes, *result.ErrorCode)
		}
	}
	return codes
}

// needsOperator reports whether a code means the platform wants the account owner to sign in or verify.
// Trying again on its own could get the account locked. TikTok crawls without relying on an account, so
// its challenges count as ordinary blocks.
func needsOperator(source model.Source, code string) bool {
	switch code {
	case "AUTH_REQUIRED", "SESSION_MISSING", "SESSION_EXPIRED", "ACCOUNT_RESTRICTED":
		return true
	case "CHALLENGE_REQUIRED":
		return source != model.SourceTikTok
	default:
		return false
	}
}

// isBlockCode reports whether a code means the platform refused or throttled the crawl.
func isBlockCode(code string) bool {
	return code == "RATE_LIMITED" || code == "FACEBOOK_THROTTLED" || code == "CHALLENGE_REQUIRED" || strings.HasPrefix(code, "ACCESS_DENIED")
}

// isSearchBlockCode reports whether a code of a keyword means the platform refuses searches for now. TikTok
// shows a blocked search as empty results, which its scraper reports as SEARCH_RESULTS_UNVERIFIED.
func isSearchBlockCode(code string) bool {
	return isBlockCode(code) || code == "SEARCH_BLOCKED" || code == "SEARCH_RESULTS_UNVERIFIED" || code == "QUOTA_EXCEEDED"
}

// onlySearchBlocked reports whether the platform refused the keywords of a run but none of its seeds, so
// seeds may continue. Codes that need the account owner always concern the whole source. So does a refusal by
// Facebook itself, because its keywords are searched on DuckDuckGo and then open Facebook posts.
func onlySearchBlocked(run model.ScraperRun) bool {
	blocked := false
	for _, result := range run.TargetResults {
		if result.ErrorCode == nil {
			continue
		}
		switch {
		case needsOperator(run.Source, *result.ErrorCode):
			return false
		case run.Source == model.SourceFacebook && isBlockCode(*result.ErrorCode):
			return false
		case result.Kind == model.TargetKindKeyword:
			blocked = blocked || isSearchBlockCode(*result.ErrorCode)
		case isBlockCode(*result.ErrorCode) || run.Status != model.RunCompleted:
			// A failed run with failed seeds has more wrong than its searches.
			return false
		}
	}
	return blocked && (run.Error == nil || !needsOperator(run.Source, run.Error.Code))
}

// settleSearches rests or releases the keywords of a source after one terminal run.
//
// Parameters:
//   - cfg: settings of the source.
//   - state: queue state of the source.
//   - run: terminal run.
//   - resetAt: when the daily search quota resets, or the zero time without one; the rest ends by then.
//   - now: current time.
func settleSearches(cfg model.QueueSettings, state model.SourceQueueState, run model.ScraperRun, resetAt, now time.Time) model.SourceQueueState {
	if onlySearchBlocked(run) {
		state.BlockedSearchRuns++
		until := now.Add(cfg.BlockedPause)
		if !resetAt.IsZero() && resetAt.Before(until) {
			until = resetAt
		}
		state.KeywordsPausedUntil = &until
	} else if slices.ContainsFunc(run.TargetResults, func(result model.TargetResult) bool {
		return result.Kind == model.TargetKindKeyword && result.State == model.TargetCompleted
	}) {
		state.BlockedSearchRuns, state.KeywordsPausedUntil = 0, nil
	}
	return state
}

// settleSource updates a source's pause, stop and pace after one terminal run. A run that failed only
// because searches were blocked leaves the source running; settleSearches rests its keywords.
//
// Parameters:
//   - cfg: settings of the source.
//   - state: queue state of the source.
//   - run: terminal run.
//   - resetAt: when the daily search quota resets, or the zero time without one.
//   - now: current time.
func settleSource(cfg model.QueueSettings, state model.SourceQueueState, run model.ScraperRun, resetAt, now time.Time) model.SourceQueueState {
	if state.LastRunID == run.ID {
		return state
	}
	state.LastRunID = run.ID
	state = settleSearches(cfg, state, run, resetAt, now)
	codes := runErrorCodes(run)
	blocked := run.Counts.RateLimitPauses > 0 || slices.ContainsFunc(codes, isBlockCode)
	switch {
	case run.Status == model.RunCompleted:
		state.FailedRuns, state.BlockedRuns, state.PausedUntil = 0, 0, nil
	case onlySearchBlocked(run):
		// Seeds were not refused: neither pause the source nor clear an earlier pause.
	case run.Status == model.RunFailed || run.Status == model.RunUnknown:
		state.FailedRuns++
		pause := cfg.ErrorPause
		if blocked {
			pause = cfg.BlockedPause
			state.BlockedRuns++
		} else {
			state.BlockedRuns = 0
		}
		until := now.Add(pause)
		state.PausedUntil = &until
		if index := slices.IndexFunc(codes, func(code string) bool { return needsOperator(run.Source, code) }); index >= 0 {
			state.StoppedAt, state.StopReason = &now, codes[index]
		} else if cfg.MaxBlockedRuns > 0 && state.BlockedRuns >= cfg.MaxBlockedRuns {
			state.StoppedAt, state.StopReason = &now, "BLOCKED_REPEATEDLY"
		}
	}
	if run.Source == model.SourceFacebook {
		switch factor := max(state.PaceFactor, 1); {
		case blocked:
			state.PaceFactor = min(factor*cfg.PaceBlockFactor, cfg.PaceMax)
		case run.Status == model.RunCompleted:
			state.PaceFactor = max(factor*cfg.PaceRecovery, 1)
		}
	}
	if run.Source == model.SourceTikTok && run.StartedAt != nil {
		delay := tiktokDelay(cfg, state)
		if blocked {
			delay *= cfg.DelayBlockFactor
		} else if run.Status == model.RunCompleted {
			delay *= cfg.DelayRecovery
		}
		state.TargetDelaySeconds = min(max(delay, cfg.DelayMin.Seconds()), cfg.DelayMax.Seconds())
	}
	return state
}

// tiktokDelay returns the current adaptive delay between TikTok targets, in seconds. A stored delay outside the
// limits, left from before an admin changed them, is moved to the nearest one.
func tiktokDelay(cfg model.QueueSettings, state model.SourceQueueState) float64 {
	if state.TargetDelaySeconds == 0 {
		return cfg.DelayStart.Seconds()
	}
	return min(max(state.TargetDelaySeconds, cfg.DelayMin.Seconds()), cfg.DelayMax.Seconds())
}

// retryDelay returns how long a target that just failed waits: the given fixed time, or its usual interval once
// it failed SlowAfterFailures times in a row.
//
// Parameters:
//   - cfg: settings of the source.
//   - state: state of the target, with this failure already counted.
//   - hot: whether the target is a hot keyword.
//   - wait: wait before the next try.
//   - now: current time.
func retryDelay(cfg model.QueueSettings, state model.CrawlState, hot bool, wait time.Duration, now time.Time) time.Duration {
	if state.ConsecutiveFailures < cfg.SlowAfterFailures {
		return wait
	}
	return max(wait, targetInterval(cfg, state, hot, now))
}
