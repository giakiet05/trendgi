package publication

import (
	"cmp"
	"math"
	"slices"
)

// Weights of the three parts of the ranking and the smallest number of posts an engagement score may rest on (ADR-0058).
const (
	freshnessWeight    = 0.50
	engagementWeight   = 0.25
	coverageWeight     = 0.25
	minEngagementPosts = 5
)

// Activity is what one topic did in the 24 hours before an evaluation; the ranking reads nothing else.
type Activity struct {
	Posts    int64
	Channels int64
	Sources  int64
	// EngagementScore averages how each post did among the posts of its source and age, 0 to 1. EngagementPosts is
	// how many posts it averages. Nil when no post had readable interactions or the run predates the score.
	EngagementScore *float64
	EngagementPosts int64
}

// engagement returns the topic's engagement score, or false when too few posts back it.
func (a Activity) engagement() (float64, bool) {
	if a.EngagementScore == nil || a.EngagementPosts < minEngagementPosts {
		return 0, false
	}
	return *a.EngagementScore, true
}

// RankEntry is one topic's position in the "Hot nhất" ranking.
type RankEntry struct {
	TopicID      string
	Rank         int
	PreviousRank *int
}

// place returns the share of the other values below value; equal values share the middle of their tie.
//
// @param value one of ordered.
// @param ordered the values compared, ascending.
// @returns 0 for the lowest value, 1 for the highest and 0.5 when there is nothing to compare with.
func place(value float64, ordered []float64) float64 {
	if len(ordered) < 2 {
		return 0.5
	}
	below, _ := slices.BinarySearch(ordered, value)
	upto := below
	for upto < len(ordered) && ordered[upto] == value {
		upto++
	}
	return (float64(below) + float64(upto-below-1)/2) / float64(len(ordered)-1)
}

// hotScores combines freshness (posts), engagement and coverage (sources and channels, half each) into one score.
//
// Each part is the topic's place among the topics given, so the parts share a scale. A topic without enough posts
// with interactions, such as one covered by the press, is scored on the other two parts instead of getting zero.
//
// @param topics the activity of every topic being ranked.
// @returns a score from 0 to 1 per topic, rounded so that equal scores compare equal.
func hotScores(topics map[string]Activity) map[string]float64 {
	var posts, sources, channels, engagement []float64
	for _, topic := range topics {
		posts = append(posts, float64(topic.Posts))
		sources = append(sources, float64(topic.Sources))
		channels = append(channels, float64(topic.Channels))
		if score, ok := topic.engagement(); ok {
			engagement = append(engagement, score)
		}
	}
	for _, values := range [][]float64{posts, sources, channels, engagement} {
		slices.Sort(values)
	}
	scores := make(map[string]float64, len(topics))
	for id, topic := range topics {
		coverage := (place(float64(topic.Sources), sources) + place(float64(topic.Channels), channels)) / 2
		total, weight := freshnessWeight*place(float64(topic.Posts), posts)+coverageWeight*coverage, freshnessWeight+coverageWeight
		if score, ok := topic.engagement(); ok {
			total, weight = total+engagementWeight*place(score, engagement), weight+engagementWeight
		}
		scores[id] = math.Round(total/weight*1e9) / 1e9
	}
	return scores
}

// orderHot returns the topic IDs best first: by score, then posts, then ID.
func orderHot(topics map[string]Activity) []string {
	scores := hotScores(topics)
	ids := make([]string, 0, len(topics))
	for id := range topics {
		ids = append(ids, id)
	}
	slices.SortFunc(ids, func(a, b string) int {
		return cmp.Or(cmp.Compare(scores[b], scores[a]), cmp.Compare(topics[b].Posts, topics[a].Posts), cmp.Compare(a, b))
	})
	return ids
}

// RankHot ranks topics and compares with the previous evaluation, which is ranked the same way.
//
// Every current topic is ranked, a trend with no posts in the latest window included. A topic with no posts in the
// previous evaluation has no PreviousRank (shown as "new").
//
// @param current activity per topic at the latest evaluation, already limited to eligible topics.
// @param previous the same topics at the previous evaluation (may be empty).
// @returns the entries, best first.
func RankHot(current, previous map[string]Activity) []RankEntry {
	seen := make(map[string]Activity, len(previous))
	for id, topic := range previous {
		if topic.Posts > 0 {
			seen[id] = topic
		}
	}
	previousRank := make(map[string]int, len(seen))
	for index, id := range orderHot(seen) {
		previousRank[id] = index + 1
	}
	entries := make([]RankEntry, 0, len(current))
	for index, id := range orderHot(current) {
		entry := RankEntry{TopicID: id, Rank: index + 1}
		if rank, ok := previousRank[id]; ok {
			entry.PreviousRank = &rank
		}
		entries = append(entries, entry)
	}
	return entries
}
