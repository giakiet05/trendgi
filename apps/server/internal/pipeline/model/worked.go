package model

import "time"

// Worked is how long the steps of a run really ran. Pauses, waits between steps and the time between a failure and
// its retry are left out, which the difference between a run's start and finish would include.
type Worked struct {
	// MS sums the finished step attempts, in milliseconds.
	MS int64 `json:"worked_ms"`
	// Since is when the attempt now running started, for clients to count on from MS; nil while nothing runs.
	Since *time.Time `json:"working_since"`
}

// WorkedTime sums the attempts of steps: each counts from its start to its end, whether it completed or failed.
func WorkedTime(steps []Step) Worked {
	var worked Worked
	for _, step := range steps {
		for _, attempt := range step.Attempts {
			switch {
			case attempt.StartedAt == nil:
			case attempt.FinishedAt != nil:
				worked.MS += max(0, attempt.FinishedAt.Sub(*attempt.StartedAt).Milliseconds())
			case attempt.Status.IsInFlight():
				since := attempt.StartedAt.UTC()
				worked.Since = &since
			}
		}
	}
	return worked
}

// Plus adds another run's time; of two running attempts it keeps the later start.
func (w Worked) Plus(other Worked) Worked {
	w.MS += other.MS
	if w.Since == nil || other.Since != nil && other.Since.After(*w.Since) {
		w.Since = other.Since
	}
	return w
}
