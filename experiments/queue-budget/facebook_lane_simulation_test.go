package service

import (
	"encoding/json"
	"fmt"
	"os"
	"slices"
	"strconv"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"go.mongodb.org/mongo-driver/v2/bson"
)

// Measured on the local stack: a logged-out Facebook target takes 17 seconds, and a Threads poll 406 seconds
// for its feed plus 7.5 seconds per target (experiments/threads-crawl-time explains the feed).
var laneSeconds = map[model.Source][2]float64{model.SourceFacebook: {0, 17}, model.SourceThreads: {406, 7.5}}

// TestSimulateFacebookLane replays Facebook and Threads in their shared browser lane.
//
// Logged out, a Facebook visit shows the newest 9 posts of two thirds of the seeds and 6 of the others, as
// counted in the first 70 live visits. Needs queue_simulation_test.go next to it.
//
// Environment: QUEUE_SIM_DATA (simulation.json), QUEUE_SIM_SEEDS (multiplies the Facebook seeds).
func TestSimulateFacebookLane(t *testing.T) {
	raw, err := os.ReadFile(os.Getenv("QUEUE_SIM_DATA"))
	if err != nil {
		t.Skip("QUEUE_SIM_DATA is not set")
	}
	multiple, _ := strconv.Atoi(os.Getenv("QUEUE_SIM_SEEDS"))
	var data map[model.Source]*simulatedSource
	if err := json.Unmarshal(raw, &data); err != nil {
		t.Fatal(err)
	}
	lane := []model.Source{model.SourceFacebook, model.SourceThreads}
	queue, store := newQueue(t)
	targets, visible := map[string]*simulatedTarget{}, map[string]int{}
	for _, source := range lane {
		for _, target := range slices.Clone(data[source].Targets) {
			for index := 1; index < multiple && source == model.SourceFacebook && target.Kind == model.TargetKindSeed; index++ {
				copied := *target
				copied.Key, copied.State = fmt.Sprint(target.Key, " ", index), nil
				data[source].Targets = append(data[source].Targets, &copied)
			}
		}
		for index, target := range data[source].Targets {
			target.collected = map[int64]int64{}
			id := model.CrawlStateID(source, target.Kind, target.Key)
			targets[id], visible[id] = target, 50
			if source == model.SourceFacebook {
				visible[id] = 9 - 3*min(1, index%3/2)
			}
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
				store.states[id] = state
			}
		}
	}
	end, counted := simulationStart.Add(simulationDays*24*time.Hour), simulationStart.Add(countedDays*24*time.Hour)
	crawls, batches, busy := map[model.Source]map[string]int{}, map[model.Source]int{}, map[model.Source]time.Duration{}
	perDay := map[int]int{}
	for _, source := range lane {
		crawls[source] = map[string]int{}
	}
	var finishAt time.Time
	for now := simulationStart; now.Before(end); now = now.Add(time.Minute) {
		queue.now = func() time.Time { return now }
		if len(store.active) > 0 && !now.Before(finishAt) {
			run, finished := store.active[0], now
			store.active = nil
			for _, item := range run.Input.Targets {
				id := model.CrawlStateID(run.Source, item.Kind, item.Key())
				target, enough := targets[id], 50
				if run.Source == model.SourceFacebook {
					// Logged out the scraper keeps every visible post and estimates the rate from five posts on.
					target.lastSuccess, enough = 0, 5
				}
				run.TargetResults = append(run.TargetResults, target.crawl(now.Unix(), visible[id], enough))
				if now.Before(counted) {
					crawls[run.Source][item.Kind]++
					if run.Source == model.SourceFacebook {
						perDay[int(now.Sub(simulationStart)/(24*time.Hour))]++
					}
				}
			}
			run.Status, run.FinishedAt = model.RunCompleted, &finished
			store.finished = append(store.finished, run)
			if len(store.finished) > 200 {
				store.finished = store.finished[len(store.finished)-100:]
			}
		}
		before := len(store.batches)
		tick(t, queue)
		if len(store.batches) > before {
			run := store.batches[before]
			cost := laneSeconds[run.Source]
			duration := time.Duration((cost[0] + cost[1]*float64(len(run.Input.Targets))) * float64(time.Second))
			finishAt = now.Add(duration)
			if now.Before(counted) {
				batches[run.Source]++
				busy[run.Source] += duration
			}
		}
	}
	for _, source := range lane {
		published, delays := 0, []float64{}
		for id, target := range targets {
			if target.Kind != model.TargetKindSeed || id != model.CrawlStateID(source, target.Kind, target.Key) {
				continue
			}
			for _, post := range target.published(simulationStart.Unix(), counted.Unix()) {
				published++
				if at, ok := target.collected[post]; ok {
					delays = append(delays, float64(at-post)/3600)
				}
			}
		}
		slices.Sort(delays)
		fmt.Printf("%s: per day seeds=%.0f keywords=%.0f batches=%.0f lane hours=%.1f | seed posts published=%d missed=%.1f%%, hours until collected: median=%.1f p90=%.1f max=%.1f\n", source,
			float64(crawls[source][model.TargetKindSeed])/countedDays, float64(crawls[source][model.TargetKindKeyword])/countedDays, float64(batches[source])/countedDays,
			busy[source].Hours()/countedDays, published, 100*(1-float64(len(delays))/float64(published)), delays[len(delays)/2], delays[len(delays)*9/10], delays[len(delays)-1])
	}
	fmt.Printf("  busiest Facebook day=%d targets\n", most(perDay))
}
