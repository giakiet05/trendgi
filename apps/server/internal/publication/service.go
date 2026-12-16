package publication

import (
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/giakiet05/thesis/apps/server/internal/apicache"
	"log/slog"
	"slices"
	"strings"
	"sync"
	"time"
	"unicode/utf8"
)

// vietnam is the site's calendar zone; Vietnam has no daylight saving, so a fixed offset is exact and needs no tzdata.
var vietnam = time.FixedZone("ICT", 7*60*60)

// Tunables of the public views.
const (
	snapshotTTL     = 60 * time.Second
	rankingLimit    = 50
	pageSize        = 20
	evidenceLimit   = 5
	relatedLimit    = 3
	volumeWindow    = 7 * 24 * time.Hour
	actionApprove   = "publication_approve"
	actionHide      = "publication_hide"
	actionRestore   = "publication_restore"
	actionPin       = "publication_pin"
	actionUnpin     = "publication_unpin"
	defaultActorTag = "admin"
)

// entry is one topic with everything the views need, computed once per snapshot.
type entry struct {
	topic    TopicRecord
	trends   []TrendRecord
	open     *TrendRecord
	latest   *TrendRecord
	decision Decision
	items    int64
	rank     *RankEntry
}

// snapshot is the derived state of every candidate topic at one moment.
type snapshot struct {
	rules   Rules
	evals   Evaluations
	entries []*entry
	byID    map[string]*entry
	byShort map[string]*entry
	ranked  []*entry
}

// Service applies the publication rules and builds public and admin views.
type Service struct {
	cache  *apicache.Manager
	store  Store
	logger *slog.Logger
	now    func() time.Time

	mu     sync.Mutex
	cached *snapshot
	expiry time.Time
}

// NewService builds the service.
//
// @returns an error when store or logger is nil.
func NewService(store Store, logger *slog.Logger) (*Service, error) {
	if store == nil || logger == nil {
		return nil, errors.New("publication service needs a store and a logger")
	}
	return &Service{store: store, logger: logger, now: time.Now}, nil
}

// current returns the cached snapshot or builds a new one when it expired.
func (s *Service) current(ctx context.Context) (*snapshot, error) {
	if s.cache != nil {
		return s.build(ctx)
	}
	// Dev-mode backtest previews bypass the live snapshot cache so production data is never polluted.
	if namespaceScope(ctx) != nil {
		return s.build(ctx)
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.cached != nil && s.now().Before(s.expiry) {
		return s.cached, nil
	}
	built, err := s.build(ctx)
	if err != nil {
		return nil, err
	}
	s.cached, s.expiry = built, s.now().Add(snapshotTTL)
	return built, nil
}

// namespaceReader is optionally implemented by stores that list backtest namespaces in dev mode.
type namespaceReader interface {
	Namespaces(ctx context.Context) ([]string, error)
}

// Namespaces returns available backtest namespaces for dev-mode data switching.
func (s *Service) Namespaces(ctx context.Context) ([]string, error) {
	if reader, ok := s.store.(namespaceReader); ok {
		return reader.Namespaces(ctx)
	}
	return []string{}, nil
}

// invalidate drops the cached snapshot after an admin change.
func (s *Service) invalidate() {
	if s.cache != nil {
		s.cache.Invalidate()
	}
	s.mu.Lock()
	s.cached = nil
	s.mu.Unlock()
}

// build reads topics, trends and evaluations and applies the rules.
func (s *Service) build(ctx context.Context) (*snapshot, error) {
	rules, err := s.store.Rules(ctx)
	if err != nil {
		return nil, err
	}
	topics, err := s.store.Topics(ctx)
	if err != nil {
		return nil, err
	}
	ids := make([]string, 0, len(topics))
	for _, topic := range topics {
		ids = append(ids, topic.ID)
	}
	trends, err := s.store.Trends(ctx, ids)
	if err != nil {
		return nil, err
	}
	evals, err := s.store.Evaluations(ctx, ids)
	if err != nil {
		return nil, err
	}
	byTopic := map[string][]TrendRecord{}
	for _, trend := range trends {
		if trend.Usable() {
			byTopic[trend.TopicID] = append(byTopic[trend.TopicID], trend)
		}
	}
	snap := &snapshot{rules: rules, evals: evals, byID: map[string]*entry{}, byShort: map[string]*entry{}}
	for _, topic := range topics {
		e := &entry{topic: topic, trends: byTopic[topic.ID], items: evals.Current[topic.ID]}
		for i := range e.trends {
			if e.latest == nil {
				e.latest = &e.trends[i]
			}
			if e.open == nil && e.trends[i].IsOpen() {
				e.open = &e.trends[i]
			}
		}
		facts := Facts{Category: topic.Category(), Hidden: topic.Hidden, Absorbed: topic.AbsorbedInto != nil, Domain: topic.Domain,
			Mode: ModeOf(topic.Publication), HasOpenTrend: e.open != nil, HadTrend: len(e.trends) > 0}
		if e.open != nil {
			facts.OpenTrendRisk = e.open.Risk
		}
		e.decision = Visible(facts, rules)
		snap.entries = append(snap.entries, e)
		snap.byID[topic.ID] = e
		short := ShortID(topic.ID)
		// Two topics sharing a short id: the most recently seen one owns the URL.
		if other, taken := snap.byShort[short]; !taken || topic.LastSeenAt.After(other.topic.LastSeenAt) {
			snap.byShort[short] = e
		}
	}
	current, previous := map[string]int64{}, map[string]int64{}
	rankedEntries := []*entry{}
	for _, e := range snap.entries {
		if e.decision.Placement == PlacementRanked {
			current[e.topic.ID] = evals.Current[e.topic.ID]
			previous[e.topic.ID] = evals.Previous[e.topic.ID]
			rankedEntries = append(rankedEntries, e)
		}
	}
	prevRankByID := map[string]*int{}
	for _, ranked := range RankHot(current, previous) {
		prevRankByID[ranked.TopicID] = ranked.PreviousRank
	}
	slices.SortStableFunc(rankedEntries, compareFeatured)
	for idx, e := range rankedEntries {
		rank := RankEntry{TopicID: e.topic.ID, Rank: idx + 1, PreviousRank: prevRankByID[e.topic.ID], Items: e.items}
		e.rank = &rank
		snap.ranked = append(snap.ranked, e)
	}
	// Pinned topics lead the list but keep their numeric rank.
	slices.SortStableFunc(snap.ranked, func(a, b *entry) int {
		return cmp.Compare(boolRank(!isPinned(a)), boolRank(!isPinned(b)))
	})
	return snap, nil
}

// statusTier groups trends into 4 priority tiers: 0 = STABLE/RISING, 1 = FALLING, 2 = CANDIDATE, 3 = ENDED/none.
func statusTier(e *entry) int {
	if e.open == nil {
		return 3
	}
	switch normalizeTrendStatus(e.open.Status) {
	case "STABLE", "RISING":
		return 0
	case "FALLING":
		return 1
	case "CANDIDATE":
		return 2
	default:
		return 3
	}
}

// multiSourceTier prioritizes multi-platform trends (2+ active platforms -> 0) over single-platform trends (1).
func multiSourceTier(e *entry) int {
	active := 0
	for _, count := range e.topic.Sources {
		if count > 0 {
			active++
		}
	}
	if active >= 2 {
		return 0
	}
	return 1
}

// compareFeatured orders entries by transparent tiered ranking (plan v0.9.14 Phase 5):
// status tier -> multi-platform tier -> items desc -> interactions desc -> last_seen_at desc -> ID asc.
func compareFeatured(a, b *entry) int {
	if c := cmp.Compare(statusTier(a), statusTier(b)); c != 0 {
		return c
	}
	if c := cmp.Compare(multiSourceTier(a), multiSourceTier(b)); c != 0 {
		return c
	}
	if c := cmp.Compare(b.items, a.items); c != 0 {
		return c
	}
	if c := cmp.Compare(interactionsOrNeg(b.card().Engagement), interactionsOrNeg(a.card().Engagement)); c != 0 {
		return c
	}
	if c := b.topic.LastSeenAt.Compare(a.topic.LastSeenAt); c != 0 {
		return c
	}
	return cmp.Compare(a.topic.ID, b.topic.ID)
}

// boolRank orders false before true.
func boolRank(value bool) int {
	if value {
		return 1
	}
	return 0
}

// isPinned reports whether the admin pinned the entry's topic.
func isPinned(e *entry) bool { return e.topic.Publication != nil && e.topic.Publication.Pinned }

// timeText formats a time for the API, UTC RFC 3339.
func timeText(t time.Time) string { return t.UTC().Format(time.RFC3339) }

// optionalTime formats an optional time.
func optionalTime(t *time.Time) *string {
	if t == nil || t.IsZero() {
		return nil
	}
	text := timeText(*t)
	return &text
}

// items24hFromDynamics sums post counts across the latest 24 hours of dynamics windows.
func items24hFromDynamics(d *PublicDynamics) *int64 {
	if d == nil || len(d.Windows) == 0 {
		return nil
	}
	wh := d.WindowHours
	if wh <= 0 {
		wh = 6
	}
	n := max(1, int(24/wh))
	start := max(0, len(d.Windows)-n)
	var sum int64
	for _, w := range d.Windows[start:] {
		sum += w.Posts
	}
	return &sum
}

// totalTopicItems returns the cumulative post count of a topic/episode so "Tổng bài viết"
// never shows only the latest 6-hour window or falls below the 24-hour count.
func totalTopicItems(e *entry, items24h *int64) int64 {
	var total int64
	for _, n := range e.topic.Sources {
		if n > 0 {
			total += n
		}
	}
	if e.topic.Engagement != nil && e.topic.Engagement.PostsTotal > total {
		total = e.topic.Engagement.PostsTotal
	}
	if e.latest != nil && e.latest.Dynamics != nil && e.latest.Dynamics.Posts > total {
		total = e.latest.Dynamics.Posts
	}
	if e.items > total {
		total = e.items
	}
	if items24h != nil && *items24h > total {
		total = *items24h
	}
	return total
}

// displayName returns the public title of an entry.
// When an archived topic has no open trend and reverted to GENERAL after its trend ended
// (unlocked name_lock, plan v0.9.18), preserve the ended trend's event title instead of
// exposing the generic container label on public archive pages.
func (e *entry) displayName() string {
	if e.topic.NameOverride != nil && strings.TrimSpace(*e.topic.NameOverride) != "" {
		return *e.topic.NameOverride
	}
	if e.open == nil && e.latest != nil && e.topic.Category() == "GENERAL" {
		if title := strings.TrimSpace(e.latest.Title); title != "" {
			return title
		}
	}
	return e.topic.DisplayName()
}

// card builds the public card of an entry.
func (e *entry) card() PublicTopicCard {
	name := e.displayName()
	var items24h *int64
	if e.latest != nil {
		items24h = items24hFromDynamics(e.latest.Dynamics)
	}
	card := PublicTopicCard{ShortID: ShortID(e.topic.ID), Slug: Slug(name), Name: name, Domain: e.topic.Domain, Pinned: isPinned(e),
		Items: totalTopicItems(e, items24h), Items24h: items24h, Sources: e.topic.Sources, Engagement: e.topic.Engagement, LastSeenAt: timeText(e.topic.LastSeenAt), Summary: e.topic.Summary}
	if e.rank != nil {
		rank := e.rank.Rank
		card.Rank, card.PreviousRank = &rank, e.rank.PreviousRank
	}
	if e.open != nil {
		card.Trend = &PublicTrendBadge{Status: normalizeTrendStatus(e.open.Status), Wave: max(1, int64(len(e.open.Waves)))}
		card.Development = e.open.Development
	}
	if e.latest != nil {
		if e.latest.Summary != nil {
			card.Summary = e.latest.Summary
		}
		if e.latest.LatestScore != nil {
			card.Score = e.latest.LatestScore.Score
		}
		card.Sentiment = e.latest.SentimentChoice
		card.Risk = e.latest.Risk
	}
	return card
}

// HotRanking returns the "Hot nhất" ranking, optionally limited to one source or domain.
//
// @param source a source key or "" for all.
// @param domain a domain code or "" for all.
func (s *Service) uncachedHotRanking(ctx context.Context, source, domain string) (PublicRanking, error) {
	snap, err := s.current(ctx)
	if err != nil {
		return PublicRanking{}, err
	}
	ranking := PublicRanking{Kind: "hot", Entries: []PublicTopicCard{}}
	if snap.evals.HasEvaluated {
		ranking.EvaluatedAt = optionalTime(&snap.evals.At)
		ranking.PreviousEvaluatedAt = optionalTime(snap.evals.PreviousAt)
	}
	for _, e := range snap.ranked {
		if source != "" && e.topic.Sources[source] == 0 {
			continue
		}
		if domain != "" && (e.topic.Domain == nil || *e.topic.Domain != domain) {
			continue
		}
		ranking.Entries = append(ranking.Entries, e.card())
		if len(ranking.Entries) == rankingLimit {
			break
		}
	}
	return ranking, nil
}

// Topic returns a public topic page by short id.
//
// An absorbed topic whose target is public returns only RedirectTo; anything not public is ErrTopicNotFound.
func (s *Service) uncachedTopic(ctx context.Context, shortID string) (PublicTopic, error) {
	if !ValidShortID(shortID) {
		return PublicTopic{}, ErrTopicNotFound
	}
	snap, err := s.current(ctx)
	if err != nil {
		return PublicTopic{}, err
	}
	e, ok := snap.byShort[shortID]
	if !ok {
		return PublicTopic{}, ErrTopicNotFound
	}
	if e.topic.AbsorbedInto != nil {
		if target, found := snap.byID[*e.topic.AbsorbedInto]; found && target.decision.Placement.IsPublic() {
			link := target.link()
			return PublicTopic{RedirectTo: &link}, nil
		}
		return PublicTopic{}, ErrTopicNotFound
	}
	if !e.decision.Placement.IsPublic() {
		return PublicTopic{}, ErrTopicNotFound
	}
	keywords := e.topic.Keywords
	if len(keywords) > 12 {
		keywords = keywords[:12]
	}
	if keywords == nil {
		keywords = []string{}
	}
	page := PublicTopic{PublicTopicCard: e.card(), CreatedAt: timeText(e.topic.CreatedAt), Keywords: keywords, KeyEvents: e.topic.KeyPoints,
		Timeline: []PublicTimelineStep{}, StoryEvents: []PublicStoryEvent{}, Entities: []string{}, Recommendations: []string{}, Waves: waves(e), Volume: []PublicPoint{}, Daily: []PublicDailyCount{},
		ZSeries: []PublicZPoint{}, Lifecycle: []PublicLifecyclePoint{}, Evidence: []PublicEvidence{}, Comments: []PublicComment{}, Related: s.related(snap, e)}
	if e.latest != nil {
		page.PreTrendShare = e.latest.PreTrendShare
		page.EndLevel = e.latest.EndLevel
		if len(e.latest.KeyEvents) > 0 {
			page.KeyEvents = e.latest.KeyEvents
		}
		for _, ev := range e.latest.StoryEvents {
			page.StoryEvents = append(page.StoryEvents, PublicStoryEvent{
				Date:        ev.Date,
				Text:        ev.Text,
				Major:       ev.Major,
				FirstSeenAt: timeText(ev.FirstSeenAt),
			})
		}
		page.SentimentBreakdown = e.latest.Sentiment
		page.LatestScore = e.latest.LatestScore
		page.Guidance = e.latest.Guidance
		if len(e.latest.Recommendations) > 0 {
			page.Recommendations = e.latest.Recommendations
		}
		page.Dynamics = e.latest.Dynamics
		page.Entities = PublicEntities(e.latest.Entities, page.Name, page.KeyEvents)
	}
	if page.KeyEvents == nil {
		page.KeyEvents = []string{}
	}
	points, err := s.store.Volume(ctx, e.topic.ID, s.now().Add(-volumeWindow))
	if err != nil {
		return PublicTopic{}, err
	}
	for _, point := range points {
		page.Volume = append(page.Volume, PublicPoint{At: timeText(point.At), Items: point.Items})
	}
	documents := []string{}
	if e.latest != nil {
		documents = append(documents, e.latest.EvidenceIDs...)
	}
	documents = append(documents, e.topic.DocumentIDs...)
	var evidence []EvidenceRecord
	if e.latest != nil && len(e.latest.SelectedEvidence) > 0 {
		// Prefer LLM-curated representative posts and apply display titles to titleless social posts (plan v0.9.18).
		curatedIDs := make([]string, 0, len(e.latest.SelectedEvidence))
		displayTitles := make(map[string]string, len(e.latest.SelectedEvidence))
		for _, sel := range e.latest.SelectedEvidence {
			curatedIDs = append(curatedIDs, sel.DocumentID)
			if sel.DisplayTitle != "" {
				displayTitles[sel.DocumentID] = sel.DisplayTitle
			}
		}
		curated, err := s.store.Evidence(ctx, curatedIDs, evidenceLimit)
		if err != nil {
			return PublicTopic{}, err
		}
		for i := range curated {
			hasTitle := curated[i].Title != nil && strings.TrimSpace(*curated[i].Title) != ""
			if !hasTitle {
				if generated, ok := displayTitles[curated[i].DocumentID]; ok && generated != "" {
					titleCopy := generated
					curated[i].Title = &titleCopy
				}
			}
		}
		evidence = curated
	}
	if len(evidence) == 0 {
		candidates, err := s.store.Evidence(ctx, documents, evidenceLimit*3)
		if err != nil {
			return PublicTopic{}, err
		}
		evidence = rankAndFilterEvidence(candidates, page.Name, page.Entities, keywords, page.KeyEvents, evidenceLimit)
	}
	for _, item := range evidence {
		page.Evidence = append(page.Evidence, PublicEvidence{Title: item.Title, Source: item.Source, URL: item.URL, PublishedAt: item.PublishedAt,
			Channel:      PublicChannel(item.Source, item.URL, item.DisplayName, item.Followers, snap.rules.ChannelNameMinFollowers),
			Interactions: Interactions(item.Likes, item.Comments, item.Shares, item.Reposts)})
	}
	if reader, ok := s.store.(commentReader); ok {
		comments, err := reader.TopComments(ctx, documents, 6)
		if err != nil {
			return PublicTopic{}, err
		}
		page.Comments = comments
	}
	if reader, ok := s.store.(detailReader); ok {
		daily, err := reader.DailyCounts(ctx, e.topic.ID, e.topic.LastRunID)
		if err != nil {
			return PublicTopic{}, err
		}
		page.Daily = daily
		if e.latest != nil {
			zSeries, err := reader.ZSeries(ctx, e.latest.ID)
			if err != nil {
				return PublicTopic{}, err
			}
			page.ZSeries = zSeries
			timeline, err := reader.Timeline(ctx, e.latest.ID)
			if err != nil {
				return PublicTopic{}, err
			}
			page.Timeline = timeline
		}
	}
	if reader, ok := s.store.(lifecycleReader); ok && e.latest != nil {
		lifecycle, err := reader.LifecycleSeries(ctx, e.topic.ID, e.latest.ID, e.latest.CreatedAt)
		if err != nil {
			return PublicTopic{}, err
		}
		page.Lifecycle = lifecycle
	}
	return page, nil
}

// lifecycleReader is optionally implemented by stores that provide pre-trend + trend lifecycle curves.
type lifecycleReader interface {
	LifecycleSeries(ctx context.Context, topicID, trendID string, createdAt time.Time) ([]PublicLifecyclePoint, error)
}

// commentReader is optionally implemented by stores that read anonymized `item_comments` (plan v0.9.8 3.9).
type commentReader interface {
	TopComments(ctx context.Context, documentIDs []string, limit int) ([]PublicComment, error)
}

// detailReader is optionally implemented by stores that provide daily per-source counts, z-score and timeline history.
type detailReader interface {
	DailyCounts(ctx context.Context, topicID, runID string) ([]PublicDailyCount, error)
	ZSeries(ctx context.Context, trendID string) ([]PublicZPoint, error)
	Timeline(ctx context.Context, trendID string) ([]PublicTimelineStep, error)
}

// link is the public link of an entry.
func (e *entry) link() PublicTopicLink {
	name := e.displayName()
	return PublicTopicLink{ShortID: ShortID(e.topic.ID), Slug: Slug(name), Name: name}
}

// waves lists every heating-up episode of the topic's usable trends, oldest first.
func waves(e *entry) []PublicWave {
	ordered := slices.Clone(e.trends)
	slices.SortFunc(ordered, func(a, b TrendRecord) int { return a.CreatedAt.Compare(b.CreatedAt) })
	result := []PublicWave{}
	for _, trend := range ordered {
		episodes := trend.Waves
		if len(episodes) == 0 {
			episodes = []WaveRecord{{Wave: 1, StartedAt: trend.CreatedAt}}
		}
		for i, wave := range episodes {
			last := i == len(episodes)-1
			status := "ENDED"
			var ended *string
			if last && trend.IsOpen() {
				status = trend.Status
			} else if last {
				ended = optionalTime(&trend.UpdatedAt)
			}
			result = append(result, PublicWave{Number: int64(len(result) + 1), Status: status, StartedAt: timeText(wave.StartedAt),
				PeakAt: optionalTime(wave.PeakAt), EndedAt: ended})
		}
	}
	return result
}

// related lists up to relatedLimit ranked topics sharing a keyword with e, busiest first.
func (s *Service) related(snap *snapshot, e *entry) []PublicTopicLink {
	terms := map[string]bool{}
	for _, keyword := range e.topic.Keywords {
		terms[strings.ToLower(keyword)] = true
	}
	candidates := []*entry{}
	for _, other := range snap.ranked {
		if other == e {
			continue
		}
		for _, keyword := range other.topic.Keywords {
			if terms[strings.ToLower(keyword)] {
				candidates = append(candidates, other)
				break
			}
		}
	}
	slices.SortStableFunc(candidates, func(a, b *entry) int { return cmp.Compare(b.items, a.items) })
	links := []PublicTopicLink{}
	for _, candidate := range candidates[:min(relatedLimit, len(candidates))] {
		links = append(links, candidate.link())
	}
	return links
}

// paginate cuts one page of cards.
func paginate(cards []PublicTopicCard, page int) PublicPage {
	total := len(cards)
	pages := max(1, (total+pageSize-1)/pageSize)
	page = min(max(1, page), pages)
	start := min((page-1)*pageSize, total)
	return PublicPage{Entries: cards[start:min(start+pageSize, total)], Page: page, Pages: pages, Total: total}
}

// Archive lists public topics that had a trend, with optional filters and sorting.
//
// @param filter optional month, search query, domain, status, sentiment, risk and sort order.
// @param page 1-based page number.
func (s *Service) uncachedArchive(ctx context.Context, filter ArchiveFilter, page int) (PublicPage, error) {
	snap, err := s.current(ctx)
	if err != nil {
		return PublicPage{}, err
	}
	type dated struct {
		entry *entry
		card  PublicTopicCard
		start time.Time
	}
	query := strings.ToLower(strings.TrimSpace(filter.Query))
	rows := []dated{}
	for _, e := range snap.entries {
		if !e.decision.Placement.IsPublic() || len(e.trends) == 0 || !snap.rules.ArchiveEnabled {
			continue
		}
		start := e.trends[len(e.trends)-1].CreatedAt
		for _, trend := range e.trends {
			if trend.CreatedAt.After(start) {
				start = trend.CreatedAt
			}
		}
		if filter.Month != "" && start.In(vietnam).Format("2006-01") != filter.Month {
			continue
		}
		if filter.Domain != "" && (e.topic.Domain == nil || *e.topic.Domain != filter.Domain) {
			continue
		}
		if filter.Status != "" && !matchesPublicStatus(e, filter.Status) {
			continue
		}
		card := e.card()
		if filter.Sentiment != "" && (card.Sentiment == nil || *card.Sentiment != filter.Sentiment) {
			continue
		}
		if filter.Risk != "" && (card.Risk == nil || *card.Risk != filter.Risk) {
			continue
		}
		if query != "" && !matchesArchiveQuery(card.Name, e.topic.Keywords, query) {
			continue
		}
		rows = append(rows, dated{e, card, start})
	}
	slices.SortStableFunc(rows, func(a, b dated) int {
		switch filter.Sort {
		case "recent":
			return b.start.Compare(a.start)
		case "score":
			as, bs := scoreOrNeg(a.card.Score), scoreOrNeg(b.card.Score)
			if c := cmp.Compare(bs, as); c != 0 {
				return c
			}
			return b.start.Compare(a.start)
		case "interactions":
			ai, bi := interactionsOrNeg(a.card.Engagement), interactionsOrNeg(b.card.Engagement)
			if c := cmp.Compare(bi, ai); c != 0 {
				return c
			}
			return b.start.Compare(a.start)
		case "items":
			if c := cmp.Compare(b.card.Items, a.card.Items); c != 0 {
				return c
			}
			return b.start.Compare(a.start)
		default: // "", "featured": unified status tier -> TrendScore -> items -> recency
			return compareFeatured(a.entry, b.entry)
		}
	})
	cards := make([]PublicTopicCard, 0, len(rows))
	for _, row := range rows {
		cards = append(cards, row.card)
	}
	return paginate(cards, page), nil
}

// matchesPublicStatus checks whether an entry fits a public Explore status filter.
func matchesPublicStatus(e *entry, status string) bool {
	switch status {
	case "ACTIVE":
		return e.open != nil
	case "ENDED":
		return e.open == nil
	default:
		return e.open != nil && e.open.Status == status
	}
}

// matchesArchiveQuery checks whether a lowercased query appears in a topic name or its keywords.
func matchesArchiveQuery(name string, keywords []string, query string) bool {
	if strings.Contains(strings.ToLower(name), query) {
		return true
	}
	for _, kw := range keywords {
		if strings.Contains(strings.ToLower(kw), query) {
			return true
		}
	}
	return false
}

// scoreOrNeg returns the TrendScore or -1 when missing so unranked items sort last.
func scoreOrNeg(score *float64) float64 {
	if score == nil {
		return -1
	}
	return *score
}

// interactionsOrNeg returns total interactions or -1 when unmeasured so unmeasured items sort last.
func interactionsOrNeg(eng *PublicEngagement) int64 {
	if eng == nil || eng.PostsWithMetrics == 0 || eng.InteractionsTotal == nil {
		return -1
	}
	return *eng.InteractionsTotal
}

// Day lists public topics whose trend was active on a Vietnam calendar day, busiest first.
func (s *Service) uncachedDay(ctx context.Context, day time.Time, page int) (PublicPage, error) {
	snap, err := s.current(ctx)
	if err != nil {
		return PublicPage{}, err
	}
	start := time.Date(day.Year(), day.Month(), day.Day(), 0, 0, 0, 0, vietnam)
	end := start.AddDate(0, 0, 1)
	active := []*entry{}
	for _, e := range snap.entries {
		if !e.decision.Placement.IsPublic() {
			continue
		}
		for _, trend := range e.trends {
			if trend.CreatedAt.Before(end) && !trend.UpdatedAt.Before(start) {
				active = append(active, e)
				break
			}
		}
	}
	slices.SortStableFunc(active, func(a, b *entry) int {
		return cmp.Or(cmp.Compare(b.items, a.items), cmp.Compare(a.topic.ID, b.topic.ID))
	})
	cards := make([]PublicTopicCard, 0, len(active))
	for _, e := range active {
		cards = append(cards, e.card())
	}
	return paginate(cards, page), nil
}

// Sitemap lists every public topic URL.
func (s *Service) uncachedSitemap(ctx context.Context) ([]PublicSitemapEntry, error) {
	snap, err := s.current(ctx)
	if err != nil {
		return nil, err
	}
	entries := []PublicSitemapEntry{}
	for _, e := range snap.entries {
		if e.decision.Placement.IsPublic() {
			link := e.link()
			entries = append(entries, PublicSitemapEntry{ShortID: link.ShortID, Slug: link.Slug, UpdatedAt: timeText(e.topic.LastSeenAt)})
		}
	}
	slices.SortFunc(entries, func(a, b PublicSitemapEntry) int { return cmp.Compare(b.UpdatedAt, a.UpdatedAt) })
	return entries, nil
}

// TodayStats counts posts collected today (Vietnam time) per source.
func (s *Service) uncachedTodayStats(ctx context.Context) (PublicSourceStats, error) {
	now := s.now().In(vietnam)
	start := time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, vietnam)
	counts, err := s.store.SourceCountsBetween(ctx, start, start.AddDate(0, 0, 1))
	if err != nil {
		return PublicSourceStats{}, err
	}
	return PublicSourceStats{Date: start.Format(time.DateOnly), Sources: counts}, nil
}

// AdminView names an admin table.
type AdminView string

const (
	// ViewPending lists topics waiting for review.
	ViewPending AdminView = "pending"
	// ViewLive lists ranked topics in display order.
	ViewLive AdminView = "live"
	// ViewHidden lists topics an admin hid.
	ViewHidden AdminView = "hidden"
)

// row builds the admin row of an entry.
func (e *entry) row() AdminTopicRow {
	card := e.card()
	row := AdminTopicRow{ID: e.topic.ID, ShortID: card.ShortID, Slug: card.Slug, Name: card.Name, Domain: e.topic.Domain,
		Category: e.topic.Category(), Decision: e.decision, Publication: e.topic.Publication, Rank: card.Rank, PreviousRank: card.PreviousRank,
		Items: e.items, Sources: e.topic.Sources, Development: card.Development, Summary: card.Summary, LastSeenAt: card.LastSeenAt, Trend: card.Trend}
	if e.open != nil {
		row.OpenTrend = &AdminTrendInfo{ID: e.open.ID, Status: e.open.Status, Risk: e.open.Risk}
	}
	return row
}

// AdminTopics lists one admin table from the cached snapshot; admin actions drop the cache, so admins see
// their own changes immediately and pipeline changes within snapshotTTL.
//
// @returns ErrInvalidAction for an unknown view.
// AdminTopics caches one admin publication view; publication mutations invalidate it before refetch.
//
// @param ctx Request context.
// @param view Admin bucket to list (live, pending, or hidden).
// @returns Matching admin topic rows, or ErrInvalidAction for an unknown view.
func (s *Service) AdminTopics(ctx context.Context, view AdminView) ([]AdminTopicRow, error) {
	if view != ViewLive && view != ViewPending && view != ViewHidden {
		return nil, fmt.Errorf("%w: unknown view %q", ErrInvalidAction, view)
	}
	key, err := json.Marshal([]any{namespaceScope(ctx), view})
	if err != nil {
		return nil, err
	}
	return apicache.Read(ctx, s.cache, "publication:AdminTopics:"+string(key), 30*time.Second, func(c context.Context) ([]AdminTopicRow, error) {
		return s.uncachedAdminTopics(c, view)
	})
}

func (s *Service) uncachedAdminTopics(ctx context.Context, view AdminView) ([]AdminTopicRow, error) {
	snap, err := s.current(ctx)
	if err != nil {
		return nil, err
	}
	rows := []AdminTopicRow{}
	switch view {
	case ViewLive:
		for _, e := range snap.ranked {
			rows = append(rows, e.row())
		}
	case ViewPending, ViewHidden:
		selected := []*entry{}
		for _, e := range snap.entries {
			if (view == ViewPending && e.decision.Placement == PlacementPending) || (view == ViewHidden && ModeOf(e.topic.Publication) == ModeHidden) {
				selected = append(selected, e)
			}
		}
		slices.SortStableFunc(selected, func(a, b *entry) int { return b.topic.LastSeenAt.Compare(a.topic.LastSeenAt) })
		for _, e := range selected {
			rows = append(rows, e.row())
		}
	default:
		return nil, fmt.Errorf("%w: unknown view %q", ErrInvalidAction, view)
	}
	return rows, nil
}

// AdminTopic caches one topic's admin publication row; publication mutations invalidate it before refetch.
//
// @param ctx Request context.
// @param topicID Target topic identifier.
// @returns The admin topic row, or ErrTopicNotFound when the topic is not a live candidate.
func (s *Service) AdminTopic(ctx context.Context, topicID string) (AdminTopicRow, error) {
	key, err := json.Marshal([]any{namespaceScope(ctx), topicID})
	if err != nil {
		return AdminTopicRow{}, err
	}
	return apicache.Read(ctx, s.cache, "publication:AdminTopic:"+string(key), 30*time.Second, func(c context.Context) (AdminTopicRow, error) {
		return s.uncachedAdminTopic(c, topicID)
	})
}

func (s *Service) uncachedAdminTopic(ctx context.Context, topicID string) (AdminTopicRow, error) {
	snap, err := s.current(ctx)
	if err != nil {
		return AdminTopicRow{}, err
	}
	e, ok := snap.byID[topicID]
	if !ok {
		return AdminTopicRow{}, ErrTopicNotFound
	}
	return e.row(), nil
}

// Summary caches admin publication state counts; publication mutations invalidate it before refetch.
//
// @param ctx Request context.
// @returns Aggregated live/pending/hidden/archive topic counts.
func (s *Service) Summary(ctx context.Context) (AdminSummary, error) {
	key, err := json.Marshal([]any{namespaceScope(ctx)})
	if err != nil {
		return AdminSummary{}, err
	}
	return apicache.Read(ctx, s.cache, "publication:Summary:"+string(key), 30*time.Second, func(c context.Context) (AdminSummary, error) {
		return s.uncachedSummary(c)
	})
}

func (s *Service) uncachedSummary(ctx context.Context) (AdminSummary, error) {
	snap, err := s.current(ctx)
	if err != nil {
		return AdminSummary{}, err
	}
	summary := AdminSummary{}
	if snap.evals.HasEvaluated {
		summary.EvaluatedAt = optionalTime(&snap.evals.At)
	}
	var oldest *time.Time
	for _, e := range snap.entries {
		mode := ModeOf(e.topic.Publication)
		switch e.decision.Placement {
		case PlacementRanked:
			if e.rank != nil {
				summary.Live++
				if mode == ModeApproved {
					summary.Approved++
				} else {
					summary.Auto++
				}
				if isPinned(e) {
					summary.Pinned++
				}
			}
		case PlacementPending:
			summary.Pending++
			if e.open != nil && (oldest == nil || e.open.CreatedAt.Before(*oldest)) {
				created := e.open.CreatedAt
				oldest = &created
			}
		}
		if mode == ModeHidden {
			summary.HiddenByAdmin++
		}
		if e.decision.Placement.IsPublic() && len(e.trends) > 0 {
			summary.Archive++
		}
	}
	summary.OldestPending = optionalTime(oldest)
	return summary, nil
}

// Rules returns the current rules.
func (s *Service) Rules(ctx context.Context) (Rules, error) { return s.store.Rules(ctx) }

// SaveRules validates and stores new rules.
//
// @returns a wrapped ErrInvalidRules or a storage error.
func (s *Service) SaveRules(ctx context.Context, rules Rules) (Rules, error) {
	if err := rules.Validate(); err != nil {
		return Rules{}, err
	}
	rules.UpdatedAt = s.now().UTC()
	if err := s.store.SaveRules(ctx, rules); err != nil {
		return Rules{}, err
	}
	s.invalidate()
	s.logger.InfoContext(ctx, "public site rules saved", "archive_enabled", rules.ArchiveEnabled, "high_risk", rules.HighRisk)
	return rules, nil
}

// Action is an admin change to one topic's publication.
type Action string

const (
	// ActionApprove publishes the topic regardless of the rules.
	ActionApprove Action = "approve"
	// ActionHide keeps the topic off the site; needs a reason.
	ActionHide Action = "hide"
	// ActionRestore hands the topic back to the rules.
	ActionRestore Action = "restore"
	// ActionPin keeps the topic at the top of the ranking.
	ActionPin Action = "pin"
	// ActionUnpin releases a pin.
	ActionUnpin Action = "unpin"
)

// Apply performs one admin action on a topic, reading fresh state first.
//
// @param actor the signed-in admin's email, or "" when auth is off.
// @param reason the hide reason; required for ActionHide, ignored otherwise.
// @returns the topic's new admin row; ErrTopicNotFound, ErrInvalidAction, ErrPinLimit or a storage error.
func (s *Service) Apply(ctx context.Context, topicID string, action Action, actor, reason string) (AdminTopicRow, error) {
	snap, err := s.build(ctx)
	if err != nil {
		return AdminTopicRow{}, err
	}
	e, ok := snap.byID[topicID]
	if !ok {
		return AdminTopicRow{}, ErrTopicNotFound
	}
	if actor == "" {
		actor = defaultActorTag
	}
	next := Publication{Mode: ModeOf(e.topic.Publication), By: actor, At: s.now().UTC()}
	if e.topic.Publication != nil {
		next.Pinned = e.topic.Publication.Pinned
	}
	var stored string
	var storedReason *string
	switch action {
	case ActionApprove:
		next.Mode, stored = ModeApproved, actionApprove
	case ActionHide:
		reason = strings.TrimSpace(reason)
		if reason == "" || utf8.RuneCountInString(reason) > MaxReasonRunes {
			return AdminTopicRow{}, fmt.Errorf("%w: hide needs a reason of at most %d characters", ErrInvalidAction, MaxReasonRunes)
		}
		next.Mode, next.Pinned, next.HiddenReason, stored, storedReason = ModeHidden, false, &reason, actionHide, &reason
	case ActionRestore:
		next.Mode, next.Pinned, stored = ModeAuto, false, actionRestore
	case ActionPin:
		if e.decision.Placement != PlacementRanked {
			return AdminTopicRow{}, fmt.Errorf("%w: only ranked topics can be pinned", ErrInvalidAction)
		}
		pinned := 0
		for _, other := range snap.entries {
			if other != e && isPinned(other) && other.decision.Placement == PlacementRanked {
				pinned++
			}
		}
		if pinned >= MaxPinned {
			return AdminTopicRow{}, ErrPinLimit
		}
		next.Pinned, stored = true, actionPin
	case ActionUnpin:
		next.Pinned, stored = false, actionUnpin
	default:
		return AdminTopicRow{}, fmt.Errorf("%w: unknown action %q", ErrInvalidAction, action)
	}
	if err := s.store.SetPublication(ctx, topicID, next, stored, storedReason); err != nil {
		return AdminTopicRow{}, err
	}
	s.invalidate()
	s.logger.InfoContext(ctx, "topic publication changed", "topic_id", topicID, "action", action, "mode", next.Mode, "pinned", next.Pinned, "by", actor)
	fresh, err := s.current(ctx)
	if err != nil {
		return AdminTopicRow{}, err
	}
	if updated, found := fresh.byID[topicID]; found {
		return updated.row(), nil
	}
	return AdminTopicRow{}, ErrTopicNotFound
}

// withCallerNamespace preserves a dev-mode backtest namespace on apicache's detached loader context.
func withCallerNamespace(loaderCtx, callerCtx context.Context) context.Context {
	if ns, ok := namespaceScope(callerCtx).(string); ok && ns != "" {
		return WithNamespace(loaderCtx, ns)
	}
	return loaderCtx
}

// HotRanking caches a namespace-scoped public read; publication mutations invalidate it before refetch.
func (s *Service) HotRanking(ctx context.Context, source, domain string) (PublicRanking, error) {
	key, err := json.Marshal([]any{namespaceScope(ctx), source, domain})
	if err != nil {
		var empty PublicRanking
		return empty, err
	}
	return apicache.Read(ctx, s.cache, "public:HotRanking:"+string(key), 30*time.Second, func(c context.Context) (PublicRanking, error) {
		return s.uncachedHotRanking(withCallerNamespace(c, ctx), source, domain)
	})
}

// Topic caches a namespace-scoped public read; publication mutations invalidate it before refetch.
func (s *Service) Topic(ctx context.Context, shortID string) (PublicTopic, error) {
	key, err := json.Marshal([]any{namespaceScope(ctx), shortID})
	if err != nil {
		var empty PublicTopic
		return empty, err
	}
	return apicache.Read(ctx, s.cache, "public:Topic:"+string(key), 30*time.Second, func(c context.Context) (PublicTopic, error) {
		return s.uncachedTopic(withCallerNamespace(c, ctx), shortID)
	})
}

// Archive caches a namespace-scoped public read; publication mutations invalidate it before refetch.
func (s *Service) Archive(ctx context.Context, filter ArchiveFilter, page int) (PublicPage, error) {
	key, err := json.Marshal([]any{namespaceScope(ctx), filter, page})
	if err != nil {
		var empty PublicPage
		return empty, err
	}
	return apicache.Read(ctx, s.cache, "public:Archive:"+string(key), 30*time.Second, func(c context.Context) (PublicPage, error) {
		return s.uncachedArchive(withCallerNamespace(c, ctx), filter, page)
	})
}

// Day caches a namespace-scoped public read; publication mutations invalidate it before refetch.
func (s *Service) Day(ctx context.Context, day time.Time, page int) (PublicPage, error) {
	key, err := json.Marshal([]any{namespaceScope(ctx), day, page})
	if err != nil {
		var empty PublicPage
		return empty, err
	}
	return apicache.Read(ctx, s.cache, "public:Day:"+string(key), 30*time.Second, func(c context.Context) (PublicPage, error) {
		return s.uncachedDay(withCallerNamespace(c, ctx), day, page)
	})
}

// Sitemap caches a namespace-scoped public read; publication mutations invalidate it before refetch.
func (s *Service) Sitemap(ctx context.Context) ([]PublicSitemapEntry, error) {
	key, err := json.Marshal([]any{namespaceScope(ctx)})
	if err != nil {
		var empty []PublicSitemapEntry
		return empty, err
	}
	return apicache.Read(ctx, s.cache, "public:Sitemap:"+string(key), 30*time.Second, func(c context.Context) ([]PublicSitemapEntry, error) {
		return s.uncachedSitemap(withCallerNamespace(c, ctx))
	})
}

// TodayStats caches a namespace-scoped public read; publication mutations invalidate it before refetch.
func (s *Service) TodayStats(ctx context.Context) (PublicSourceStats, error) {
	key, err := json.Marshal([]any{namespaceScope(ctx), s.now().In(vietnam).Format("2006-01-02")})
	if err != nil {
		var empty PublicSourceStats
		return empty, err
	}
	return apicache.Read(ctx, s.cache, "public:TodayStats:"+string(key), 30*time.Second, func(c context.Context) (PublicSourceStats, error) {
		return s.uncachedTodayStats(withCallerNamespace(c, ctx))
	})
}

// SetAPICache disables the legacy RAM snapshot in favor of shared, invalidatable Redis result caching.
func (s *Service) SetAPICache(cache *apicache.Manager) { s.cache = cache }
