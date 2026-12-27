package publication

import (
	"errors"
	"slices"
	"strings"
	"testing"

	"github.com/giakiet05/thesis/apps/server/internal/ranking"
)

func ptr[T any](value T) *T { return &value }

func TestVisible(t *testing.T) {
	rules := DefaultRules()
	queueRules := rules
	queueRules.HighRisk = HighRiskQueue
	hideRules := rules
	hideRules.HighRisk = HighRiskHide
	noArchive := rules
	noArchive.ArchiveEnabled = false
	base := Facts{Written: true, Rated: true, Mode: ModeAuto, HasOpenTrend: true, HadTrend: true}
	with := func(change func(*Facts)) Facts { facts := base; change(&facts); return facts }
	cases := []struct {
		name   string
		facts  Facts
		rules  Rules
		want   Placement
		reason string
	}{
		{"open trend is ranked", base, rules, PlacementRanked, "rules"},
		{"topic that never trended is hidden", with(func(f *Facts) { f.HasOpenTrend = false; f.HadTrend = false }), rules, PlacementHidden, "no_trend"},
		{"approval does not publish a topic that never trended", with(func(f *Facts) { f.HasOpenTrend = false; f.HadTrend = false; f.Mode = ModeApproved }), rules, PlacementHidden, "no_trend"},
		{"ended trend goes to the archive", with(func(f *Facts) { f.HasOpenTrend = false }), rules, PlacementArchiveOnly, "trend_ended"},
		{"ended trend without archive", with(func(f *Facts) { f.HasOpenTrend = false }), noArchive, PlacementHidden, "trend_ended"},
		{"unwritten topic waits while hot", with(func(f *Facts) { f.Written, f.Rated = false, false }), rules, PlacementPending, "unanalyzed"},
		{"unrated topic waits while hot", with(func(f *Facts) { f.Rated = false }), rules, PlacementPending, "risk_unknown"},
		{"approval publishes an unwritten topic", with(func(f *Facts) { f.Written, f.Rated, f.Mode = false, false, ModeApproved }), rules, PlacementRanked, "approved"},
		{"unwritten topic never reaches the archive", with(func(f *Facts) { f.Written, f.Rated, f.HasOpenTrend = false, false, false }), rules, PlacementHidden, "unanalyzed"},
		{"approved topic stays in the archive", with(func(f *Facts) { f.Written, f.Rated, f.HasOpenTrend, f.Mode = false, false, false, ModeApproved }), rules, PlacementArchiveOnly, "trend_ended"},
		{"hidden in admin wins over approval", with(func(f *Facts) { f.Hidden = true; f.Mode = ModeApproved }), rules, PlacementHidden, "hidden_in_admin"},
		{"absorbed topic is hidden", with(func(f *Facts) { f.Absorbed = true }), rules, PlacementHidden, "absorbed"},
		{"admin hide", with(func(f *Facts) { f.Mode = ModeHidden }), rules, PlacementHidden, "hidden_by_admin"},
		{"approval beats drama and risk", with(func(f *Facts) {
			f.Mode = ModeApproved
			f.Domain = ptr(DomainDrama)
			f.OpenTrendRisk = ptr("HIGH")
		}), rules, PlacementRanked, "approved"},
		{"drama always waits", with(func(f *Facts) { f.Domain = ptr(DomainDrama); f.OpenTrendRisk = ptr("LOW") }), rules, PlacementPending, "drama_review"},
		{"high risk publishes by default", with(func(f *Facts) { f.OpenTrendRisk = ptr("HIGH") }), rules, PlacementRanked, "rules"},
		{"high risk waits when policy queues", with(func(f *Facts) { f.OpenTrendRisk = ptr("HIGH") }), queueRules, PlacementPending, "high_risk_review"},
		{"high risk hidden when policy says so", with(func(f *Facts) { f.OpenTrendRisk = ptr("HIGH") }), hideRules, PlacementHidden, "high_risk_auto_hidden"},
		{"medium risk follows rules", with(func(f *Facts) { f.OpenTrendRisk = ptr("MEDIUM") }), rules, PlacementRanked, "rules"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got := Visible(tc.facts, tc.rules)
			if got.Placement != tc.want || got.Reason != tc.reason {
				t.Fatalf("Visible() = %+v, want %s/%s", got, tc.want, tc.reason)
			}
		})
	}
}

func TestRankHot(t *testing.T) {
	posts := func(counts map[string]int64) map[string]ranking.Activity {
		activities := map[string]ranking.Activity{}
		for id, count := range counts {
			activities[id] = ranking.Activity{Recent: count, Posts: count}
		}
		return activities
	}
	all := func(string) bool { return true }
	entries := RankHot(posts(map[string]int64{"a": 10, "b": 30, "c": 10, "d": 0, "e": 5}), posts(map[string]int64{"a": 40, "b": 20, "d": 0, "e": 1}), all)
	ids := []string{}
	for _, e := range entries {
		ids = append(ids, e.TopicID)
	}
	if !slices.Equal(ids, []string{"b", "a", "c", "e", "d"}) {
		t.Fatalf("order = %v, want b a c e d (ties by id, a trend with zero items last)", ids)
	}
	if entries[0].Rank != 1 || entries[0].Score != 100 || entries[0].PreviousRank == nil || *entries[0].PreviousRank != 2 {
		t.Fatalf("b = %+v, want rank 1 from 2", entries[0])
	}
	if entries[1].PreviousRank == nil || *entries[1].PreviousRank != 1 {
		t.Fatalf("a previous rank = %v, want 1", entries[1].PreviousRank)
	}
	if entries[2].PreviousRank != nil || entries[4].PreviousRank != nil {
		t.Fatalf("c is new and d had no posts, previous ranks = %v %v", entries[2].PreviousRank, entries[4].PreviousRank)
	}
	if got := RankHot(posts(map[string]int64{"x": 2}), nil, all); len(got) != 1 || got[0].PreviousRank != nil {
		t.Fatalf("single evaluation = %+v", got)
	}
	if got := RankHot(nil, nil, all); len(got) != 0 {
		t.Fatalf("empty = %+v", got)
	}
}

func TestRankHotReadsAllThreeParts(t *testing.T) {
	big, small := int64(1_200_000), int64(400)
	entries := RankHot(map[string]ranking.Activity{
		"fresh": {Recent: 80, Posts: 85, Interactions: &small},
		"large": {Recent: 70, Posts: 900, Interactions: &big},
	}, nil, func(string) bool { return true })
	if entries[0].TopicID != "large" || entries[0].Score <= entries[1].Score {
		t.Fatalf("entries = %+v, want the larger story first although it has fewer posts today", entries)
	}
}

func TestRankHotMeasuresAgainstUnlistedTrends(t *testing.T) {
	topics := map[string]ranking.Activity{"waiting": {Recent: 500, Posts: 900}, "shown": {Recent: 50, Posts: 90}}
	entries := RankHot(topics, topics, func(id string) bool { return id != "waiting" })
	want := ranking.Score(topics["shown"], ranking.PeaksOf(topics))
	if len(entries) != 1 || entries[0].Rank != 1 || *entries[0].PreviousRank != 1 || entries[0].Score != want || want >= 100 {
		t.Fatalf("entries = %+v, want only the listed trend, first, with score %v", entries, want)
	}
}

func TestSlugAndShortID(t *testing.T) {
	cases := map[string]string{
		"Giá vàng nhẫn lập đỉnh":          "gia-vang-nhan-lap-dinh",
		"Mưa lớn gây ngập TP.HCM":         "mua-lon-gay-ngap-tp-hcm",
		"Đội tuyển Việt Nam – U23 (2026)": "doi-tuyen-viet-nam-u23-2026",
		"  ***  ":              "chu-de",
		"ẢNH THẺ THẬP NIÊN 90": "anh-the-thap-nien-90",
	}
	for name, want := range cases {
		if got := Slug(name); got != want {
			t.Errorf("Slug(%q) = %q, want %q", name, got, want)
		}
	}
	if got := len(Slug(strings.Repeat("a b c ", 1) + "a b c d e f g h i j k l m n o p q r s t u v w x y z a b c d e f g h i j k l m n o p q r s t u v w x y z")); got > MaxSlugRunes+1 {
		t.Errorf("slug length %d exceeds %d", got, MaxSlugRunes)
	}
	if got := ShortID("1A2B3C4D-5e6f-7a8b-9c0d-0e1f2a3b4c5d"); got != "1a2b3c4d" {
		t.Errorf("ShortID = %q", got)
	}
	if !ValidShortID("1a2b3c4d") || ValidShortID("1a2b3c4") || ValidShortID("1a2b3c4z") || ValidShortID("../etc/x") {
		t.Error("ValidShortID accepts or rejects the wrong values")
	}
}

func TestPublicChannel(t *testing.T) {
	minFollowers := int64(100_000)
	if got := PublicChannel("news", "https://www.vnexpress.net/a.html", nil, nil, minFollowers); got != "vnexpress.net" {
		t.Errorf("news = %q", got)
	}
	if got := PublicChannel("tiktok", "https://tiktok.com/x", ptr("Kênh lớn"), ptr(int64(250_000)), minFollowers); got != "Kênh lớn" {
		t.Errorf("large channel = %q", got)
	}
	for _, followers := range []*int64{nil, ptr(int64(99_999))} {
		if got := PublicChannel("facebook", "https://facebook.com/x", ptr("Nguyễn Văn A"), followers, minFollowers); got != "tài khoản công khai" {
			t.Errorf("small or unknown account = %q", got)
		}
		if got := PublicChannel("facebook", "https://facebook.com/x", ptr("Nguyễn Văn A"), followers, DefaultRules().ChannelNameMinFollowers); got != "Nguyễn Văn A" {
			t.Errorf("default rules = %q, want the channel's name", got)
		}
	}
}

func TestInteractionsAndEntities(t *testing.T) {
	if Interactions(nil, nil) != nil {
		t.Error("missing metrics must stay unknown, not zero")
	}
	if got := Interactions(ptr(int64(5)), nil, ptr(int64(2)), ptr(int64(0))); got == nil || *got != 7 {
		t.Errorf("Interactions = %v", got)
	}
	kept := PublicEntities([]string{"TP.HCM", "Nguyễn Văn A", " Bình Thạnh ", ""}, "Mưa lớn gây ngập TP.HCM", []string{"Ngập sâu ở Bình Thạnh"})
	if !slices.Equal(kept, []string{"TP.HCM", "Bình Thạnh"}) {
		t.Errorf("PublicEntities = %v", kept)
	}
}

func TestRulesValidate(t *testing.T) {
	if err := DefaultRules().Validate(); err != nil {
		t.Fatalf("defaults invalid: %v", err)
	}
	for _, rules := range []Rules{{HighRisk: "MAYBE"}, {HighRisk: HighRiskHide, ChannelNameMinFollowers: -5}} {
		if err := rules.Validate(); !errors.Is(err, ErrInvalidRules) {
			t.Errorf("Validate(%+v) = %v, want ErrInvalidRules", rules, err)
		}
	}
}

func TestTopicRecordName(t *testing.T) {
	topic := TopicRecord{Name: "Giá vàng tăng"}
	if topic.DisplayName() != "Giá vàng tăng" || topic.Written() {
		t.Fatalf("topic = %q written %t", topic.DisplayName(), topic.Written())
	}
	topic.NameOverride, topic.Summary = ptr(" "), ptr(" ")
	if topic.DisplayName() != "Giá vàng tăng" || topic.Written() {
		t.Fatalf("blank override = %q written %t", topic.DisplayName(), topic.Written())
	}
	topic.NameOverride, topic.Summary = ptr("Giá vàng nhẫn lập đỉnh"), ptr("Tóm tắt")
	if topic.DisplayName() != "Giá vàng nhẫn lập đỉnh" || !topic.Written() {
		t.Fatalf("overridden topic = %q written %t", topic.DisplayName(), topic.Written())
	}
}
