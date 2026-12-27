package publication

import (
	"cmp"
	"net/url"
	"slices"
	"strings"
	"unicode"

	"github.com/giakiet05/thesis/apps/server/internal/ranking"
)

// Facts are the inputs Visible needs about one topic.
type Facts struct {
	// Written is false until the topic has a summary; Rated until it has a risk level.
	Written       bool
	Rated         bool
	Hidden        bool
	Absorbed      bool
	Domain        *string
	Mode          Mode
	OpenTrendRisk *string
	HasOpenTrend  bool
	HadTrend      bool
}

// Decision is a placement plus a stable machine-readable reason shown to admins.
type Decision struct {
	Placement Placement `json:"placement"`
	Reason    string    `json:"reason"`
}

// Visible applies ADR-0046 section 7 to one topic: only topics that became a trend are ever public.
//
// Order matters: topics that are never public (hidden in admin, absorbed, hidden by an admin, never a trend)
// come first. A topic without content or risk level (the LLM is off or failed) waits for an admin while it is
// hot, because nothing has checked it. A topic whose trend ended goes to the archive; a topic with an open
// trend is ranked unless it needs review (Drama, HIGH risk). An admin approval skips every review.
//
// @param facts the topic's content, admin and trend state.
// @param rules the current public site rules.
// @returns the placement and the reason code.
func Visible(facts Facts, rules Rules) Decision {
	switch {
	case facts.Hidden:
		return Decision{PlacementHidden, "hidden_in_admin"}
	case facts.Absorbed:
		return Decision{PlacementHidden, "absorbed"}
	case facts.Mode == ModeHidden:
		return Decision{PlacementHidden, "hidden_by_admin"}
	case !facts.HadTrend && !facts.HasOpenTrend:
		return Decision{PlacementHidden, "no_trend"}
	case !facts.HasOpenTrend && !facts.Written && facts.Mode != ModeApproved:
		return Decision{PlacementHidden, "unanalyzed"}
	case !facts.HasOpenTrend && rules.ArchiveEnabled:
		return Decision{PlacementArchiveOnly, "trend_ended"}
	case !facts.HasOpenTrend:
		return Decision{PlacementHidden, "trend_ended"}
	case facts.Mode == ModeApproved:
		return Decision{PlacementRanked, "approved"}
	case !facts.Written:
		return Decision{PlacementPending, "unanalyzed"}
	case !facts.Rated:
		return Decision{PlacementPending, "risk_unknown"}
	case facts.Domain != nil && *facts.Domain == DomainDrama:
		return Decision{PlacementPending, "drama_review"}
	case facts.OpenTrendRisk != nil && *facts.OpenTrendRisk == "HIGH" && rules.HighRisk == HighRiskHide:
		return Decision{PlacementHidden, "high_risk_auto_hidden"}
	case facts.OpenTrendRisk != nil && *facts.OpenTrendRisk == "HIGH" && rules.HighRisk == HighRiskQueue:
		return Decision{PlacementPending, "high_risk_review"}
	}
	return Decision{PlacementRanked, "rules"}
}

// RankEntry is one topic's position in the "Hot nhất" ranking.
type RankEntry struct {
	TopicID      string
	Rank         int
	PreviousRank *int
	Score        float64
}

// order ranks the listed topics by score, best first; ties by posts of the last 24 hours, then topic ID.
// Every topic counts for the peaks, listed or not, so a score is the same number here and in the admin console.
func order(topics map[string]ranking.Activity, listed func(id string) bool) []RankEntry {
	peaks := ranking.PeaksOf(topics)
	entries := make([]RankEntry, 0, len(topics))
	for id, activity := range topics {
		if listed(id) {
			entries = append(entries, RankEntry{TopicID: id, Score: ranking.Score(activity, peaks)})
		}
	}
	slices.SortFunc(entries, func(a, b RankEntry) int {
		return cmp.Or(cmp.Compare(b.Score, a.Score), cmp.Compare(topics[b.TopicID].Recent, topics[a.TopicID].Recent), cmp.Compare(a.TopicID, b.TopicID))
	})
	for index := range entries {
		entries[index].Rank = index + 1
	}
	return entries
}

// RankHot orders topics by the trend score and compares with the previous evaluation.
//
// Every listed topic is ranked, a trend with no posts in the latest window included. A topic with no posts in the
// previous evaluation has no PreviousRank (shown as "new").
//
// @param current activity of every topic with an open trend at the latest evaluation.
// @param previous the same topics at the previous evaluation (may be empty).
// @param listed whether a topic is on the ranking; the others only set the scale of the score.
// @returns the entries, best first.
func RankHot(current, previous map[string]ranking.Activity, listed func(id string) bool) []RankEntry {
	seen := func(id string) bool { return listed(id) && previous[id].Recent > 0 }
	previousRank := map[string]int{}
	for _, entry := range order(previous, seen) {
		previousRank[entry.TopicID] = entry.Rank
	}
	entries := order(current, listed)
	for index := range entries {
		if rank, ok := previousRank[entries[index].TopicID]; ok {
			entries[index].PreviousRank = &rank
		}
	}
	return entries
}

// ShortIDLength is how many hex characters of the topic UUID appear in public URLs.
const ShortIDLength = 8

// ShortID returns the URL id of a topic: its first ShortIDLength hex characters without dashes.
func ShortID(topicID string) string {
	compact := strings.ReplaceAll(strings.ToLower(topicID), "-", "")
	if len(compact) > ShortIDLength {
		return compact[:ShortIDLength]
	}
	return compact
}

// vietnameseBase maps every accented Vietnamese letter to its plain Latin base letter.
var vietnameseBase = func() map[rune]rune {
	groups := map[rune]string{
		'a': "àáảãạăằắẳẵặâầấẩẫậ", 'e': "èéẻẽẹêềếểễệ", 'i': "ìíỉĩị", 'o': "òóỏõọôồốổỗộơờớởỡợ",
		'u': "ùúủũụưừứửữự", 'y': "ỳýỷỹỵ", 'd': "đ",
	}
	table := map[rune]rune{}
	for base, letters := range groups {
		for _, letter := range letters {
			table[letter] = base
		}
	}
	return table
}()

// MaxSlugRunes bounds the slug part of a public URL.
const MaxSlugRunes = 80

// Slug turns a Vietnamese topic name into a lowercase ASCII URL segment, for example
// "Giá vàng nhẫn lập đỉnh" → "gia-vang-nhan-lap-dinh". Returns "chu-de" when nothing usable remains.
func Slug(name string) string {
	var builder strings.Builder
	dash := false
	for _, r := range strings.ToLower(name) {
		if base, ok := vietnameseBase[r]; ok {
			r = base
		}
		switch {
		case r < unicode.MaxASCII && (unicode.IsLetter(r) || unicode.IsDigit(r)):
			if dash && builder.Len() > 0 {
				builder.WriteByte('-')
			}
			builder.WriteRune(r)
			dash = false
		default:
			dash = true
		}
		if builder.Len() >= MaxSlugRunes {
			break
		}
	}
	slug := strings.Trim(builder.String(), "-")
	if slug == "" {
		return "chu-de"
	}
	return slug
}

// PublicChannel is the channel name a visitor may see for one evidence item.
//
// Press items show the outlet's host name. Social items show the author's display name. A minFollowers above zero
// hides the name of channels with fewer or unknown followers, which read "tài khoản công khai" (ADR-0046 section 9).
func PublicChannel(source, rawURL string, displayName *string, followers *int64, minFollowers int64) string {
	if source == "news" {
		if parsed, err := url.Parse(rawURL); err == nil && parsed.Hostname() != "" {
			return strings.TrimPrefix(parsed.Hostname(), "www.")
		}
		return "báo điện tử"
	}
	if displayName != nil && strings.TrimSpace(*displayName) != "" && (minFollowers <= 0 || followers != nil && *followers >= minFollowers) {
		return *displayName
	}
	return "tài khoản công khai"
}

// Interactions adds likes, comments, shares and reposts; views are excluded (plan v0.9.1 section 3.15).
// Returns nil when no counter was observed, so a missing metric is never shown as zero.
func Interactions(counters ...*int64) *int64 {
	var total int64
	seen := false
	for _, counter := range counters {
		if counter != nil {
			total += *counter
			seen = true
		}
	}
	if !seen {
		return nil
	}
	return &total
}

// PublicEntities keeps only entities that appear in the topic name or key events, so names of private
// people mentioned in passing are not published (public-web-plan open question 2).
func PublicEntities(entities []string, name string, keyEvents []string) []string {
	haystack := strings.ToLower(name + "\n" + strings.Join(keyEvents, "\n"))
	kept := []string{}
	for _, entity := range entities {
		if trimmed := strings.TrimSpace(entity); trimmed != "" && strings.Contains(haystack, strings.ToLower(trimmed)) {
			kept = append(kept, trimmed)
		}
	}
	return kept
}
