package publication

import (
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"slices"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"github.com/giakiet05/thesis/apps/server/internal/apicache"
	"github.com/giakiet05/thesis/apps/server/internal/ranking"
	"github.com/giakiet05/thesis/apps/server/internal/storyevents"
)

// vietnam is the site's calendar zone; Vietnam has no daylight saving, so a fixed offset is exact and needs no tzdata.
var vietnam = time.FixedZone("ICT", 7*60*60)

// Tunables of the public views.
const (
	snapshotTTL     = 60 * time.Second
	rankingLimit    = 200
	pageSize        = 20
	postsPerSource  = 3
	evidenceLimit   = 5 * postsPerSource // five platforms
	relatedLimit    = 3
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
	// posts24h counts the posts of the 24 hours before the latest evaluation; nil when the topic was not in it.
	posts24h *int64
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
		e := &entry{topic: topic, trends: byTopic[topic.ID]}
		if activity, ok := evals.Current[topic.ID]; ok {
			e.posts24h = &activity.Recent
		}
		for i := range e.trends {
			if e.latest == nil {
				e.latest = &e.trends[i]
			}
			if e.open == nil && e.trends[i].IsOpen() {
				e.open = &e.trends[i]
			}
		}
		facts := Facts{Written: topic.Written(), Rated: topic.Risk != nil, Hidden: topic.Hidden, Absorbed: topic.AbsorbedInto != nil, Domain: topic.Domain,
			Mode: ModeOf(topic.Publication), HasOpenTrend: e.open != nil, HadTrend: len(e.trends) > 0,
			OpenTrendRisk: topic.Risk}
		e.decision = Visible(facts, rules)
		snap.entries = append(snap.entries, e)
		snap.byID[topic.ID] = e
		short := ShortID(topic.ID)
		// Two topics sharing a short id: the most recently seen one owns the URL.
		if other, taken := snap.byShort[short]; !taken || topic.LastSeenAt.After(other.topic.LastSeenAt) {
			snap.byShort[short] = e
		}
	}
	current, previous := map[string]ranking.Activity{}, map[string]ranking.Activity{}
	for _, e := range snap.entries {
		if e.open != nil {
			current[e.topic.ID] = e.activity()
			if before, ok := evals.Previous[e.topic.ID]; ok {
				previous[e.topic.ID] = before
			}
		}
	}
	for _, ranked := range RankHot(current, previous, func(id string) bool { return snap.byID[id].decision.Placement == PlacementRanked }) {
		e := snap.byID[ranked.TopicID]
		e.rank = &ranked
		snap.ranked = append(snap.ranked, e)
	}
	// Pinned topics lead the list but keep their numeric rank.
	slices.SortStableFunc(snap.ranked, func(a, b *entry) int {
		return cmp.Compare(boolRank(!isPinned(a)), boolRank(!isPinned(b)))
	})
	return snap, nil
}

// activity is what the ranking reads about the entry now: the numbers its card shows, so a reader can check the order.
func (e *entry) activity() ranking.Activity {
	activity := ranking.Activity{Recent: e.hot(), Posts: e.totalItems()}
	if e.topic.Engagement != nil {
		activity.Interactions = e.topic.Engagement.InteractionsTotal
	}
	return activity
}

// score is the entry's trend score, zero when it is not ranked.
func (e *entry) score() float64 {
	if e.rank == nil {
		return 0
	}
	return e.rank.Score
}

// hot is the entry's 24-hour post count, zero when it was not part of the latest evaluation.
func (e *entry) hot() int64 {
	if e.posts24h == nil {
		return 0
	}
	return *e.posts24h
}

// compareFeatured orders entries for the ranking and the default archive order: topics with an open trend first,
// then the trend score, posts of the last 24 hours, latest activity and topic ID.
func compareFeatured(a, b *entry) int {
	return cmp.Or(cmp.Compare(boolRank(a.open == nil), boolRank(b.open == nil)), cmp.Compare(b.score(), a.score()),
		cmp.Compare(b.hot(), a.hot()),
		b.topic.LastSeenAt.Compare(a.topic.LastSeenAt), cmp.Compare(a.topic.ID, b.topic.ID))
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

// totalItems counts every post of the topic. Sources only count its latest cluster, so the larger of the
// recorded totals is the one that covers the topic's whole life.
func (e *entry) totalItems() int64 {
	var total int64
	for _, posts := range e.topic.Sources {
		total += posts
	}
	if e.topic.Engagement != nil {
		total = max(total, e.topic.Engagement.PostsTotal)
	}
	if e.topic.Dynamics != nil {
		total = max(total, e.topic.Dynamics.Posts)
	}
	return max(total, e.hot())
}

// card builds the public card of an entry.
func (e *entry) card() PublicTopicCard {
	name := e.topic.DisplayName()
	card := PublicTopicCard{ShortID: ShortID(e.topic.ID), Slug: Slug(name), Name: name, Domain: e.topic.Domain, Pinned: isPinned(e),
		Items: e.totalItems(), Items24h: e.posts24h, Sentiment: e.topic.Sentiment, Risk: e.topic.Risk, Sources: e.topic.Sources, Engagement: e.topic.Engagement,
		LastSeenAt: timeText(e.topic.LastSeenAt), Development: e.topic.Development, Summary: e.topic.Summary}
	if e.rank != nil {
		rank := e.rank.Rank
		card.Rank, card.PreviousRank, card.Score = &rank, e.rank.PreviousRank, &e.rank.Score
	}
	switch {
	case e.open != nil:
		card.Trend = &PublicTrendBadge{Status: e.open.Status, Number: len(e.trends), StartedAt: timeText(e.open.StartedAt)}
	case e.latest != nil:
		ended := e.latest.End()
		card.EndedAt = optionalTime(&ended)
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

// maxMergeHops bounds the chain followed when a surviving topic was itself merged later.
const maxMergeHops = 10

// mergedInto follows merges to the topic that survives; nil when the chain leaves the snapshot or is too long.
func (s *snapshot) mergedInto(e *entry) *entry {
	for range maxMergeHops {
		if e.topic.AbsorbedInto == nil {
			return e
		}
		next, found := s.byID[*e.topic.AbsorbedInto]
		if !found {
			return nil
		}
		e = next
	}
	return nil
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
		if target := snap.mergedInto(e); target != nil && target.decision.Placement.IsPublic() {
			link := target.link()
			return PublicTopic{RedirectTo: &link}, nil
		}
		return PublicTopic{}, ErrTopicNotFound
	}
	if !e.decision.Placement.IsPublic() {
		return PublicTopic{}, ErrTopicNotFound
	}
	page := PublicTopic{PublicTopicCard: e.card(), CreatedAt: timeText(e.topic.CreatedAt), StoryEvents: []PublicStoryEvent{},
		Timeline: []PublicTimelineStep{}, RiskReason: e.topic.RiskReason, Guidance: e.topic.Guidance, Dynamics: e.topic.Dynamics, Trends: trendPeriods(e), Daily: []PublicDailyCount{},
		Lifecycle: []PublicLifecyclePoint{}, Evidence: []PublicEvidence{}, Comments: []PublicComment{}, Related: related(snap, e), Facets: []PublicFacet{}}
	texts := make([]string, 0, len(e.topic.Events))
	for _, event := range e.topic.Events {
		page.StoryEvents = append(page.StoryEvents, PublicStoryEvent{Date: event.Date, Text: event.Text, Major: event.Major, FirstSeenAt: timeText(event.FirstSeenAt)})
		texts = append(texts, event.Text)
	}
	page.Entities = PublicEntities(e.topic.Entities, page.Name, texts)
	documents := make([]string, 0, len(e.topic.SelectedPosts)+len(e.topic.DocumentIDs))
	titles := map[string]string{}
	for _, post := range e.topic.SelectedPosts {
		documents = append(documents, post.DocumentID)
		titles[post.DocumentID] = post.DisplayTitle
	}
	// The posts the LLM picked come first; social posts without a title show the one it wrote.
	evidence, err := s.store.Evidence(ctx, documents, evidenceLimit)
	if err != nil {
		return PublicTopic{}, err
	}
	for i, post := range evidence {
		if title := titles[post.DocumentID]; title != "" && (post.Title == nil || strings.TrimSpace(*post.Title) == "") {
			evidence[i].Title = &title
		}
	}
	documents = append(documents, e.topic.DocumentIDs...)
	if len(evidence) == 0 {
		candidates, err := s.store.Evidence(ctx, documents, evidenceLimit*3)
		if err != nil {
			return PublicTopic{}, err
		}
		terms := []string{}
		if e.topic.Subject != nil {
			terms = append(terms, *e.topic.Subject)
		}
		// Nobody checked these posts, so every platform shows only its best match.
		evidence = groupBySource(rankAndFilterEvidence(candidates, page.Name, page.Entities, terms, texts, len(candidates)), 1)
	}
	evidence = groupBySource(evidence, postsPerSource)
	for _, item := range evidence {
		page.Evidence = append(page.Evidence, publicEvidence(item, snap.rules))
	}
	if page.Facets, err = s.facets(ctx, e.topic, titles, snap.rules); err != nil {
		return PublicTopic{}, err
	}
	if reader, ok := s.store.(commentReader); ok {
		comments, err := reader.TopComments(ctx, documents, 6)
		if err != nil {
			return PublicTopic{}, err
		}
		page.Comments = comments
	}
	if reader, ok := s.store.(detailReader); ok {
		if page.Daily, err = reader.DailyCounts(ctx, e.topic.ID); err != nil {
			return PublicTopic{}, err
		}
		if page.Lifecycle, err = reader.LifecycleSeries(ctx, e.topic.ID); err != nil {
			return PublicTopic{}, err
		}
		if page.Timeline, err = reader.Timeline(ctx, e.topic.ID); err != nil {
			return PublicTopic{}, err
		}
		editTimeline(page.Timeline, e.topic.EventEdits)
	}
	return page, nil
}

// publicEvidence converts a stored post for readers.
func publicEvidence(item EvidenceRecord, rules Rules) PublicEvidence {
	return PublicEvidence{Title: item.Title, Source: item.Source, URL: item.URL, PublishedAt: item.PublishedAt,
		Channel:      PublicChannel(item.Source, item.URL, item.DisplayName, item.Followers, rules.ChannelNameMinFollowers),
		Interactions: Interactions(item.Likes, item.Comments, item.Shares, item.Reposts)}
}

// facets returns the parts of a topic with their posts.
//
// Parameters:
//   - titles: titles the LLM wrote for posts it picked, per document; other posts without one show how their text starts.
func (s *Service) facets(ctx context.Context, topic TopicRecord, titles map[string]string, rules Rules) ([]PublicFacet, error) {
	documents := []string{}
	for _, facet := range topic.Facets {
		documents = append(documents, facet.DocumentIDs...)
	}
	posts, err := s.store.Evidence(ctx, documents, len(documents))
	if err != nil {
		return nil, err
	}
	byDocument := make(map[string]EvidenceRecord, len(posts))
	for _, post := range posts {
		if post.Title == nil || strings.TrimSpace(*post.Title) == "" {
			title := titles[post.DocumentID]
			if title == "" {
				title = textStart(post.AnalysisText)
			}
			post.Title = &title
		}
		byDocument[post.DocumentID] = post
	}
	facets := make([]PublicFacet, 0, len(topic.Facets))
	for _, facet := range topic.Facets {
		view := PublicFacet{Name: facet.Name, Summary: *facet.Summary, Posts: facet.Size, Share: facet.Share, New24h: facet.New24h, Evidence: []PublicEvidence{}}
		for _, document := range facet.DocumentIDs {
			if post, ok := byDocument[document]; ok {
				view.Evidence = append(view.Evidence, publicEvidence(post, rules))
			}
		}
		facets = append(facets, view)
	}
	return facets, nil
}

// titleRunes bounds a title made from the text of a post.
const titleRunes = 100

// textStart returns the first words of a text on one line, cut at a word.
func textStart(text string) string {
	words := strings.Fields(text)
	title := ""
	for _, word := range words {
		if len([]rune(title))+1+len([]rune(word)) > titleRunes {
			return title + "…"
		}
		title = strings.TrimSpace(title + " " + word)
	}
	return title
}

// editTimeline applies the admin's edits to the developments of past analyses, which repeat the recorded text.
func editTimeline(steps []PublicTimelineStep, edits []storyevents.Edit) {
	for i := range steps {
		if steps[i].Development == nil {
			continue
		}
		for _, edit := range edits {
			if edit.OriginalText != *steps[i].Development {
				continue
			}
			if steps[i].Development = nil; !edit.Deleted {
				steps[i].Development = &edit.Text
			}
			break
		}
	}
}

// groupBySource keeps the first limit posts of every platform and puts the posts of one platform together, platforms
// in the order they first appear.
func groupBySource(records []EvidenceRecord, limit int) []EvidenceRecord {
	order, bySource := []string{}, map[string][]EvidenceRecord{}
	for _, record := range records {
		if _, seen := bySource[record.Source]; !seen {
			order = append(order, record.Source)
		}
		if len(bySource[record.Source]) < limit {
			bySource[record.Source] = append(bySource[record.Source], record)
		}
	}
	grouped := make([]EvidenceRecord, 0, len(records))
	for _, source := range order {
		grouped = append(grouped, bySource[source]...)
	}
	return grouped
}

// commentReader is optionally implemented by stores that read anonymized `item_comments` (plan v0.9.8 3.9).
type commentReader interface {
	TopComments(ctx context.Context, documentIDs []string, limit int) ([]PublicComment, error)
}

// detailReader is optionally implemented by stores that provide a topic's daily counts, activity curve and content history.
type detailReader interface {
	DailyCounts(ctx context.Context, topicID string) ([]PublicDailyCount, error)
	LifecycleSeries(ctx context.Context, topicID string) ([]PublicLifecyclePoint, error)
	Timeline(ctx context.Context, topicID string) ([]PublicTimelineStep, error)
}

// link is the public link of an entry.
func (e *entry) link() PublicTopicLink {
	name := e.topic.DisplayName()
	return PublicTopicLink{ShortID: ShortID(e.topic.ID), Slug: Slug(name), Name: name}
}

// trendPeriods lists every time the topic was hot, oldest first.
func trendPeriods(e *entry) []PublicTrendPeriod {
	result := make([]PublicTrendPeriod, 0, len(e.trends))
	for _, trend := range slices.Backward(e.trends) {
		period := PublicTrendPeriod{Number: len(result) + 1, Status: trend.Status, StartedAt: timeText(trend.StartedAt), PeakPosts: trend.PeakPosts, PeakAt: optionalTime(trend.PeakAt)}
		if !trend.IsOpen() {
			ended := trend.End()
			period.Status, period.EndedAt = statusEnded, optionalTime(&ended)
		}
		result = append(result, period)
	}
	return result
}

// related lists up to relatedLimit ranked topics that share a named entity with e, then topics of the same
// domain, hottest first in each group.
func related(snap *snapshot, e *entry) []PublicTopicLink {
	entities := map[string]bool{}
	for _, entity := range e.topic.Entities {
		entities[strings.ToLower(strings.TrimSpace(entity))] = true
	}
	shared, sameDomain := []*entry{}, []*entry{}
	for _, other := range snap.ranked {
		switch {
		case other == e:
		case slices.ContainsFunc(other.topic.Entities, func(entity string) bool { return entities[strings.ToLower(strings.TrimSpace(entity))] }):
			shared = append(shared, other)
		case e.topic.Domain != nil && other.topic.Domain != nil && *e.topic.Domain == *other.topic.Domain:
			sameDomain = append(sameDomain, other)
		}
	}
	slices.SortStableFunc(shared, compareFeatured)
	slices.SortStableFunc(sameDomain, compareFeatured)
	links := []PublicTopicLink{}
	for _, candidate := range append(shared, sameDomain...) {
		if len(links) == relatedLimit {
			break
		}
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
		start := e.latest.StartedAt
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
		if query != "" && !matchesArchiveQuery(e.topic, query) {
			continue
		}
		rows = append(rows, dated{e, card, start})
	}
	slices.SortStableFunc(rows, func(a, b dated) int {
		switch filter.Sort {
		case "recent":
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
		default: // "", "featured": the same order as the ranking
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

// matchesArchiveQuery checks whether a lowercased query appears in a topic's name, identity or entities.
func matchesArchiveQuery(topic TopicRecord, query string) bool {
	texts := append([]string{topic.DisplayName()}, topic.Entities...)
	for _, text := range []*string{topic.Subject, topic.Matter} {
		if text != nil {
			texts = append(texts, *text)
		}
	}
	return slices.ContainsFunc(texts, func(text string) bool { return strings.Contains(strings.ToLower(text), query) })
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
			if trend.StartedAt.Before(end) && !trend.End().Before(start) {
				active = append(active, e)
				break
			}
		}
	}
	slices.SortStableFunc(active, func(a, b *entry) int {
		return cmp.Or(cmp.Compare(b.totalItems(), a.totalItems()), cmp.Compare(a.topic.ID, b.topic.ID))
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
		Decision: e.decision, Publication: e.topic.Publication, Rank: card.Rank, PreviousRank: card.PreviousRank,
		Items: e.hot(), Sources: e.topic.Sources, Development: card.Development, Summary: card.Summary, LastSeenAt: card.LastSeenAt, Trend: card.Trend}
	if e.open != nil {
		row.OpenTrend = &AdminTrendInfo{ID: e.open.ID, Status: e.open.Status, Risk: e.topic.Risk}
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
		return s.uncachedAdminTopics(withCallerNamespace(c, ctx), view)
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
		return s.uncachedAdminTopic(withCallerNamespace(c, ctx), topicID)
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
		return s.uncachedSummary(withCallerNamespace(c, ctx))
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
			if e.open != nil && (oldest == nil || e.open.StartedAt.Before(*oldest)) {
				started := e.open.StartedAt
				oldest = &started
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
