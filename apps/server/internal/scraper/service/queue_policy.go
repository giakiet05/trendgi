package service

import (
	"cmp"
	"hash/fnv"
	"slices"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// Crawl queue policy (ADR-0057; docs/v0.9.22-plan.md, sections 2.5 and 2.6).
const (
	queueBatchSize       = 25
	queueKeywordsPerRun  = 5
	queueSpread          = 24 * time.Hour
	queueDormantAfter    = 14 * 24 * time.Hour
	queueDailyInterval   = 24 * time.Hour
	queueSlowInterval    = 48 * time.Hour
	queueSlowestInterval = 72 * time.Hour
	// queueQuietAfter without a new post makes a seed slow, queueSilentAfter makes it slowest. Every crawl
	// reads back to the previous one, so nothing is lost, only found later.
	queueQuietAfter  = 72 * time.Hour
	queueSilentAfter = 7 * 24 * time.Hour
	// queueBatchWait lets due targets gather so a browser is not started for a single one.
	queueBatchWait = 15 * time.Minute
	// queueCancelDelay keeps a cancelled batch from starting again at once.
	queueCancelDelay = time.Hour

	queueBusyPostsPerDay   = 40
	queueActivePostsPerDay = 20
	// queueRateWeight is the weight of the newest crawl in the moving average of posts per day.
	queueRateWeight = 0.3

	// keywordPostsPerSearch is how many new videos a YouTube search is planned to find. A search returns only
	// the 50 newest and topics burst, so the plan leaves most of the page free. Measured in
	// experiments/queue-budget.
	keywordPostsPerSearch = 15
	// keywordWindowDays is how far back a search looks (YOUTUBE_MAX_AGE_HOURS).
	keywordWindowDays = 7
	// A keyword is hot while it is new or its topic recently gained items from it.
	keywordNewFor     = 72 * time.Hour
	keywordHotFor     = 48 * time.Hour
	youtubeSearchZone = "America/Los_Angeles"
	// youtubeSearchBudget stays below the 100 search.list calls YouTube allows per day by default.
	youtubeSearchBudget = 90

	// facebookTargetsPerDay caps how many Facebook seeds and keywords are crawled in a day, manual runs
	// included, because Facebook sees one IP and shares its browser lane with Threads. Lower it when Facebook
	// starts to block; batches are then spaced further apart and quiet seeds wait longest.
	facebookTargetsPerDay = 600
	// facebookMaxPaceFactor limits how far repeated blocks stretch the gap between batches, and
	// facebookPaceRecovery is the share of the factor each clean batch keeps.
	facebookMaxPaceFactor = 4.0
	facebookPaceRecovery  = 0.9
	// Logged out, a Facebook visit shows only the 6 to 9 newest posts. A seed is visited again after
	// facebookVisibleShare of the time in which its visible posts are replaced, within the two bounds.
	facebookVisibleShare = 0.6
	facebookMinInterval  = 2 * time.Hour
	facebookMaxInterval  = 48 * time.Hour

	queueErrorPause   = 5 * time.Minute
	queueBlockedPause = 45 * time.Minute
	queueMaxPause     = 6 * time.Hour
	// queueMaxBlockedRuns is how many blocked runs in a row stop a source until an admin looks at it. Facebook
	// is exempt: it is crawled without an account, so waiting longer each time is enough.
	queueMaxBlockedRuns = 3

	// Average pause between TikTok targets in seconds. The range is narrow because TikTok asks for a challenge
	// about every ten minutes whatever the pace, so longer pauses only add challenges per target
	// (experiments/tiktok-fewer-challenges); the scraper itself rests after a rate limit.
	tiktokStartDelay = 20.0
	tiktokMinDelay   = 20.0
	tiktokMaxDelay   = 30.0
)

// batchRule decides when a source has enough due targets to start a batch.
type batchRule struct {
	// size is the largest batch; that many due targets start at once.
	size int
	// wait is how long a due target waits for the batch to fill up.
	wait time.Duration
}

// defaultBatchRule applies to every source whose batches are not tuned.
var defaultBatchRule = batchRule{size: queueBatchSize, wait: queueBatchWait}

// newCrawlState schedules a target the queue has not seen: keywords at once because their topic is hot,
// seeds spread over a day by a stable hash so they do not all become due together.
func newCrawlState(source model.Source, kind, key string, now time.Time) model.CrawlState {
	id := model.CrawlStateID(source, kind, key)
	due := now
	if kind == model.TargetKindSeed {
		due = now.Add(spreadOffset(id, queueSpread))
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
func keywordIsHot(keyword model.ScraperKeyword, now time.Time) bool {
	return now.Sub(keyword.LiveSince()) < keywordNewFor || (keyword.LastHitAt != nil && now.Sub(*keyword.LastHitAt) < keywordHotFor)
}

// keywordInterval returns how often a source searches one keyword. TikTok search is currently blocked, so
// it is only probed. YouTube allows few searches a day: a keyword rests for one to three days, at most one
// while it is hot, and less only when more videos appear than one search returns.
func keywordInterval(state model.CrawlState, hot bool) time.Duration {
	switch state.Source {
	case model.SourceYouTube:
		if state.PostsPerDay == nil {
			return queueDailyInterval
		}
		for _, interval := range []time.Duration{queueSlowestInterval, queueSlowInterval, queueDailyInterval, 12 * time.Hour} {
			if (!hot || interval <= queueDailyInterval) && *state.PostsPerDay*interval.Hours()/24 <= keywordPostsPerSearch {
				return interval
			}
		}
		return 6 * time.Hour
	case model.SourceTikTok:
		return queueDailyInterval
	default:
		return 6 * time.Hour
	}
}

// pullHotKeywords brings forward keywords that became hot after their next search was scheduled: the
// pipeline finds out whether a search fed its topic only hours after the search was settled.
func pullHotKeywords(states map[string]model.CrawlState, hot map[string]bool) {
	for id := range hot {
		state, known := states[id]
		if !known || state.LastAttemptAt == nil {
			continue
		}
		due := state.LastAttemptAt.Add(keywordInterval(state, true))
		// A keyword settled moments ago, for example cancelled, keeps its short rest.
		if rested := state.UpdatedAt.Add(queueCancelDelay); rested.After(due) {
			due = rested
		}
		if due.Before(state.NextDueAt) {
			state.NextDueAt = due
			states[id] = state
		}
	}
}

// seedInterval chooses how often a seed is crawled: busy seeds by their posts per day, quiet ones by the
// time since their last post. A seed that posts again returns to once a day with its next crawl. Facebook
// seeds that post are paced by how fast their few visible posts are replaced instead.
func seedInterval(state model.CrawlState, now time.Time) time.Duration {
	switch {
	case state.Dormant:
		return queueSlowestInterval
	case state.PostsPerDay == nil:
		return queueDailyInterval
	case state.Source == model.SourceFacebook && state.VisiblePosts > 0 && state.LatestPublishedAt != nil && now.Sub(*state.LatestPublishedAt) < queueQuietAfter:
		return visibleInterval(state.VisiblePosts, *state.PostsPerDay)
	case *state.PostsPerDay >= queueBusyPostsPerDay:
		return 6 * time.Hour
	case *state.PostsPerDay >= queueActivePostsPerDay:
		return 12 * time.Hour
	case state.LatestPublishedAt == nil:
		// No crawl has found a post yet. One empty crawl may be a silent failure, so wait for a second.
		if now.Sub(state.CreatedAt) < queueQuietAfter {
			return queueSlowInterval
		}
		return queueSlowestInterval
	case now.Sub(*state.LatestPublishedAt) >= queueSilentAfter:
		return queueSlowestInterval
	case now.Sub(*state.LatestPublishedAt) >= queueQuietAfter:
		return queueSlowInterval
	default:
		return queueDailyInterval
	}
}

// visibleInterval returns when to visit a seed again so that its visible posts are not all replaced by then.
//
// Parameters:
//   - visible: posts the latest visit saw.
//   - postsPerDay: how often the seed posts.
func visibleInterval(visible int64, postsPerDay float64) time.Duration {
	if postsPerDay <= 0 {
		return facebookMaxInterval
	}
	replaced := float64(visible) / postsPerDay * 24 * float64(time.Hour)
	return time.Duration(min(max(replaced*facebookVisibleShare, float64(facebookMinInterval)), float64(facebookMaxInterval))).Truncate(time.Minute)
}

// dailyTargetCap returns how many targets of a source may be crawled in a day, or zero without a cap.
func dailyTargetCap(source model.Source) int {
	if source == model.SourceFacebook {
		return facebookTargetsPerDay
	}
	return 0
}

// payForTargets moves the earliest next batch of a capped source behind the share of the day that count
// targets use up, at most one day. Spreading the cap this way also keeps a long backlog from hitting the
// platform at once. After a block the share is stretched by the pace factor.
//
// Parameters:
//   - state: queue state of the source.
//   - count: targets of the batch or manual run.
//   - from: when the targets were requested.
func payForTargets(state model.SourceQueueState, count int, from time.Time) model.SourceQueueState {
	limit := dailyTargetCap(state.Source)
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
func lateness(state model.CrawlState, now time.Time) float64 {
	hours := state.IntervalHours
	if hours == 0 {
		hours = int(queueDailyInterval / time.Hour)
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

// allowed returns how many keywords one batch may hold at the given time.
func (l searchLimits) allowed(at time.Time) int {
	if l.pausedUntil != nil && l.pausedUntil.After(at) {
		return 0
	}
	if l.resetAt.IsZero() || !at.Before(l.resetAt) {
		return queueKeywordsPerRun
	}
	return min(queueKeywordsPerRun, max(0, l.budget-l.used))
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
//   - source: source the targets belong to.
//   - targets: active targets by crawl state ID.
//   - states: crawl states of the source, including inactive targets.
//   - hot: hot keywords by crawl state ID.
//   - limits: pause and daily budget of keyword searches.
//   - rule: batch size and gathering time.
//   - now: current time.
//
// Returns nil while fewer than a full batch is due and nothing has waited longer than the gathering time.
func selectBatch(source model.Source, targets map[string]model.PollTarget, states map[string]model.CrawlState, hot map[string]bool, limits searchLimits, rule batchRule, now time.Time) []model.PollTarget {
	keywordQuota := limits.allowed(now)
	if source == model.SourceTikTok {
		// One probe a day until TikTok search works again.
		keywordQuota = min(keywordQuota, 1)
		for _, state := range states {
			if state.Kind == model.TargetKindKeyword && state.LastAttemptAt != nil && now.Sub(*state.LastAttemptAt) < queueDailyInterval {
				keywordQuota = 0
			}
		}
	}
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
		if order := cmp.Compare(lateness(b, now), lateness(a, now)); order != 0 {
			return order
		}
		return strings.Compare(a.ID, b.ID)
	})
	chosen := slices.Clone(keywords[:min(len(keywords), keywordQuota)])
	chosen = append(chosen, seeds[:min(len(seeds), rule.size-len(chosen))]...)
	waited := slices.ContainsFunc(chosen, func(state model.CrawlState) bool { return now.Sub(state.NextDueAt) >= rule.wait })
	if len(chosen) < rule.size && !waited {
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
//   - run: terminal run.
//   - states: crawl states of the source by ID.
//   - hot: hot keywords by crawl state ID.
//   - now: current time.
func settleTargets(run model.ScraperRun, states map[string]model.CrawlState, hot map[string]bool, now time.Time) []model.CrawlState {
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
			state.NextDueAt = now.Add(queueCancelDelay)
		case !reported && (!run.Queued || run.StartedAt == nil):
			// Nothing ran (scraper unreachable), or an older run without outcomes: keep the due time.
			continue
		case !reported:
			// The scraper died mid-batch, or did not mention this target. Back off so that a target which
			// crashes the browser cannot occupy the queue.
			state.ConsecutiveFailures++
			state.LastError, state.LastAttemptAt = "OUTCOME_UNKNOWN", &now
			state.NextDueAt = now.Add(backoff(30*time.Minute, state.ConsecutiveFailures, queueDailyInterval))
		case result.State == model.TargetNotAttempted:
			continue
		case result.State == model.TargetFailed && result.ItemCount == 0:
			state.ConsecutiveFailures++
			state.LastError, state.LastAttemptAt = "", &now
			if result.ErrorCode != nil {
				state.LastError = *result.ErrorCode
			}
			switch {
			case state.Kind == model.TargetKindSeed:
				state.NextDueAt = now.Add(backoff(time.Hour, state.ConsecutiveFailures, queueSlowestInterval))
			case isSearchBlockCode(state.LastError):
				// The platform refused searching, not this keyword: it only goes to the back of the line.
				state.NextDueAt = now.Add(queueBlockedPause)
			default:
				state.NextDueAt = now.Add(keywordInterval(state, hot[id]))
			}
		default:
			settleSuccess(&state, result, run, hot[id], now)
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
func settleSuccess(state *model.CrawlState, result model.TargetResult, run model.ScraperRun, hot bool, now time.Time) {
	state.ConsecutiveFailures, state.LastError = 0, ""
	state.LastAttemptAt, state.LastSuccessAt = &now, &now
	if result.LatestPublishedAt != nil && (state.LatestPublishedAt == nil || result.LatestPublishedAt.After(*state.LatestPublishedAt)) {
		state.LatestPublishedAt = result.LatestPublishedAt
	}
	rate := result.PostsPerDay
	var interval time.Duration
	if state.Kind == model.TargetKindKeyword {
		// A topic can rest for a day and burst again, so the average of the window counts as well.
		rate = max(rate, float64(result.ItemCount)/keywordWindowDays)
		state.PostsPerDay = &rate
		interval = keywordInterval(*state, hot)
	} else {
		// A Facebook visit that broke off saw fewer posts than the wall lets through and guessed its rate
		// from those, so it does not change the pace.
		cutShort := state.Source == model.SourceFacebook && result.State == model.TargetFailed
		switch {
		case state.PostsPerDay != nil && cutShort:
			rate = *state.PostsPerDay
		case state.PostsPerDay != nil:
			rate = *state.PostsPerDay*(1-queueRateWeight) + rate*queueRateWeight
		}
		state.PostsPerDay = &rate
		if !cutShort {
			state.VisiblePosts = result.ItemCount
		}
		lastPost := state.CreatedAt
		if state.LatestPublishedAt != nil && state.LatestPublishedAt.After(lastPost) {
			lastPost = *state.LatestPublishedAt
		}
		state.Dormant = now.Sub(lastPost) >= queueDormantAfter
		interval = seedInterval(*state, now)
	}
	state.IntervalHours = int(interval / time.Hour)
	state.NextDueAt = now.Add(interval)
	if !run.Queued && len(run.Input.Targets) > queueBatchSize {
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

// isSearchBlockCode reports whether a code of a keyword means the platform refuses searches for now.
func isSearchBlockCode(code string) bool {
	return isBlockCode(code) || code == "SEARCH_BLOCKED" || code == "QUOTA_EXCEEDED"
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
//   - state: queue state of the source.
//   - run: terminal run.
//   - resetAt: when the daily search quota resets, or the zero time without one; the rest ends by then.
//   - now: current time.
func settleSearches(state model.SourceQueueState, run model.ScraperRun, resetAt, now time.Time) model.SourceQueueState {
	if onlySearchBlocked(run) {
		state.BlockedSearchRuns++
		until := now.Add(backoff(queueBlockedPause, state.BlockedSearchRuns, queueMaxPause))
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
//   - state: queue state of the source.
//   - run: terminal run.
//   - resetAt: when the daily search quota resets, or the zero time without one.
//   - now: current time.
func settleSource(state model.SourceQueueState, run model.ScraperRun, resetAt, now time.Time) model.SourceQueueState {
	if state.LastRunID == run.ID {
		return state
	}
	state.LastRunID = run.ID
	state = settleSearches(state, run, resetAt, now)
	codes := runErrorCodes(run)
	blocked := run.Counts.RateLimitPauses > 0 || slices.ContainsFunc(codes, isBlockCode)
	switch {
	case run.Status == model.RunCompleted:
		state.FailedRuns, state.BlockedRuns, state.PausedUntil = 0, 0, nil
	case onlySearchBlocked(run):
		// Seeds were not refused: neither pause the source nor clear an earlier pause.
	case run.Status == model.RunFailed || run.Status == model.RunUnknown:
		state.FailedRuns++
		pause := queueErrorPause
		if blocked {
			pause = queueBlockedPause
			state.BlockedRuns++
		} else {
			state.BlockedRuns = 0
		}
		until := now.Add(backoff(pause, state.FailedRuns, queueMaxPause))
		state.PausedUntil = &until
		if index := slices.IndexFunc(codes, func(code string) bool { return needsOperator(run.Source, code) }); index >= 0 {
			state.StoppedAt, state.StopReason = &now, codes[index]
		} else if state.BlockedRuns >= queueMaxBlockedRuns && run.Source != model.SourceFacebook {
			state.StoppedAt, state.StopReason = &now, "BLOCKED_REPEATEDLY"
		}
	}
	if run.Source == model.SourceFacebook {
		switch factor := max(state.PaceFactor, 1); {
		case blocked:
			state.PaceFactor = min(factor*2, facebookMaxPaceFactor)
		case run.Status == model.RunCompleted:
			state.PaceFactor = max(factor*facebookPaceRecovery, 1)
		}
	}
	if run.Source == model.SourceTikTok && run.StartedAt != nil {
		delay := tiktokDelay(state)
		if blocked {
			delay *= 1.5
		} else if run.Status == model.RunCompleted {
			delay *= 0.95
		}
		state.TargetDelaySeconds = min(max(delay, tiktokMinDelay), tiktokMaxDelay)
	}
	return state
}

// tiktokDelay returns the current adaptive delay between TikTok targets, in seconds. A stored delay above the
// limit, left by an older version, is cut to the limit.
func tiktokDelay(state model.SourceQueueState) float64 {
	if state.TargetDelaySeconds == 0 {
		return tiktokStartDelay
	}
	return min(state.TargetDelaySeconds, tiktokMaxDelay)
}

// backoff doubles base for every failure after the first, up to limit.
func backoff(base time.Duration, failures int, limit time.Duration) time.Duration {
	delay := base
	for range failures - 1 {
		if delay >= limit {
			break
		}
		delay *= 2
	}
	return min(delay, limit)
}
