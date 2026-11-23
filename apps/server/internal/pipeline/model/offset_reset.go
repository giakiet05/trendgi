package model

import (
	"errors"
	"time"
)

// Read-point targets of a Kafka offset reset (v0.4 round 4, plan section 3.6).
const (
	// ResetTargetTime moves every partition to the first event that entered Kafka at or after a time.
	ResetTargetTime = "time"
	// ResetTargetEarliest moves every partition to its low watermark (re-read everything retained).
	ResetTargetEarliest = "earliest"
	// ResetTargetLatest moves every partition to its high watermark (skip the whole backlog).
	ResetTargetLatest = "latest"
)

// ErrIngestActive rejects an offset reset while an INGEST run is unfinished.
var ErrIngestActive = errors.New("an ingest run is active")

// PartitionOffset is one partition's offset as answered by the worker for a read point.
type PartitionOffset struct {
	Topic     string `json:"topic"`
	Partition int64  `json:"partition"`
	Offset    int64  `json:"offset"`
}

// ResetPartition is one partition of an offset reset: where reading continued before it and where it starts after.
type ResetPartition struct {
	Topic     string `bson:"topic" json:"topic"`
	Partition int64  `bson:"partition" json:"partition"`
	Low       int64  `bson:"low" json:"low"`
	High      int64  `bson:"high" json:"high"`
	Before    int64  `bson:"before" json:"before"`
	After     int64  `bson:"after" json:"after"`
}

// Delta returns After - Before: negative means events read again, positive means events skipped.
func (p ResetPartition) Delta() int64 {
	return p.After - p.Before
}

// OffsetReset is a stored Kafka read point; the next INGEST run starts from it when it is newer than the last
// completed INGEST run. Old runs are never changed.
type OffsetReset struct {
	ID          string           `bson:"_id" json:"id"`
	RequestedAt time.Time        `bson:"requested_at" json:"requested_at"`
	Target      string           `bson:"target" json:"target"`
	At          *time.Time       `bson:"at" json:"at"`
	Reason      string           `bson:"reason" json:"reason"`
	Partitions  []ResetPartition `bson:"partitions" json:"partitions"`
}

// ValidateResetTarget checks a reset target and its time.
//
// Parameters:
//   - target: one of the ResetTarget constants.
//   - at: required for ResetTargetTime, forbidden otherwise.
//   - now: current time; a time target must not be in the future.
//
// Returns a ValidationError for an invalid combination, nil otherwise.
func ValidateResetTarget(target string, at *time.Time, now time.Time) error {
	switch target {
	case ResetTargetTime:
		if at == nil {
			return NewValidationError("at", "is required when target is time")
		}
		if at.After(now) {
			return NewValidationError("at", "must not be in the future")
		}
	case ResetTargetEarliest, ResetTargetLatest:
		if at != nil {
			return NewValidationError("at", "is only allowed when target is time")
		}
	default:
		return NewValidationError("target", "must be time, earliest or latest")
	}
	return nil
}
