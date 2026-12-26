package publication

import (
	"math"
	"slices"
	"testing"
)

// scored is a topic whose engagement score rests on the given number of posts.
func scored(posts, channels, sources int64, score float64, scoredPosts int64) Activity {
	return Activity{Posts: posts, Channels: channels, Sources: sources, EngagementScore: &score, EngagementPosts: scoredPosts}
}

func TestPlace(t *testing.T) {
	for _, tc := range []struct {
		value   float64
		ordered []float64
		want    float64
	}{
		{1, []float64{1, 2, 3, 4, 5}, 0},
		{3, []float64{1, 2, 3, 4, 5}, 0.5},
		{5, []float64{1, 2, 3, 4, 5}, 1},
		{0, []float64{0, 0, 0, 9, 9}, 0.25},
		{7, []float64{7, 7}, 0.5},
		{7, []float64{7}, 0.5},
	} {
		if got := place(tc.value, tc.ordered); got != tc.want {
			t.Errorf("place(%v, %v) = %v, want %v", tc.value, tc.ordered, got, tc.want)
		}
	}
}

func TestHotScoresWeighThreeParts(t *testing.T) {
	scores := hotScores(map[string]Activity{
		"most-posts":      scored(100, 10, 2, 0.1, 50),
		"best-engagement": scored(50, 10, 2, 0.9, 50),
		"widest":          scored(10, 90, 5, 0.5, 50),
	})
	// Two topics tie on sources and channels, so each is placed at 0.25 there.
	want := map[string]float64{"most-posts": 0.5 + 0.25*0.25, "best-engagement": 0.5*0.5 + 0.25 + 0.25*0.25, "widest": 0.25*0.5 + 0.25}
	for id, score := range want {
		if math.Abs(scores[id]-score) > 1e-9 {
			t.Errorf("score of %s = %v, want %v", id, scores[id], score)
		}
	}
}

func TestTopicsWithoutEngagementKeepTheirPlace(t *testing.T) {
	few := scored(80, 40, 3, 0, minEngagementPosts-1)
	enough := scored(80, 40, 3, 0, minEngagementPosts)
	others := func(topic Activity) map[string]Activity {
		return map[string]Activity{"topic": topic, "a": scored(120, 60, 4, 0.5, 30), "b": scored(40, 20, 2, 0.6, 30)}
	}
	press := Activity{Posts: 80, Channels: 40, Sources: 3}
	// In the middle on both parts, so exactly in the middle overall: no engagement is not the worst engagement.
	if got := hotScores(others(press))["topic"]; got != 0.5 {
		t.Errorf("press topic = %v, want 0.5", got)
	}
	if got := hotScores(others(few))["topic"]; got != 0.5 {
		t.Errorf("%d scored posts = %v, want them ignored", minEngagementPosts-1, got)
	}
	if got := hotScores(others(enough))["topic"]; got != 0.375 {
		t.Errorf("%d scored posts = %v, want 0.375", minEngagementPosts, got)
	}
}

func TestRankHot(t *testing.T) {
	entries := RankHot(
		map[string]Activity{"a": active(10), "b": active(30), "c": active(10), "d": {}, "e": active(5)},
		map[string]Activity{"a": active(40), "b": active(20), "d": {}, "e": active(1)})
	ids := []string{}
	for _, e := range entries {
		ids = append(ids, e.TopicID)
	}
	if !slices.Equal(ids, []string{"b", "a", "c", "e", "d"}) {
		t.Fatalf("order = %v, want b a c e d (ties by id, a trend with zero posts last)", ids)
	}
	if entries[0].Rank != 1 || entries[0].PreviousRank == nil || *entries[0].PreviousRank != 2 {
		t.Fatalf("b = %+v, want rank 1 from 2", entries[0])
	}
	if entries[1].PreviousRank == nil || *entries[1].PreviousRank != 1 {
		t.Fatalf("a previous rank = %v, want 1", entries[1].PreviousRank)
	}
	if entries[2].PreviousRank != nil || entries[4].PreviousRank != nil {
		t.Fatalf("c is new and d had no posts, previous ranks = %v, %v", entries[2].PreviousRank, entries[4].PreviousRank)
	}
	if got := RankHot(map[string]Activity{"x": active(2)}, nil); len(got) != 1 || got[0].PreviousRank != nil {
		t.Fatalf("single evaluation = %+v", got)
	}
	if got := RankHot(map[string]Activity{}, nil); len(got) != 0 {
		t.Fatalf("empty = %+v", got)
	}
}

func TestRankHotTiesFallBackToPosts(t *testing.T) {
	// Both score 0.5: x leads on posts, y on coverage and engagement by the same weight.
	entries := RankHot(map[string]Activity{"y": scored(10, 90, 5, 0.9, 50), "x": scored(100, 10, 2, 0.1, 50)}, nil)
	if entries[0].TopicID != "x" {
		t.Fatalf("order = %+v, want more posts first on equal scores", entries)
	}
}

func TestBothRanksUseOneFormula(t *testing.T) {
	topics := map[string]Activity{"a": scored(100, 10, 2, 0.1, 50), "b": scored(90, 60, 4, 0.9, 50), "c": {Posts: 95, Channels: 30, Sources: 1}}
	for _, entry := range RankHot(topics, topics) {
		if entry.PreviousRank == nil || *entry.PreviousRank != entry.Rank {
			t.Fatalf("%s = %d from %v, want no change on equal numbers", entry.TopicID, entry.Rank, entry.PreviousRank)
		}
	}
}
