package archiver

import (
	"context"
	"errors"
	"reflect"
	"slices"
	"sync"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/archivewire"
)

// Executor errors mapped to private API codes.
var (
	ErrJobNotFound     = errors.New("job not found")
	ErrBusy            = errors.New("another job is running")
	ErrCommandConflict = errors.New("command id reused with a different command")
)

// keptJobs bounds how many finished jobs stay queryable in memory.
const keptJobs = 50

// entry is one job with the command that created it.
type entry struct {
	job     archivewire.Job
	command archivewire.Command
}

// Executor runs at most one job at a time, steps in order, and stops between steps when cancelled.
//
// Jobs live in memory only: after a restart the server finds its job missing (JOB_NOT_FOUND) and
// marks the run failed, so no step is ever repeated behind its back.
type Executor struct {
	mu          sync.Mutex
	jobs        map[string]*entry
	order       []string
	active      string
	steps       StepExecutor
	logs        LogSink
	now         func() time.Time
	stepTimeout time.Duration
	root        context.Context
	stop        context.CancelFunc
	running     sync.WaitGroup
}

// NewExecutor creates an idle executor.
//
// Parameters:
//   - steps: step implementation.
//   - logs: sink for job lines.
//   - stepTimeout: upper bound of one step; zero means six hours.
func NewExecutor(steps StepExecutor, logs LogSink, stepTimeout time.Duration) *Executor {
	if stepTimeout <= 0 {
		stepTimeout = 6 * time.Hour
	}
	root, stop := context.WithCancel(context.Background())
	return &Executor{jobs: map[string]*entry{}, steps: steps, logs: logs, now: time.Now, stepTimeout: stepTimeout, root: root, stop: stop}
}

// Submit starts a job, or returns the existing job when the same command was already submitted.
//
// Errors: a validation error, ErrCommandConflict for a reused command ID, ErrBusy while another job runs.
func (e *Executor) Submit(command archivewire.Command) (archivewire.Job, bool, error) {
	if err := command.Validate(); err != nil {
		return archivewire.Job{}, false, err
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	if existing, ok := e.jobs[command.CommandID]; ok {
		if !reflect.DeepEqual(normalized(existing.command), normalized(command)) {
			return archivewire.Job{}, false, ErrCommandConflict
		}
		return snapshot(existing.job), false, nil
	}
	if e.active != "" {
		return archivewire.Job{}, false, ErrBusy
	}
	now := e.now().UTC()
	job := archivewire.Job{ID: command.CommandID, CommandID: command.CommandID, Status: archivewire.StatusRunning, CreatedAt: now, StartedAt: &now}
	for _, step := range command.Steps {
		job.Steps = append(job.Steps, archivewire.StepState{Type: step, Status: archivewire.StatusPending})
	}
	e.jobs[job.ID] = &entry{job: job, command: command}
	e.order = append(e.order, job.ID)
	e.active = job.ID
	e.evict()
	e.running.Add(1)
	go e.run(job.ID)
	return snapshot(job), true, nil
}

// Exclusive runs fn while no job runs and keeps new jobs from starting until fn returns.
//
// Errors: ErrBusy while a job runs, otherwise the error of fn.
func (e *Executor) Exclusive(fn func() error) error {
	e.mu.Lock()
	defer e.mu.Unlock()
	if e.active != "" {
		return ErrBusy
	}
	return fn()
}

// Get returns a job snapshot.
//
// Errors: ErrJobNotFound.
func (e *Executor) Get(id string) (archivewire.Job, error) {
	e.mu.Lock()
	defer e.mu.Unlock()
	current, ok := e.jobs[id]
	if !ok {
		return archivewire.Job{}, ErrJobNotFound
	}
	return snapshot(current.job), nil
}

// Cancel asks a running job to stop before its next step; the current step finishes first.
//
// Errors: ErrJobNotFound. Cancelling a finished job returns it unchanged.
func (e *Executor) Cancel(id string) (archivewire.Job, error) {
	e.mu.Lock()
	defer e.mu.Unlock()
	current, ok := e.jobs[id]
	if !ok {
		return archivewire.Job{}, ErrJobNotFound
	}
	if !archivewire.Terminal(current.job.Status) {
		current.job.CancelRequested = true
	}
	return snapshot(current.job), nil
}

// Shutdown interrupts the running step (its tool process is killed) and waits for the job goroutine.
func (e *Executor) Shutdown() {
	e.stop()
	e.running.Wait()
}

// run executes the steps of one job in order.
func (e *Executor) run(id string) {
	defer e.running.Done()
	e.mu.Lock()
	command := e.jobs[id].command
	e.mu.Unlock()
	e.logs.Log(e.root, id, "", "INFO", "job started", map[string]any{"steps": command.Steps})
	failed := false
	for index, step := range command.Steps {
		e.mu.Lock()
		job := &e.jobs[id].job
		if job.CancelRequested || e.root.Err() != nil {
			for rest := index; rest < len(job.Steps); rest++ {
				job.Steps[rest].Status = archivewire.StatusCancelled
			}
			e.mu.Unlock()
			e.logs.Log(e.root, id, step, "WARNING", "job cancelled before step", nil)
			e.finish(id, archivewire.StatusCancelled)
			return
		}
		started := e.now().UTC()
		job.Steps[index].StartedAt = &started
		if step == archivewire.StepCleanupMedia && failed {
			job.Steps[index].Status, job.Steps[index].Error, job.Steps[index].FinishedAt = archivewire.StatusSkipped, "an earlier step failed", &started
			e.mu.Unlock()
			e.logs.Log(e.root, id, step, "WARNING", "step skipped: an earlier step failed", nil)
			continue
		}
		job.Steps[index].Status = archivewire.StatusRunning
		e.mu.Unlock()

		e.logs.Log(e.root, id, step, "INFO", "step started", nil)
		ctx, cancel := context.WithTimeout(e.root, e.stepTimeout)
		result, err := e.steps.Run(ctx, id, step, command)
		cancel()

		finished := e.now().UTC()
		e.mu.Lock()
		state := &e.jobs[id].job.Steps[index]
		state.FinishedAt, state.Result = &finished, result
		var skip skipStep
		switch {
		case errors.As(err, &skip):
			state.Status, state.Error = archivewire.StatusSkipped, skip.reason
		case err != nil:
			state.Status, state.Error = archivewire.StatusFailed, err.Error()
			failed = true
		default:
			state.Status = archivewire.StatusSucceeded
		}
		status, message := state.Status, state.Error
		e.mu.Unlock()
		fields := map[string]any{"status": status, "duration_seconds": finished.Sub(started).Seconds()}
		level := "INFO"
		switch status {
		case archivewire.StatusFailed:
			level, fields["error"] = "ERROR", message
		case archivewire.StatusSkipped:
			fields["reason"] = message
		}
		e.logs.Log(e.root, id, step, level, "step finished", fields)
	}
	if failed {
		e.finish(id, archivewire.StatusFailed)
		return
	}
	e.finish(id, archivewire.StatusSucceeded)
}

// finish records the final status and frees the executor.
func (e *Executor) finish(id, status string) {
	e.mu.Lock()
	now := e.now().UTC()
	job := &e.jobs[id].job
	job.Status, job.FinishedAt = status, &now
	if e.active == id {
		e.active = ""
	}
	e.mu.Unlock()
	level := "INFO"
	if status == archivewire.StatusFailed {
		level = "ERROR"
	}
	e.logs.Log(e.root, id, "", level, "job finished", map[string]any{"status": status})
}

// evict drops the oldest finished jobs beyond keptJobs; the caller holds the lock.
func (e *Executor) evict() {
	for len(e.order) > keptJobs {
		oldest := e.order[0]
		if oldest == e.active {
			return
		}
		delete(e.jobs, oldest)
		e.order = e.order[1:]
	}
}

// snapshot deep-copies a job so callers never share step slices with the running goroutine.
func snapshot(job archivewire.Job) archivewire.Job {
	job.Steps = slices.Clone(job.Steps)
	return job
}

// normalized drops representation differences (time zones of restore bounds) before comparing commands.
func normalized(command archivewire.Command) archivewire.Command {
	if command.Restore != nil {
		restore := *command.Restore
		if restore.From != nil {
			from := restore.From.UTC()
			restore.From = &from
		}
		if restore.To != nil {
			to := restore.To.UTC()
			restore.To = &to
		}
		command.Restore = &restore
	}
	return command
}
