package service

import (
	"context"
	"encoding/json"
	"errors"
	"reflect"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// fakeSources returns fixed crawl times.
type fakeSources struct {
	times map[string]time.Time
	err   error
}

func (f fakeSources) LastSuccess(context.Context) (map[string]time.Time, error) {
	return f.times, f.err
}

// fakeDetails records pins and expiry checks.
type fakeDetails struct {
	pinned map[string]bool
	before time.Time
	err    error
}

func (f *fakeDetails) SetPinned(_ context.Context, id string, pinned bool) (model.PipelineRun, error) {
	f.pinned[id] = pinned
	return model.PipelineRun{ID: id, Pinned: pinned}, f.err
}

func (f *fakeDetails) ExpireDetails(_ context.Context, before, _ time.Time, _ int64) ([]string, error) {
	f.before = before
	return []string{"old"}, f.err
}

// TestIngestPassesSealedCrawlTimes sends the crawl times read at seal time to both trend steps, not newer ones.
func TestIngestPassesSealedCrawlTimes(t *testing.T) {
	h := newHarnessWith(t, processingParameters())
	news := h.now.Add(-2 * time.Hour)
	h.service.options.Sources = fakeSources{times: map[string]time.Time{"news": news}}
	run := h.create(model.KindIngest, nil)
	want := map[string]string{"news": "2026-11-12T06:00:00Z"}
	var seal model.JobInput
	if err := json.Unmarshal(h.worker.last().Input, &seal); err != nil || !reflect.DeepEqual(seal.SourceLastSuccess, want) {
		t.Fatalf("seal input = %+v %v", seal, err)
	}
	evaluated := "2026-11-12T08:00:00Z"
	h.worker.set(h.worker.last().JobID, model.JobCompleted, &model.JobResult{Counts: map[string]int64{}, PreprocessingVersion: "v1",
		Output: model.JobOutput{Offsets: sealedOffsets, EvaluatedAt: &evaluated, SourceLastSuccess: map[string]time.Time{"news": news}}}, nil)
	h.tick(run.ID)
	h.service.options.Sources = fakeSources{times: map[string]time.Time{"news": h.now}}
	finished, inputs := h.drive(run.ID)
	if finished.Status != model.RunCompleted || !finished.Sealed.SourceLastSuccess["news"].Equal(news) {
		t.Fatalf("run = %+v", finished.Sealed)
	}
	for step, input := range inputs {
		trendStep := step == model.StepDetectTrends || step == model.StepUpdateTrends
		if trendStep && !reflect.DeepEqual(input.SourceLastSuccess, want) || !trendStep && input.SourceLastSuccess != nil {
			t.Fatalf("%s crawl times = %v", step, input.SourceLastSuccess)
		}
	}
	if store := inputs[model.StepStoreObservations]; store.Parameters == nil || store.Parameters.ClusterWindowHours != 168 {
		t.Fatalf("STORE_OBSERVATIONS needs the analysis window: %+v", store)
	}
	if build := inputs[model.StepBuildDocuments]; build.Parameters == nil || build.Parameters.Documents.ChannelHistoryPosts != 500 || build.Offsets == nil {
		t.Fatalf("BUILD_DOCUMENTS needs the document rules: %+v", build)
	}
}

// TestEvaluationsOfThePastIgnoreCrawlTimes treats every source as alive, because today's crawls say nothing about T.
func TestEvaluationsOfThePastIgnoreCrawlTimes(t *testing.T) {
	h := newHarnessWith(t, processingParameters())
	h.service.options.Sources = fakeSources{err: errors.New("must not be read")}
	at := h.now.Add(-48 * time.Hour)
	run, _, err := h.service.CreateRun(context.Background(), key(), model.KindEvaluate, nil, &at)
	if err != nil {
		t.Fatal(err)
	}
	finished, inputs := h.drive(run.ID)
	if finished.Status != model.RunCompleted || finished.Sealed.SourceLastSuccess != nil {
		t.Fatalf("run = %+v", finished)
	}
	for step, input := range inputs {
		if input.SourceLastSuccess != nil {
			t.Fatalf("%s crawl times = %v", step, input.SourceLastSuccess)
		}
	}
}

// TestStoreObservationsUsesDefaultsWithoutProcessing keeps the age limit when the Processing stage is off.
func TestStoreObservationsUsesDefaultsWithoutProcessing(t *testing.T) {
	h := newHarness(t)
	run := h.create(model.KindIngest, nil)
	h.worker.complete(sealedOffsets)
	h.tick(run.ID)
	var input model.JobInput
	if err := json.Unmarshal(h.worker.last().Input, &input); err != nil || input.Parameters == nil || input.Parameters.ClusterWindowHours != 168 {
		t.Fatalf("input = %+v %v", input, err)
	}
}

// TestPinRun validates the identifier and reports a store that was not configured.
func TestPinRun(t *testing.T) {
	h := newHarness(t)
	ctx := context.Background()
	if _, err := h.service.PinRun(ctx, key(), true); err == nil {
		t.Fatal("expected an error without a store")
	}
	details := &fakeDetails{pinned: map[string]bool{}}
	h.service.options.Details = details
	if _, err := h.service.PinRun(ctx, "not-a-uuid", true); !errors.Is(err, model.ErrInvalidID) {
		t.Fatalf("invalid id: %v", err)
	}
	id := key()
	if run, err := h.service.PinRun(ctx, id, true); err != nil || !run.Pinned || !details.pinned[id] {
		t.Fatalf("pin: %+v %v", run, err)
	}
	details.err = model.ErrRunDetailsExpired
	if _, err := h.service.PinRun(ctx, id, true); !errors.Is(err, model.ErrRunDetailsExpired) {
		t.Fatalf("expired: %v", err)
	}
}

// TestExpireDetailsUsesSevenDays asks for runs finished more than seven days ago and survives a failing store.
func TestExpireDetailsUsesSevenDays(t *testing.T) {
	h := newHarness(t)
	details := &fakeDetails{pinned: map[string]bool{}}
	h.service.options.Details = details
	h.service.expireDetails(context.Background())
	if want := h.now.Add(-7 * 24 * time.Hour); !details.before.Equal(want) {
		t.Fatalf("before = %s, want %s", details.before, want)
	}
	details.err = model.ErrDatabaseUnavailable
	h.service.expireDetails(context.Background())
}
