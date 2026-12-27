package service

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"reflect"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

const runCommandID = "019a0000-0000-7000-8000-000000000001"
const runPollID = "019a0000-0000-7000-8000-000000000002"

// memoryRunRepository records durable commands for isolated service tests.
type memoryRunRepository struct {
	run     model.ScraperRun
	err     error
	saveErr error
}

// FindByID returns the single stored fixture or a stable not-found error.
func (r *memoryRunRepository) FindByID(_ context.Context, id string) (model.ScraperRun, error) {
	if r.err != nil {
		return model.ScraperRun{}, r.err
	}
	if r.run.ID != id || id == "" {
		return model.ScraperRun{}, model.ErrScraperRunNotFound
	}
	return r.run, nil
}

// FindByCommandID returns the original command result independently of its status.
func (r *memoryRunRepository) FindByCommandID(_ context.Context, id string) (model.ScraperRun, error) {
	if r.err != nil {
		return model.ScraperRun{}, r.err
	}
	if r.run.CommandID != id {
		return model.ScraperRun{}, model.ErrScraperRunNotFound
	}
	return r.run, nil
}

// Create captures the immutable input before the client is called.
func (r *memoryRunRepository) Create(_ context.Context, run model.ScraperRun) (model.ScraperRun, bool, error) {
	r.run = run
	return run, true, r.err
}

// SaveProgress captures updated lifecycle metadata or the configured failure.
func (r *memoryRunRepository) SaveProgress(_ context.Context, run model.ScraperRun) (model.ScraperRun, error) {
	if r.saveErr != nil {
		return run, r.saveErr
	}
	r.run = run
	return run, nil
}

// ListActive returns only a queued or running fixture.
func (r *memoryRunRepository) ListActive(context.Context) ([]model.ScraperRun, error) {
	if r.run.Status.IsActive() {
		return []model.ScraperRun{r.run}, r.err
	}
	return nil, r.err
}

// List returns the fixture as a one-element history page.
func (r *memoryRunRepository) ListDays(context.Context, model.RunListOptions) (model.RunDayPage, error) {
	return model.RunDayPage{}, nil
}
func (r *memoryRunRepository) List(context.Context, model.RunListOptions) (model.RunPage, error) {
	return model.RunPage{Items: []model.ScraperRun{r.run}, TotalItems: 1}, r.err
}

// activeSeeds supplies all seeds returned by the target reader.
type activeSeeds struct {
	items []model.SeedChannel
	err   error
}

// FindActive returns the configured seed set without API paging.
func (r *activeSeeds) FindActive(context.Context, model.Source) ([]model.SeedChannel, error) {
	return r.items, r.err
}

// activeKeywords supplies keywords and tracks whether News tried to read them.
type activeKeywords struct {
	items []model.ScraperKeyword
	calls int
	err   error
}

// FindActive records a keyword lookup and returns its configured result.
func (r *activeKeywords) FindActive(context.Context, model.Source) ([]model.ScraperKeyword, error) {
	r.calls++
	return r.items, r.err
}

// fakePollClient captures retries and simulates private status responses.
type fakePollClient struct {
	repo         *memoryRunRepository
	inputs       []model.PollInput
	commands     []string
	submitErrors []error
	getError     error
	snapshot     model.PollSnapshot
}

// Submit verifies persistence order and returns a configured acceptance/failure.
func (c *fakePollClient) Submit(_ context.Context, source model.Source, command string, input model.PollInput) (model.PollSnapshot, error) {
	if c.repo.run.CommandID != command {
		return model.PollSnapshot{}, errors.New("command was not persisted")
	}
	c.inputs = append(c.inputs, input)
	c.commands = append(c.commands, command)
	index := len(c.inputs) - 1
	if index < len(c.submitErrors) && c.submitErrors[index] != nil {
		return model.PollSnapshot{}, c.submitErrors[index]
	}
	return model.PollSnapshot{PollID: runPollID, CommandID: command, Source: source, State: model.RunQueued, AcceptedAt: time.Now().UTC()}, nil
}

// Get returns the configured poll progress or simulated connection failure.
func (c *fakePollClient) Get(context.Context, model.Source, string) (model.PollSnapshot, error) {
	return c.snapshot, c.getError
}

// runHarness wires isolated service dependencies and an enabled source fixture.
func runHarness(t *testing.T) (*RunService, *memoryRunRepository, *fakePollClient, *fakeConfigRepository, *activeSeeds, *activeKeywords) {
	t.Helper()
	repo := &memoryRunRepository{}
	client := &fakePollClient{repo: repo}
	config := &fakeConfigRepository{config: model.ScraperConfig{IsEnabled: true, Revision: 3}}
	seeds := &activeSeeds{items: []model.SeedChannel{{TargetKey: "example", DisplayName: "Example"}}}
	keywords := &activeKeywords{items: []model.ScraperKeyword{{Query: "trend"}}}
	service, err := NewRunService(RunDependencies{Runs: repo, Configs: config, Seeds: seeds, Keywords: keywords, Client: client, Logger: slog.New(slog.NewTextHandler(io.Discard, nil))}, RunOptions{PollInterval: time.Millisecond, UnavailableTimeout: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	return service, repo, client, config, seeds, keywords
}

// TestRunCreationAndReplay checks all active inputs, immutable replay, and ownership.
func TestRunCreationAndReplay(t *testing.T) {
	s, repo, client, cfg, seeds, _ := runHarness(t)
	seeds.items = make([]model.SeedChannel, 125)
	for index := range seeds.items {
		seeds.items[index] = model.SeedChannel{TargetKey: "example", DisplayName: "Example"}
	}
	run, created, err := s.CreateManual(context.Background(), model.SourceThreads, runCommandID, model.RunTargetsAll)
	if err != nil || !created || run.ConfigRevision != 3 || len(run.Input.Targets) != 126 || run.Counts.TargetsRequested != 126 || run.ScraperPollID == nil {
		t.Fatalf("create: %#v %v", run, err)
	}
	cfg.config.IsEnabled = false
	seeds.items = nil
	replayed, created, err := s.CreateManual(context.Background(), model.SourceThreads, runCommandID, model.RunTargetsAll)
	if err != nil || created || replayed.ID != run.ID || len(client.inputs) != 1 || cfg.findCalls != 1 {
		t.Fatalf("replay resampled input: %#v %v", replayed, err)
	}
	if _, _, err := s.CreateManual(context.Background(), model.SourceTikTok, runCommandID, model.RunTargetsAll); !errors.Is(err, model.ErrIdempotencyKeyReused) {
		t.Fatal(err)
	}
	if repo.run.CommandID != runCommandID {
		t.Fatal("command changed")
	}
}

// TestRunValidationAndDependencies rejects invalid commands before dispatch.
func TestRunValidationAndDependencies(t *testing.T) {
	if _, err := NewRunService(RunDependencies{}, RunOptions{}); err == nil {
		t.Fatal("accepted missing dependencies")
	}
	for _, test := range []struct {
		name    string
		prepare func(*fakeConfigRepository, *activeSeeds, *activeKeywords)
		source  model.Source
		command string
		want    error
	}{
		{"source", nil, "unknown", runCommandID, model.ErrScraperNotFound},
		{"key", nil, model.SourceThreads, "invalid", model.ErrInvalidCommandID},
		{"disabled", func(c *fakeConfigRepository, _ *activeSeeds, _ *activeKeywords) { c.config.IsEnabled = false }, model.SourceThreads, runCommandID, model.ErrScraperDisabled},
		{"empty", func(_ *fakeConfigRepository, s *activeSeeds, k *activeKeywords) { s.items = nil; k.items = nil }, model.SourceThreads, runCommandID, model.ErrNoActiveTargets},
		{"config unavailable", func(c *fakeConfigRepository, _ *activeSeeds, _ *activeKeywords) { c.err = model.ErrDatabaseUnavailable }, model.SourceThreads, runCommandID, model.ErrDatabaseUnavailable},
		{"seeds unavailable", func(_ *fakeConfigRepository, s *activeSeeds, _ *activeKeywords) { s.err = model.ErrDatabaseUnavailable }, model.SourceThreads, runCommandID, model.ErrDatabaseUnavailable},
		{"keywords unavailable", func(_ *fakeConfigRepository, _ *activeSeeds, k *activeKeywords) { k.err = model.ErrDatabaseUnavailable }, model.SourceThreads, runCommandID, model.ErrDatabaseUnavailable},
	} {
		t.Run(test.name, func(t *testing.T) {
			s, _, client, cfg, seeds, keywords := runHarness(t)
			if test.prepare != nil {
				test.prepare(cfg, seeds, keywords)
			}
			if _, _, err := s.CreateManual(context.Background(), test.source, test.command, model.RunTargetsAll); !errors.Is(err, test.want) || len(client.inputs) != 0 {
				t.Fatalf("validation: %v", err)
			}
		})
	}
	s, _, _, _, _, keywords := runHarness(t)
	if _, _, err := s.CreateManual(context.Background(), model.SourceNews, runCommandID, model.RunTargetsAll); err != nil || keywords.calls != 0 {
		t.Fatalf("News keyword selection: %v", err)
	}
}

// TestRunDispatchFailures distinguishes confirmed rejection and ambiguous outcomes.
func TestRunDispatchFailures(t *testing.T) {
	for _, test := range []struct {
		name     string
		failures []error
		status   model.RunStatus
		want     error
		calls    int
	}{
		{"retry accepted", []error{model.ErrScraperUnavailable}, model.RunQueued, nil, 2},
		{"ambiguous", []error{model.ErrScraperUnavailable, model.ErrScraperUnavailable}, model.RunUnknown, model.ErrScraperUnavailable, 2},
		{"busy", []error{&model.PollRejection{Code: "SCRAPER_BUSY"}}, model.RunFailed, model.ErrScraperRunAlreadyActive, 1},
		{"reused", []error{&model.PollRejection{Code: "COMMAND_ID_REUSED"}}, model.RunFailed, model.ErrIdempotencyKeyReused, 1},
		{"not ready", []error{&model.PollRejection{Code: "SCRAPER_NOT_READY"}}, model.RunFailed, model.ErrScraperUnavailable, 1},
	} {
		t.Run(test.name, func(t *testing.T) {
			s, repo, client, _, _, _ := runHarness(t)
			client.submitErrors = test.failures
			run, _, err := s.CreateManual(context.Background(), model.SourceThreads, runCommandID, model.RunTargetsAll)
			if !errors.Is(err, test.want) || run.Status != test.status || repo.run.Status != test.status || len(client.inputs) != test.calls {
				t.Fatalf("dispatch: %#v %v", run, err)
			}
			if test.calls == 2 && (!reflect.DeepEqual(client.inputs[0], client.inputs[1]) || client.commands[0] != client.commands[1]) {
				t.Fatal("retry changed command")
			}
		})
	}
	s, repo, client, _, _, _ := runHarness(t)
	client.submitErrors = []error{model.ErrScraperUnavailable, model.ErrScraperUnavailable}
	repo.saveErr = model.ErrDatabaseUnavailable
	if _, _, err := s.CreateManual(context.Background(), model.SourceThreads, runCommandID, model.RunTargetsAll); !errors.Is(err, model.ErrDatabaseUnavailable) {
		t.Fatal(err)
	}
}

// TestContactLossWaitsForFrozenPollBudget verifies that collection remains tracked
// through a temporary private API outage, then consumes the authoritative result.
func TestContactLossWaitsForFrozenPollBudget(t *testing.T) {
	s, repo, client, _, _, _ := runHarness(t)
	run, _, err := s.CreateManual(context.Background(), model.SourceNews, runCommandID, model.RunTargetsAll)
	if err != nil {
		t.Fatal(err)
	}
	seconds := 3600.0
	run.Input.Options = &model.RuntimeOverrides{PollTimeoutSeconds: &seconds}
	repo.run = run
	s.now = func() time.Time { return run.RequestedAt.Add(5 * time.Minute) }
	client.getError = model.ErrScraperUnavailable
	found, err := s.GetRun(context.Background(), run.ID)
	if err != nil || !found.Status.IsActive() || found.FinishedAt != nil {
		t.Fatalf("unreachable poll must remain tracked: %#v %v", found, err)
	}
	now := s.now()
	client.getError = nil
	client.snapshot = model.PollSnapshot{PollID: runPollID, CommandID: runCommandID, Source: model.SourceNews,
		State: model.RunCompleted, AcceptedAt: run.RequestedAt, FinishedAt: &now,
		Result: &model.PollResult{HealthStatus: "HEALTHY", RunCounts: model.RunCounts{TargetsRequested: 1, ItemsPublished: 2811}}}
	found, err = s.GetRun(context.Background(), run.ID)
	if err != nil || found.Status != model.RunCompleted || found.Counts.ItemsPublished != 2811 {
		t.Fatalf("confirmed completion was lost: %#v %v", found, err)
	}
}

// TestContactExpiryBounds covers valid, legacy, and invalid frozen timeout values.
func TestContactExpiryBounds(t *testing.T) {
	for _, test := range []struct {
		name    string
		seconds float64
		elapsed time.Duration
		want    bool
	}{
		{"collecting", 3600, 5 * time.Minute, false},
		{"grace", 3600, time.Hour, false},
		{"exhausted", 3600, time.Hour + time.Minute, true},
		{"invalid", -1, 2 * time.Minute, true},
		{"oversized", 1e30, 2 * time.Minute, true},
	} {
		t.Run(test.name, func(t *testing.T) {
			s, _, _, _, _, _ := runHarness(t)
			now := time.Now().UTC()
			run := model.ScraperRun{RequestedAt: now, UpdatedAt: now,
				Input: model.PollInput{Options: &model.RuntimeOverrides{PollTimeoutSeconds: &test.seconds}}}
			s.now = func() time.Time { return now.Add(test.elapsed) }
			if got := s.contactExpired(run); got != test.want {
				t.Fatalf("contactExpired = %v, want %v", got, test.want)
			}
		})
	}
}

// TestRunProgress checks temporary outages, lost snapshots, and terminal health.
func TestRunProgress(t *testing.T) {
	for _, test := range []struct {
		name    string
		failure error
		expired bool
		status  model.RunStatus
	}{
		{"transient", model.ErrScraperUnavailable, false, model.RunQueued},
		{"expired", model.ErrScraperUnavailable, true, model.RunUnknown},
		{"lost poll", model.ErrPollNotFound, false, model.RunUnknown},
		{"completion", nil, false, model.RunCompleted},
	} {
		t.Run(test.name, func(t *testing.T) {
			s, repo, client, _, _, _ := runHarness(t)
			run, _, err := s.CreateManual(context.Background(), model.SourceNews, runCommandID, model.RunTargetsAll)
			if err != nil {
				t.Fatal(err)
			}
			now := time.Now().UTC()
			if test.expired {
				s.now = func() time.Time { return now.Add(2 * time.Minute) }
			}
			client.getError = test.failure
			client.snapshot = model.PollSnapshot{PollID: runPollID, CommandID: runCommandID, Source: model.SourceNews, State: model.RunCompleted, AcceptedAt: now, FinishedAt: &now, Result: &model.PollResult{HealthStatus: "DEGRADED", RunCounts: model.RunCounts{TargetsRequested: 1, TargetsFailed: 1}}}
			found, err := s.GetRun(context.Background(), run.ID)
			if err != nil || found.Status != test.status || repo.run.Status != test.status {
				t.Fatalf("progress: %#v %v", found, err)
			}
			if test.failure == nil && (found.HealthStatus == nil || *found.HealthStatus != "DEGRADED") {
				t.Fatal("health confused with execution status")
			}
		})
	}
	s, _, _, _, _, _ := runHarness(t)
	if _, err := s.GetRun(context.Background(), "invalid"); !errors.Is(err, model.ErrInvalidRunID) {
		t.Fatal(err)
	}
	if _, err := s.GetRun(context.Background(), runCommandID); !errors.Is(err, model.ErrScraperRunNotFound) {
		t.Fatal(err)
	}
	if _, err := s.ListRuns(context.Background(), model.RunListOptions{}); err == nil {
		t.Fatal("accepted invalid page")
	}
}

// TestRunTrackerRestartRecovery resumes a persisted queued command on startup.
func TestRunTrackerRestartRecovery(t *testing.T) {
	s, repo, client, _, _, _ := runHarness(t)
	repo.run = model.ScraperRun{ID: runPollID, CommandID: runCommandID, Source: model.SourceNews, Status: model.RunQueued, Input: model.PollInput{Targets: []model.PollTarget{{Kind: "SEED", TargetKey: "example"}}}, Revision: 1}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	s.Run(ctx)
	if len(client.inputs) != 0 {
		t.Fatal("canceled tracker dispatched")
	}
	// A recovered command uses the stored snapshot directly, without target readers.
	if _, err := s.reconcile(context.Background(), repo.run); err != nil || len(client.inputs) != 1 {
		t.Fatalf("recovery: %v", err)
	}
}

// TestRunMismatchedSnapshotExpires prevents wrong-command responses keeping a run active.
func TestRunMismatchedSnapshotExpires(t *testing.T) {
	s, _, client, _, _, _ := runHarness(t)
	run, _, err := s.CreateManual(context.Background(), model.SourceNews, runCommandID, model.RunTargetsAll)
	if err != nil {
		t.Fatal(err)
	}
	client.snapshot = model.PollSnapshot{PollID: runPollID, CommandID: runPollID, Source: model.SourceNews, State: model.RunRunning}
	s.now = func() time.Time { return run.UpdatedAt.Add(2 * time.Minute) }
	found, err := s.GetRun(context.Background(), run.ID)
	if err != nil || found.Status != model.RunUnknown {
		t.Fatalf("mismatched response never expired: %#v %v", found, err)
	}
}

// TestRunRecoveryRejectionReturnsMetadata keeps detail reads independent of dispatch errors.
func TestRunRecoveryRejectionReturnsMetadata(t *testing.T) {
	s, repo, client, _, _, _ := runHarness(t)
	repo.run = model.ScraperRun{ID: runPollID, CommandID: runCommandID, Source: model.SourceNews, Status: model.RunQueued, Revision: 1}
	client.submitErrors = []error{&model.PollRejection{Code: "SCRAPER_BUSY"}}
	found, err := s.GetRun(context.Background(), repo.run.ID)
	if err != nil || found.Status != model.RunFailed {
		t.Fatalf("detail lost durable rejection: %#v %v", found, err)
	}
}

// TestSnapshotMatchesRun checks frozen target totals and private poll ownership.
func TestSnapshotMatchesRun(t *testing.T) {
	run := model.ScraperRun{CommandID: runCommandID, Source: model.SourceNews, ScraperPollID: new(runPollID), Input: model.PollInput{Targets: []model.PollTarget{{Kind: "SEED"}}}}
	snapshot := model.PollSnapshot{PollID: runPollID, CommandID: runCommandID, Source: model.SourceNews, Result: &model.PollResult{RunCounts: model.RunCounts{TargetsRequested: 1}}}
	if !snapshotMatchesRun(run, snapshot) {
		t.Fatal("matching snapshot rejected")
	}
	snapshot.Result.TargetsRequested = 2
	if snapshotMatchesRun(run, snapshot) {
		t.Fatal("wrong target total accepted")
	}
	snapshot.Result = nil
	snapshot.PollID = runCommandID
	if snapshotMatchesRun(run, snapshot) {
		t.Fatal("another poll accepted")
	}
}

// TestRunTargetScopes freezes only the requested group and binds replay to its scope.
func TestRunTargetScopes(t *testing.T) {
	for _, scope := range []model.RunTargetScope{model.RunTargetsAll, model.RunTargetsSeeds, model.RunTargetsKeywords} {
		t.Run(string(scope), func(t *testing.T) {
			s, _, client, cfg, seeds, keywords := runHarness(t)
			if scope == model.RunTargetsKeywords {
				seeds.err = model.ErrDatabaseUnavailable
			}
			if scope == model.RunTargetsSeeds {
				keywords.err = model.ErrDatabaseUnavailable
			}
			run, created, err := s.CreateManual(context.Background(), model.SourceThreads, runCommandID, scope)
			if err != nil || !created || run.TargetScope != scope {
				t.Fatalf("scoped creation: %#v %v", run, err)
			}
			want := 1
			if scope == model.RunTargetsAll {
				want = 2
			}
			if len(run.Input.Targets) != want || run.Counts.TargetsRequested != int64(want) {
				t.Fatalf("wrong selected targets: %#v", run.Input.Targets)
			}
			for _, target := range run.Input.Targets {
				if scope == model.RunTargetsSeeds && target.Kind != "SEED" || scope == model.RunTargetsKeywords && target.Kind != "KEYWORD" {
					t.Fatalf("unselected target dispatched: %#v", target)
				}
			}
			cfg.config.IsEnabled = false
			seeds.items, keywords.items = nil, nil
			replay, created, err := s.CreateManual(context.Background(), model.SourceThreads, runCommandID, scope)
			if err != nil || created || replay.ID != run.ID || len(client.inputs) != 1 {
				t.Fatalf("scope replay changed command: %#v %v", replay, err)
			}
			other := model.RunTargetsAll
			if scope == other {
				other = model.RunTargetsSeeds
			}
			if _, _, err := s.CreateManual(context.Background(), model.SourceThreads, runCommandID, other); !errors.Is(err, model.ErrIdempotencyKeyReused) {
				t.Fatalf("scope reused command: %v", err)
			}
		})
	}
}

// TestCreateScheduledScope runs the schedule's scope, and ALL when the stored schedule has none.
func TestCreateScheduledScope(t *testing.T) {
	slot := time.Date(2026, 11, 27, 6, 0, 0, 0, time.UTC)
	for _, test := range []struct {
		scope, want model.RunTargetScope
		targets     int
	}{{"", model.RunTargetsAll, 2}, {model.RunTargetsSeeds, model.RunTargetsSeeds, 1}, {model.RunTargetsKeywords, model.RunTargetsKeywords, 1}} {
		t.Run(string(test.want), func(t *testing.T) {
			s, _, _, _, _, _ := runHarness(t)
			run, created, err := s.CreateScheduled(context.Background(), model.SourceThreads, slot, test.scope)
			if err != nil || !created || run.TargetScope != test.want || len(run.Input.Targets) != test.targets || run.Trigger != model.TriggerScheduled {
				t.Fatalf("scheduled run: %#v %v", run, err)
			}
		})
	}
}

// TestRunScopeValidation rejects unavailable capabilities and never falls back to another group.
func TestRunScopeValidation(t *testing.T) {
	s, _, client, _, seeds, keywords := runHarness(t)
	for _, scope := range []model.RunTargetScope{"", "BAD"} {
		if _, _, err := s.CreateManual(context.Background(), model.SourceThreads, runCommandID, scope); err == nil {
			t.Fatal("accepted invalid scope")
		}
	}
	if _, _, err := s.CreateManual(context.Background(), model.SourceNews, runCommandID, model.RunTargetsKeywords); !errors.Is(err, model.ErrSourceCapabilityUnsupported) {
		t.Fatal(err)
	}
	seeds.items = nil
	if _, _, err := s.CreateManual(context.Background(), model.SourceThreads, runCommandID, model.RunTargetsSeeds); !errors.Is(err, model.ErrNoActiveTargets) {
		t.Fatal(err)
	}
	seeds.items = []model.SeedChannel{{TargetKey: "example"}}
	keywords.items = nil
	if _, _, err := s.CreateManual(context.Background(), model.SourceThreads, runCommandID, model.RunTargetsKeywords); !errors.Is(err, model.ErrNoActiveTargets) {
		t.Fatal(err)
	}
	if len(client.inputs) != 0 {
		t.Fatal("invalid selection dispatched")
	}
}

// TestRunFailedProgressPreservesPublication keeps observed counters alongside execution failure.
func TestRunFailedProgressPreservesPublication(t *testing.T) {
	s, _, client, _, _, _ := runHarness(t)
	run, _, err := s.CreateManual(context.Background(), model.SourceThreads, runCommandID, model.RunTargetsAll)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC()
	client.snapshot = model.PollSnapshot{PollID: runPollID, CommandID: runCommandID, Source: model.SourceThreads, State: model.RunFailed, FinishedAt: &now,
		Result: &model.PollResult{HealthStatus: "DEGRADED", RunCounts: model.RunCounts{TargetsRequested: 2, TargetsFailed: 1, ItemsPublished: 4}},
		Error:  &model.RunError{Code: "POLL_TIMEOUT", Message: "Poll timed out."}}
	found, err := s.GetRun(context.Background(), run.ID)
	if err != nil || found.Status != model.RunFailed || found.HealthStatus == nil || *found.HealthStatus != "DEGRADED" || found.Counts.ItemsPublished != 4 || found.Error == nil {
		t.Fatalf("failed run lost progress: %#v %v", found, err)
	}
}

// loggingPollClient adds poll log pages to the fake poll client.
type loggingPollClient struct {
	*fakePollClient
	pages  [][]runlogs.ScraperLine
	afters []int64
	err    error
}

// Logs returns the next configured page and records the requested cursor.
func (c *loggingPollClient) Logs(_ context.Context, _ model.Source, _ string, after int64) ([]runlogs.ScraperLine, error) {
	c.afters = append(c.afters, after)
	if c.err != nil {
		return nil, c.err
	}
	if len(c.pages) == 0 {
		return nil, nil
	}
	page := c.pages[0]
	c.pages = c.pages[1:]
	return page, nil
}

// memoryLogStore keeps appended lines per run.
type memoryLogStore struct {
	lines map[string][]runlogs.ScraperLine
	err   error
}

// LastScraperSeq returns the sequence of the last stored line.
func (s *memoryLogStore) LastScraperSeq(_ context.Context, runID string) (int64, error) {
	if lines := s.lines[runID]; len(lines) > 0 {
		return lines[len(lines)-1].Seq, nil
	}
	return 0, nil
}

// AppendScraper stores lines or returns the configured failure.
func (s *memoryLogStore) AppendScraper(_ context.Context, runID string, lines []runlogs.ScraperLine) error {
	if s.err != nil {
		return s.err
	}
	s.lines[runID] = append(s.lines[runID], lines...)
	return nil
}

// TestPullLogsCopiesPagesFromTheLastStoredLine resumes from the stored cursor and tolerates failures.
func TestPullLogsCopiesPagesFromTheLastStoredLine(t *testing.T) {
	service, _, base, _, _, _ := runHarness(t)
	store := &memoryLogStore{lines: map[string][]runlogs.ScraperLine{"run-1": {{Seq: 4}}}}
	client := &loggingPollClient{fakePollClient: base, pages: [][]runlogs.ScraperLine{{{Seq: 5}, {Seq: 6}}, {{Seq: 7}}}}
	service.deps.Client, service.deps.Logs = client, store
	run := model.ScraperRun{ID: "run-1", Source: model.SourceTikTok, ScraperPollID: new(runPollID)}
	service.pullLogs(context.Background(), run)
	if got := store.lines["run-1"]; len(got) != 4 || got[3].Seq != 7 {
		t.Fatalf("expected lines up to seq 7, got %+v", got)
	}
	if len(client.afters) != 3 || client.afters[0] != 4 || client.afters[1] != 6 || client.afters[2] != 7 {
		t.Fatalf("unexpected cursors %v", client.afters)
	}
	client.err = model.ErrScraperUnavailable
	service.pullLogs(context.Background(), run)
	client.err, store.err = nil, errors.New("mongo down")
	client.pages = [][]runlogs.ScraperLine{{{Seq: 8}}}
	service.pullLogs(context.Background(), run)
	if got := store.lines["run-1"]; len(got) != 4 {
		t.Fatalf("failed pulls must not store lines, got %d", len(got))
	}
	service.deps.Logs = nil
	service.pullLogs(context.Background(), run)
}
