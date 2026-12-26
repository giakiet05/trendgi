package service

import (
	"encoding/json"
	"fmt"
	"maps"
	"os"
	"slices"
	"strconv"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"go.mongodb.org/mongo-driver/v2/bson"
)

// This file replays the real crawl queue against recorded posts. It is mounted into the service package of
// the commit under test (see REPORT.md), so the old and the new policy run through the same simulation.

const (
	simulationDays = 10 // Requests and posts are counted for the first seven days; the rest lets slow targets catch up.
	countedDays    = 7
	platformQuota  = 100 // search.list calls YouTube answers per quota day.
)

var simulationStart = time.Date(2026, 12, 26, 1, 30, 0, 0, time.UTC)

type simulatedTarget struct {
	Kind      string          `json:"kind"`
	Key       string          `json:"key"`
	CreatedAt int64           `json:"created_at"`
	State     json.RawMessage `json:"state"`
	Posts     []int64         `json:"posts"`
	Period    int64           `json:"period"`

	lastSuccess int64
	collected   map[int64]int64 // publication time to collection time
}

type simulatedSource struct {
	Limit            int                `json:"limit"`
	SecondsPerTarget float64            `json:"seconds_per_target"`
	Targets          []*simulatedTarget `json:"targets"`
}

// published returns the publication times of the repeating pattern in (from, to], oldest first.
func (s *simulatedTarget) published(from, to int64) []int64 {
	var times []int64
	if len(s.Posts) == 0 {
		return nil
	}
	for cycle := (from - s.Posts[len(s.Posts)-1]) / s.Period; ; cycle++ {
		if s.Posts[0]+cycle*s.Period > to {
			return times
		}
		for _, post := range s.Posts {
			if at := post + cycle*s.Period; at > from && at <= to {
				times = append(times, at)
			}
		}
	}
}

// crawl collects a target at the given time as the scrapers do and reports its outcome.
func (s *simulatedTarget) crawl(at int64, limit, seedLimit int) model.TargetResult {
	window := int64(168 * 3600)
	if s.Kind == model.TargetKindSeed && s.lastSuccess > 0 {
		window = min(window, max(24*3600, at-s.lastSuccess+7*3600))
	}
	posts := s.published(at-window, at)
	if len(posts) > limit {
		posts = posts[len(posts)-limit:]
	}
	recent := 0
	for _, post := range posts {
		if _, known := s.collected[post]; !known {
			s.collected[post] = at
		}
		if post >= at-24*3600 {
			recent++
		}
	}
	s.lastSuccess = at
	result := model.TargetResult{Kind: s.Kind, Key: s.Key, State: model.TargetCompleted, ItemCount: int64(len(posts)), PostsPerDay: float64(recent)}
	if len(posts) > 0 {
		latest := time.Unix(posts[len(posts)-1], 0).UTC()
		result.LatestPublishedAt = &latest
		if len(posts) >= seedLimit && recent >= 5 && recent == len(posts) {
			result.PostsPerDay = float64(recent) * 24 * 3600 / float64(max(3600, at-posts[0]))
		}
	}
	return result
}

// TestSimulateQueue prints requests, posts and delays per source.
//
// Environment: QUEUE_SIM_DATA (simulation.json), QUEUE_SIM_PAGES (search pages per keyword: 2 before, 1
// after), QUEUE_SIM_KEYWORDS (multiplies YouTube keywords), QUEUE_SIM_MANUAL (starts with a manual run),
// QUEUE_SIM_SOURCE (one source only), QUEUE_SIM_LIMIT (posts visible per crawl).
func TestSimulateQueue(t *testing.T) {
	raw, err := os.ReadFile(os.Getenv("QUEUE_SIM_DATA"))
	if err != nil {
		t.Skip("QUEUE_SIM_DATA is not set")
	}
	pages, _ := strconv.Atoi(os.Getenv("QUEUE_SIM_PAGES"))
	multiple, _ := strconv.Atoi(os.Getenv("QUEUE_SIM_KEYWORDS"))
	for _, source := range []model.Source{model.SourceYouTube, model.SourceTikTok, model.SourceThreads, model.SourceFacebook} {
		if only := os.Getenv("QUEUE_SIM_SOURCE"); only != "" && only != string(source) {
			continue
		}
		var data map[model.Source]*simulatedSource
		if err := json.Unmarshal(raw, &data); err != nil {
			t.Fatal(err)
		}
		if source == model.SourceYouTube {
			for _, target := range slices.Clone(data[source].Targets) {
				for index := 1; index < multiple && target.Kind == model.TargetKindKeyword; index++ {
					copied := *target
					copied.Key, copied.State = fmt.Sprint(target.Key, " ", index), nil
					data[source].Targets = append(data[source].Targets, &copied)
				}
			}
		}
		if limit, err := strconv.Atoi(os.Getenv("QUEUE_SIM_LIMIT")); err == nil {
			data[source].Limit = limit
		}
		simulate(t, source, data[source], pages, os.Getenv("QUEUE_SIM_MANUAL") != "")
	}
}

// simulate runs one source alone for simulationDays, minute by minute.
func simulate(t *testing.T, source model.Source, data *simulatedSource, pages int, manual bool) {
	queue, store := newQueue(t)
	targets := map[string]*simulatedTarget{}
	for _, target := range data.Targets {
		target.collected = map[int64]int64{}
		id := model.CrawlStateID(source, target.Kind, target.Key)
		targets[id] = target
		created := time.Unix(target.CreatedAt, 0).UTC()
		if target.Kind == model.TargetKindSeed {
			store.seeds[source] = append(store.seeds[source], model.SeedChannel{TargetKey: target.Key, CreatedAt: created})
		} else {
			store.keywords[source] = append(store.keywords[source], model.ScraperKeyword{Source: source, Query: target.Key, CreatedAt: created})
		}
		if len(target.State) > 4 {
			var state model.CrawlState
			if err := bson.UnmarshalExtJSON(target.State, false, &state); err != nil {
				t.Fatal(err)
			}
			if state.LastSuccessAt != nil {
				target.lastSuccess = state.LastSuccessAt.Unix()
			}
			store.states[id] = state
		}
	}
	zone, err := time.LoadLocation("America/Los_Angeles")
	if err != nil {
		t.Fatal(err)
	}
	seedLimit, keywordLimit := data.Limit, data.Limit
	if source == model.SourceYouTube {
		keywordLimit = 50 * pages
	}
	collect := func(run *model.ScraperRun, at time.Time) {
		for _, target := range run.Input.Targets {
			run.TargetResults = append(run.TargetResults, targets[model.CrawlStateID(source, target.Kind, target.Key())].crawl(at.Unix(), seedLimit, seedLimit))
		}
		run.Status, run.FinishedAt, run.StartedAt = model.RunCompleted, &at, &at
	}
	if manual {
		run := model.ScraperRun{ID: "manual", Source: source}
		for _, target := range data.Targets {
			run.Input.Targets = append(run.Input.Targets, model.PollTarget{Kind: target.Kind, TargetKey: target.Key, Query: target.Key})
		}
		collect(&run, simulationStart)
		store.finished = append(store.finished, run)
	}
	var seedCrawls, keywordCrawls, searches, refused, failedRuns, batches, peakDue, blockedMinutes int
	perDay, perHour, answered := map[string]int{}, map[int]int{}, map[string]int{}
	var finishAt time.Time
	end := simulationStart.Add(simulationDays * 24 * time.Hour)
	counted := simulationStart.Add(countedDays * 24 * time.Hour)
	for now := simulationStart; now.Before(end); now = now.Add(time.Minute) {
		queue.now = func() time.Time { return now }
		if len(store.active) > 0 && !now.Before(finishAt) {
			run, day := store.active[0], now.In(zone).Format(time.DateOnly)
			store.active = nil
			finished, completed, stopped := now, 0, false
			for _, target := range slices.Backward(run.Input.Targets) { // Seeds first, as the YouTube scraper does.
				simulated := targets[model.CrawlStateID(source, target.Kind, target.Key())]
				result := model.TargetResult{Kind: target.Kind, Key: target.Key(), State: model.TargetNotAttempted}
				limit := seedLimit
				if target.Kind == model.TargetKindKeyword {
					limit = keywordLimit
				}
				switch {
				case stopped:
				case source == model.SourceYouTube && target.Kind == model.TargetKindKeyword && answered[day] >= platformQuota:
					code := "RATE_LIMITED"
					result.State, result.ErrorCode, stopped = model.TargetFailed, &code, true
					if now.Before(counted) {
						refused++
					}
				default:
					result = simulated.crawl(now.Unix(), limit, seedLimit)
					completed++
					if target.Kind == model.TargetKindSeed && now.Before(counted) {
						seedCrawls++
						perHour[int(now.Sub(simulationStart)/time.Hour)]++
					}
					if target.Kind == model.TargetKindKeyword {
						used := min(pages, 1+int(result.ItemCount)/50)
						answered[day] += used
						if now.Before(counted) {
							keywordCrawls++
							searches += used
							perDay[day] += used
						}
					}
				}
				run.TargetResults = append(run.TargetResults, result)
			}
			run.Status, run.FinishedAt = model.RunCompleted, &finished
			if completed == 0 {
				run.Status = model.RunFailed
				if now.Before(counted) {
					failedRuns++
				}
			}
			store.finished = append(store.finished, run)
			if len(store.finished) > 400 {
				store.finished = store.finished[len(store.finished)-300:]
			}
		}
		before := len(store.batches)
		tick(t, queue)
		if len(store.batches) > before {
			run := store.batches[before]
			if now.Before(counted) {
				batches++
			}
			finishAt = now.Add(time.Duration(float64(len(run.Input.Targets))*data.SecondsPerTarget) * time.Second)
		}
		due := 0
		for id, state := range store.states {
			if targets[id] != nil && state.Kind == model.TargetKindSeed && !state.NextDueAt.After(now) {
				due++
			}
		}
		peakDue = max(peakDue, due)
		if pause := store.sources[source].PausedUntil; pause != nil && pause.After(now) && due > 0 && now.Before(counted) {
			blockedMinutes++
		}
	}
	fmt.Printf("%s: per day seeds=%.0f keywords=%.1f searches=%.1f busiest=%d refused=%.1f batches=%.0f | failed runs=%d, minutes seeds waited for a pause=%d, peak due seeds=%d, busiest hour=%d\n",
		source, float64(seedCrawls)/countedDays, float64(keywordCrawls)/countedDays, float64(searches)/countedDays, most(perDay), float64(refused)/countedDays,
		float64(batches)/countedDays, failedRuns, blockedMinutes, peakDue, most(perHour))
	for _, kind := range []string{model.TargetKindSeed, model.TargetKindKeyword} {
		published, collected := 0, 0
		var delays []float64
		for _, target := range targets {
			if target.Kind != kind {
				continue
			}
			for _, post := range target.published(simulationStart.Unix(), counted.Unix()) {
				published++
				if at, ok := target.collected[post]; ok {
					collected++
					delays = append(delays, float64(at-post)/3600)
				}
			}
		}
		if len(delays) == 0 {
			continue
		}
		slices.Sort(delays)
		fmt.Printf("  %s posts: published=%d collected=%d (%.1f%%), hours until collected: median=%.1f p90=%.1f max=%.1f\n", kind, published, collected,
			100*float64(collected)/float64(published), delays[len(delays)/2], delays[len(delays)*9/10], delays[len(delays)-1])
	}
	intervals := map[int]int{}
	for id, state := range store.states {
		if targets[id] != nil && state.Kind == model.TargetKindSeed {
			intervals[state.IntervalHours]++
		}
	}
	fmt.Print("  seed intervals at the end:")
	for _, hours := range slices.Sorted(maps.Keys(intervals)) {
		fmt.Printf(" %dh=%d", hours, intervals[hours])
	}
	fmt.Println()
}

// most returns the largest count, or zero.
func most[K comparable](counts map[K]int) int {
	largest := 0
	for _, count := range counts {
		largest = max(largest, count)
	}
	return largest
}
