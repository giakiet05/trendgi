package model

import "time"

// QueueState is what the crawl queue is doing with one source right now.
type QueueState string

const (
	// QueueOff means the source or its schedule is turned off.
	QueueOff QueueState = "OFF"
	// QueueStopped means the queue gave up on the source until an admin resumes it.
	QueueStopped QueueState = "STOPPED"
	// QueuePaused means the source rests after a failed run until PausedUntil.
	QueuePaused QueueState = "PAUSED"
	// QueueRunning means a run of the source is active, started by the queue or by hand.
	QueueRunning QueueState = "RUNNING"
	// QueueWaiting means a batch is ready and starts once WaitingFor finishes, or on the next check.
	QueueWaiting QueueState = "WAITING"
	// QueueIdle means nothing has to be crawled before NextBatchAt.
	QueueIdle QueueState = "IDLE"
)

// QueueTargetCounts counts the active targets of one kind.
type QueueTargetCounts struct {
	Active int
	// Due counts targets whose crawl time has passed.
	Due int
	// CrawledLastDay counts targets attempted in the last 24 hours, successful or not.
	CrawledLastDay int
	// Failing counts targets whose latest attempt failed.
	Failing int
}

// QueueStatus is the read-only view of one source in the crawl queue.
type QueueStatus struct {
	State QueueState
	// WaitingFor is the source occupying the shared lane while State is WAITING; empty otherwise.
	WaitingFor  Source
	PausedUntil *time.Time
	StoppedAt   *time.Time
	StopReason  string
	// NextBatchAt estimates when the next batch can start; nil while off, stopped, running or without targets.
	NextBatchAt *time.Time
	Seeds       QueueTargetCounts
	Keywords    QueueTargetCounts
	// KeywordsPausedUntil is set while only the keywords rest after a blocked search.
	KeywordsPausedUntil *time.Time
	// SearchesUsed counts today's searches of a source with a daily SearchBudget; both are zero without one.
	SearchesUsed, SearchBudget int
	// SearchResetAt is when SearchesUsed starts over; nil without a budget.
	SearchResetAt *time.Time
	// TargetDelaySeconds is the adaptive delay between targets; zero for sources without one.
	TargetDelaySeconds float64
}
