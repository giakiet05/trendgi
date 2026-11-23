package service

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// maxResetReason bounds the free-text reason stored with an offset reset.
const maxResetReason = 500

// resetHistoryLimit is how many past resets the history lists.
const resetHistoryLimit = 20

// OffsetResetStore persists Kafka read-point resets (plan v0.4 section 3.6).
type OffsetResetStore interface {
	Create(context.Context, model.OffsetReset) error
	Latest(context.Context) (*model.OffsetReset, error)
	List(context.Context, int64) ([]model.OffsetReset, error)
}

// readFrom returns where the next INGEST run starts reading each partition.
//
// It is the end offsets of the last completed INGEST run, unless an offset reset was made after that run
// finished: then it is the reset's offsets. SEAL_INPUT planning and the backlog both use it, so they agree.
func (s *Service) readFrom(ctx context.Context) ([]model.Offset, error) {
	previous, err := s.runs.LatestCompletedIngest(ctx)
	if err != nil {
		return nil, err
	}
	offsets := []model.Offset{}
	if previous != nil && previous.Sealed != nil {
		offsets = append(offsets, previous.Sealed.Offsets...)
	}
	if s.options.Resets == nil {
		return offsets, nil
	}
	reset, err := s.options.Resets.Latest(ctx)
	if err != nil {
		return nil, err
	}
	if reset == nil || (previous != nil && previous.FinishedAt != nil && !previous.FinishedAt.Before(reset.RequestedAt)) {
		return offsets, nil
	}
	offsets = offsets[:0]
	for _, partition := range reset.Partitions {
		offsets = append(offsets, model.Offset{Topic: partition.Topic, Partition: partition.Partition,
			StartOffset: partition.After, EndOffset: partition.After})
	}
	return offsets, nil
}

// PreviewOffsetReset computes, without storing anything, where each partition would start reading after a reset.
//
// Parameters:
//   - target: ResetTargetTime, ResetTargetEarliest or ResetTargetLatest.
//   - at: the time for ResetTargetTime (when events entered Kafka, not when posts were published).
//
// Returns the reset with Before (current read point, as the backlog computes it) and After per partition;
// a ValidationError for invalid input; an error wrapping ErrWorkerUnavailable when Kafka cannot be read.
func (s *Service) PreviewOffsetReset(ctx context.Context, target string, at *time.Time) (model.OffsetReset, error) {
	at = utcPointer(at)
	now := s.now()
	if err := model.ValidateResetTarget(target, at, now); err != nil {
		return model.OffsetReset{}, err
	}
	marks, err := s.worker.Watermarks(ctx)
	if err != nil {
		return model.OffsetReset{}, err
	}
	from, err := s.readFrom(ctx)
	if err != nil {
		return model.OffsetReset{}, err
	}
	query := target
	if at != nil {
		query = at.Format(time.RFC3339Nano)
	}
	found, err := s.worker.OffsetsAt(ctx, query)
	if err != nil {
		return model.OffsetReset{}, err
	}
	after := make(map[string]int64, len(found))
	for _, offset := range found {
		after[fmt.Sprintf("%s/%d", offset.Topic, offset.Partition)] = offset.Offset
	}
	reset := model.OffsetReset{RequestedAt: now, Target: target, At: at, Partitions: []model.ResetPartition{}}
	for _, partition := range model.ComputeBacklog(marks, from).Partitions {
		next, ok := after[fmt.Sprintf("%s/%d", partition.Topic, partition.Partition)]
		if !ok {
			return model.OffsetReset{}, fmt.Errorf("no offset for %s/%d: %w", partition.Topic, partition.Partition, model.ErrWorkerUnavailable)
		}
		reset.Partitions = append(reset.Partitions, model.ResetPartition{Topic: partition.Topic, Partition: partition.Partition,
			Low: partition.Low, High: partition.High, Before: partition.Next, After: min(max(next, partition.Low), partition.High)})
	}
	return reset, nil
}

// CreateOffsetReset stores a reset computed like PreviewOffsetReset; the next INGEST run reads from it.
//
// Parameters:
//   - target, at: as for PreviewOffsetReset.
//   - reason: optional note, at most 500 characters.
//
// Returns the stored reset; ErrIngestActive while an INGEST run is unfinished; a ValidationError for invalid
// input; worker or database errors.
func (s *Service) CreateOffsetReset(ctx context.Context, target string, at *time.Time, reason string) (model.OffsetReset, error) {
	if s.options.Resets == nil {
		return model.OffsetReset{}, errors.New("offset reset store is not configured")
	}
	reason = strings.TrimSpace(reason)
	if len([]rune(reason)) > maxResetReason {
		return model.OffsetReset{}, model.NewValidationError("reason", "must be at most 500 characters")
	}
	active, err := s.runs.Active(ctx)
	if err != nil {
		return model.OffsetReset{}, err
	}
	if active != nil && active.Kind == model.KindIngest {
		return model.OffsetReset{}, model.ErrIngestActive
	}
	reset, err := s.PreviewOffsetReset(ctx, target, at)
	if err != nil {
		return model.OffsetReset{}, err
	}
	reset.ID, reset.Reason = s.newID(), reason
	if err := s.options.Resets.Create(ctx, reset); err != nil {
		return model.OffsetReset{}, err
	}
	s.logger.InfoContext(ctx, "kafka read point reset", "reset_id", reset.ID, "target", target, "partitions", len(reset.Partitions))
	return reset, nil
}

// ListOffsetResets returns the most recent resets, newest first; empty when resets are not configured.
func (s *Service) ListOffsetResets(ctx context.Context) ([]model.OffsetReset, error) {
	if s.options.Resets == nil {
		return []model.OffsetReset{}, nil
	}
	return s.options.Resets.List(ctx, resetHistoryLimit)
}
