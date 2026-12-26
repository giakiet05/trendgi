package service

import (
	"hash/fnv"
	"slices"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// Crawl queue policy (docs/v0.9.22-plan.md, sections 2.5 and 2.6).
const (
	queueBatchSize       = 25
	queueKeywordsPerRun  = 5
	queueSpread          = 24 * time.Hour
	queueSeedLearning    = 7 * 24 * time.Hour
	queueDormantAfter    = 14 * 24 * time.Hour
	queueDormantInterval = 72 * time.Hour
	queueDailyInterval   = 24 * time.Hour
	// queueBatchWait lets due targets gather so a browser is not started for a single one.
	queueBatchWait = 15 * time.Minute
	// queueCancelDelay keeps a cancelled batch from starting again at once.
	queueCancelDelay = time.Hour

	queueBusyPostsPerDay   = 40
	queueActivePostsPerDay = 20
	// queueRateWeight is the weight of the newest crawl in the moving average of posts per day.
	queueRateWeight = 0.3

	queueErrorPause   = 5 * time.Minute
	queueBlockedPause = 45 * time.Minute
	queueMaxPause     = 6 * time.Hour
	// queueMaxBlockedRuns is how many blocked runs in a row stop a source until an admin looks at it.
	queueMaxBlockedRuns = 3

	tiktokStartDelay = 45.0
	tiktokMinDelay   = 20.0
	tiktokMaxDelay   = 120.0
)

// newCrawlState schedules a target the queue has not seen: keywords at once because their topic is hot,
// seeds spread over a day by a stable hash so they do not all become due together.
func newCrawlState(source model.Source, kind, key string, now time.Time) model.CrawlState {
	id := model.CrawlStateID(source, kind, key)
	due := now
	if kind == model.TargetKindSeed {
		hash := fnv.New32a()
		_, _ = hash.Write([]byte(id)) // hash.Hash.Write never fails.
		due = now.Add(time.Duration(hash.Sum32()) % (queueSpread / time.Second) * time.Second)
	}
	return model.CrawlState{ID: id, Source: source, Kind: kind, Key: key, NextDueAt: due, CreatedAt: now, UpdatedAt: now}
}

// keywordInterval returns how often a source searches one keyword. YouTube allows about 100 searches a
// day and TikTok search is currently blocked, so both are slower than the 6 hours used elsewhere.
func keywordInterval(source model.Source) time.Duration {
	switch source {
	case model.SourceYouTube:
		return 12 * time.Hour
	case model.SourceTikTok:
		return 24 * time.Hour
	default:
		return 6 * time.Hour
	}
}

// seedInterval chooses how often a seed is crawled from its posts per day. Seeds added less than a week
// ago stay at once a day because one or two crawls do not show how often they post.
func seedInterval(state model.CrawlState, seedCreatedAt, now time.Time) time.Duration {
	switch {
	case state.Dormant:
		return queueDormantInterval
	case state.PostsPerDay == nil || now.Sub(seedCreatedAt) < queueSeedLearning:
		return queueDailyInterval
	case *state.PostsPerDay >= queueBusyPostsPerDay:
		return 6 * time.Hour
	case *state.PostsPerDay >= queueActivePostsPerDay:
		return 12 * time.Hour
	default:
		return queueDailyInterval
	}
}

// selectBatch picks the due targets of one run, keywords first and then the most overdue seeds.
//
// Parameters:
//   - source: source the targets belong to.
//   - targets: active targets by crawl state ID.
//   - states: crawl states of the source, including inactive targets.
//   - now: current time.
//
// Returns nil while fewer than a full batch is due and nothing has waited longer than queueBatchWait.
func selectBatch(source model.Source, targets map[string]model.PollTarget, states map[string]model.CrawlState, now time.Time) []model.PollTarget {
	keywordQuota := queueKeywordsPerRun
	if source == model.SourceTikTok {
		// One probe a day until TikTok search works again.
		keywordQuota = 1
		for _, state := range states {
			if state.Kind == model.TargetKindKeyword && state.LastAttemptAt != nil && now.Sub(*state.LastAttemptAt) < keywordInterval(source) {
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
	slices.SortFunc(keywords, byDue)
	slices.SortFunc(seeds, byDue)
	chosen := slices.Clone(keywords[:min(len(keywords), keywordQuota)])
	chosen = append(chosen, seeds[:min(len(seeds), queueBatchSize-len(chosen))]...)
	waited := slices.ContainsFunc(chosen, func(state model.CrawlState) bool { return now.Sub(state.NextDueAt) >= queueBatchWait })
	if len(chosen) < queueBatchSize && !waited {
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
//   - seedCreated: creation time of active seeds by crawl state ID.
//   - now: current time.
func settleTargets(run model.ScraperRun, states map[string]model.CrawlState, seedCreated map[string]time.Time, now time.Time) []model.CrawlState {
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
			if state.Kind == model.TargetKindKeyword {
				state.NextDueAt = now.Add(keywordInterval(run.Source))
			} else {
				state.NextDueAt = now.Add(backoff(time.Hour, state.ConsecutiveFailures, queueDormantInterval))
			}
		default:
			settleSuccess(&state, result, run, seedCreated[id], now)
		}
		state.LastRunID, state.UpdatedAt = run.ID, now
		states[id] = state
		changed = append(changed, state)
	}
	return changed
}

// settleSuccess updates the posting rate of a collected target and schedules its next crawl.
func settleSuccess(state *model.CrawlState, result model.TargetResult, run model.ScraperRun, seedCreatedAt, now time.Time) {
	state.ConsecutiveFailures, state.LastError = 0, ""
	state.LastAttemptAt, state.LastSuccessAt = &now, &now
	if result.LatestPublishedAt != nil && (state.LatestPublishedAt == nil || result.LatestPublishedAt.After(*state.LatestPublishedAt)) {
		state.LatestPublishedAt = result.LatestPublishedAt
	}
	interval := keywordInterval(run.Source)
	if state.Kind == model.TargetKindSeed {
		rate := result.PostsPerDay
		if state.PostsPerDay != nil {
			rate = *state.PostsPerDay*(1-queueRateWeight) + rate*queueRateWeight
		}
		state.PostsPerDay = &rate
		lastPost := state.CreatedAt
		if state.LatestPublishedAt != nil && state.LatestPublishedAt.After(lastPost) {
			lastPost = *state.LatestPublishedAt
		}
		state.Dormant = now.Sub(lastPost) >= queueDormantAfter
		interval = seedInterval(*state, seedCreatedAt, now)
	}
	state.IntervalHours = int(interval / time.Hour)
	state.NextDueAt = now.Add(interval)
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

// settleSource updates a source's pause, stop and pace after one terminal run.
func settleSource(state model.SourceQueueState, run model.ScraperRun, now time.Time) model.SourceQueueState {
	if state.LastRunID == run.ID {
		return state
	}
	state.LastRunID = run.ID
	codes := runErrorCodes(run)
	blocked := run.Counts.RateLimitPauses > 0 || slices.ContainsFunc(codes, isBlockCode)
	switch run.Status {
	case model.RunFailed, model.RunUnknown:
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
		} else if state.BlockedRuns >= queueMaxBlockedRuns {
			state.StoppedAt, state.StopReason = &now, "BLOCKED_REPEATEDLY"
		}
	case model.RunCompleted:
		state.FailedRuns, state.BlockedRuns, state.PausedUntil = 0, 0, nil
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

// tiktokDelay returns the current adaptive delay between TikTok targets, in seconds.
func tiktokDelay(state model.SourceQueueState) float64 {
	if state.TargetDelaySeconds == 0 {
		return tiktokStartDelay
	}
	return state.TargetDelaySeconds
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
