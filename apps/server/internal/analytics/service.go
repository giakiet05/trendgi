package analytics

import (
	"context"
	"encoding/json"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/apicache"
	"github.com/giakiet05/thesis/apps/server/internal/events"
)

// QueryReader isolates bounded list/detail reads from service caching policy.
type QueryReader interface {
	Insights(context.Context, string) (Insights, error)
	List(context.Context, string, ListQuery) (ListResult, error)
	Detail(context.Context, string, string, string) (Snapshot, error)
	ListItems(context.Context, ItemListQuery) (ItemListResult, error)
	ItemDetail(context.Context, string, string) (ItemDetailResult, error)
}

// Service owns cache policy and post-commit invalidation; Store retains the persistence contract.
type Service struct {
	Store
	queries   QueryReader
	cache     *apicache.Manager
	publisher events.Publisher
}

// NewService decorates a store with optional shared Redis caching and change notices.
func NewService(store Store, cache *apicache.Manager, publisher events.Publisher) *Service {
	reader, _ := store.(QueryReader)
	if publisher == nil {
		publisher = events.Nop{}
	}
	return &Service{Store: store, queries: reader, cache: cache, publisher: publisher}
}

// changed invalidates backend reads before notifying browsers of a committed mutation.
func (s *Service) changed() {
	if s.cache != nil {
		s.cache.Invalidate()
	}
	s.publisher.Publish(events.Event{Type: events.TypeAnalytics})
}

// Snapshot preserves legacy consumers while list/detail consumers migrate to bounded queries.
func (s *Service) Snapshot(ctx context.Context, namespace string) (Snapshot, error) {
	return apicache.Read(ctx, s.cache, "analytics:snapshot:"+namespace, 30*time.Second, func(c context.Context) (Snapshot, error) { return s.Store.Snapshot(c, namespace) })
}

// List caches one validated, DB-paginated query for at most 30 seconds.
func (s *Service) List(ctx context.Context, collection string, q ListQuery) (ListResult, error) {
	if s.queries == nil {
		return ListResult{}, ErrDatabaseUnavailable
	}
	encoded, err := json.Marshal(q)
	if err != nil {
		return ListResult{}, err
	}
	return apicache.Read(ctx, s.cache, "analytics:list:"+collection+":"+string(encoded), 30*time.Second, func(c context.Context) (ListResult, error) { return s.queries.List(c, collection, q) })
}

// Detail lazily caches only the requested namespace and record, independently of list pages.
func (s *Service) Detail(ctx context.Context, collection, id, namespace string) (Snapshot, error) {
	if s.queries == nil {
		return Snapshot{}, ErrDatabaseUnavailable
	}
	key, err := json.Marshal([]string{collection, id, namespace})
	if err != nil {
		return Snapshot{}, err
	}
	return apicache.Read(ctx, s.cache, "analytics:detail:"+string(key), 30*time.Second, func(c context.Context) (Snapshot, error) { return s.queries.Detail(c, collection, id, namespace) })
}

// ListItems caches one validated, DB-paginated item query for at most 30 seconds.
//
// @param ctx Request context.
// @param q Validated item list filters and pagination parameters.
// @returns One page of lightweight items, pagination metadata, and topic filter options.
func (s *Service) ListItems(ctx context.Context, q ItemListQuery) (ItemListResult, error) {
	if s.queries == nil {
		return ItemListResult{}, ErrDatabaseUnavailable
	}
	encoded, err := json.Marshal(q)
	if err != nil {
		return ItemListResult{}, err
	}
	return apicache.Read(ctx, s.cache, "analytics:items:list:"+string(encoded), 30*time.Second, func(c context.Context) (ItemListResult, error) { return s.queries.ListItems(c, q) })
}

// ItemDetail caches one item's full content and observation history independently of list pages.
//
// @param ctx Request context.
// @param id Content item identifier.
// @param namespace Optional dev-mode backtest namespace.
// @returns The hydrated item and its resolved topic name, or ErrTopicNotFound.
func (s *Service) ItemDetail(ctx context.Context, id, namespace string) (ItemDetailResult, error) {
	if s.queries == nil {
		return ItemDetailResult{}, ErrDatabaseUnavailable
	}
	key, err := json.Marshal([]string{id, namespace})
	if err != nil {
		return ItemDetailResult{}, err
	}
	return apicache.Read(ctx, s.cache, "analytics:items:detail:"+string(key), 30*time.Second, func(c context.Context) (ItemDetailResult, error) { return s.queries.ItemDetail(c, id, namespace) })
}

// SetTopicDomain commits the store mutation before invalidating derived reads and notifying clients.
func (s *Service) SetTopicDomain(ctx context.Context, id string, value *TopicDomain) (*TopicDomainOverride, error) {
	result, err := s.Store.SetTopicDomain(ctx, id, value)
	if err == nil {
		s.changed()
	}
	return result, err
}

// HideTopic commits the store mutation before invalidating derived reads and notifying clients.
func (s *Service) HideTopic(ctx context.Context, id string, reason HideReason, note string) (*TopicHidden, error) {
	result, err := s.Store.HideTopic(ctx, id, reason, note)
	if err == nil {
		s.changed()
	}
	return result, err
}

// UnhideTopic commits the store mutation before invalidating derived reads and notifying clients.
func (s *Service) UnhideTopic(ctx context.Context, id string) error {
	err := s.Store.UnhideTopic(ctx, id)
	if err == nil {
		s.changed()
	}
	return err
}

// ReinstateTopic commits the store mutation before invalidating derived reads and notifying clients.
func (s *Service) ReinstateTopic(ctx context.Context, id string) error {
	err := s.Store.ReinstateTopic(ctx, id)
	if err == nil {
		s.changed()
	}
	return err
}

// DismissTrend commits the store mutation before invalidating derived reads and notifying clients.
func (s *Service) DismissTrend(ctx context.Context, id string, reason DismissReason, note string) (TrendDismissalUpdate, error) {
	result, err := s.Store.DismissTrend(ctx, id, reason, note)
	if err == nil {
		s.changed()
	}
	return result, err
}

// RestoreTrend commits the store mutation before invalidating derived reads and notifying clients.
func (s *Service) RestoreTrend(ctx context.Context, id string) (TrendDismissalUpdate, error) {
	result, err := s.Store.RestoreTrend(ctx, id)
	if err == nil {
		s.changed()
	}
	return result, err
}

// SetTrendLabel commits the store mutation before invalidating derived reads and notifying clients.
func (s *Service) SetTrendLabel(ctx context.Context, id string, value *TrendLabelValue, note string) (*TrendLabel, error) {
	result, err := s.Store.SetTrendLabel(ctx, id, value, note)
	if err == nil {
		s.changed()
	}
	return result, err
}

// Rename commits the store mutation before invalidating derived reads and notifying clients.
func (s *Service) Rename(ctx context.Context, id string, value *string) (NameUpdate, error) {
	result, err := s.Store.Rename(ctx, id, value)
	if err == nil {
		s.changed()
	}
	return result, err
}

// RequestReanalysis commits the store mutation before invalidating derived reads and notifying clients.
func (s *Service) RequestReanalysis(ctx context.Context, id string) (ReanalysisUpdate, error) {
	result, err := s.Store.RequestReanalysis(ctx, id)
	if err == nil {
		s.changed()
	}
	return result, err
}

// EditEvent commits the store mutation before invalidating derived reads, the public site's included, and notifying clients.
func (s *Service) EditEvent(ctx context.Context, topicID, eventID string, value EventValue) (EventsUpdate, error) {
	result, err := s.Store.EditEvent(ctx, topicID, eventID, value)
	if err == nil {
		s.changed()
	}
	return result, err
}

// DeleteEvent commits the store mutation before invalidating derived reads, the public site's included, and notifying clients.
func (s *Service) DeleteEvent(ctx context.Context, topicID, eventID string) (EventsUpdate, error) {
	result, err := s.Store.DeleteEvent(ctx, topicID, eventID)
	if err == nil {
		s.changed()
	}
	return result, err
}

// RestoreEvent commits the store mutation before invalidating derived reads, the public site's included, and notifying clients.
func (s *Service) RestoreEvent(ctx context.Context, topicID, eventID string) (EventsUpdate, error) {
	result, err := s.Store.RestoreEvent(ctx, topicID, eventID)
	if err == nil {
		s.changed()
	}
	return result, err
}
