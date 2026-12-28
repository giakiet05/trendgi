package publication

import (
	"context"
	"strings"
	"testing"
)

func strPtr(s string) *string { return &s }
func i64Ptr(v int64) *int64   { return &v }

// TestRankAndFilterEvidenceDropsOffTopicPosts verifies mixed-cluster noise (such as the Bi Max case) is dropped.
func TestRankAndFilterEvidenceDropsOffTopicPosts(t *testing.T) {
	candidates := []EvidenceRecord{
		{ItemID: "off-1", Source: "news", URL: "https://example.com/1", Title: strPtr("Nữ cử nhân luật về quê làm trưởng thôn"), Likes: i64Ptr(500)},
		{ItemID: "off-2", Source: "facebook", URL: "https://example.com/2", Title: strPtr("Hoàn thành KPI 2026 không lấy chồng"), Likes: i64Ptr(900)},
		{ItemID: "on-1", Source: "youtube", URL: "https://example.com/3", Title: strPtr("Hoài Linh dẫn đầu đoàn nhà trai tại đám cưới diễn viên Bi Max"), Likes: i64Ptr(120)},
		{ItemID: "on-2", Source: "news", URL: "https://example.com/4", Title: strPtr("Đám cưới diễn viên Bi Max quy tụ nhiều nghệ sĩ"), Likes: i64Ptr(300)},
	}
	got := rankAndFilterEvidence(candidates, "Đám cưới diễn viên Bi Max", []string{"Bi Max", "Hoài Linh"}, []string{"đám cưới"}, nil, 5)
	if len(got) != 2 {
		t.Fatalf("expected 2 relevant posts, got %d: %+v", len(got), got)
	}
	if got[0].ItemID != "on-1" && got[0].ItemID != "on-2" {
		t.Fatalf("unexpected top post: %+v", got[0])
	}
}

// TestRankAndFilterEvidenceFallbackWhenNoMatches preserves candidates if no title/URL matches trend anchors.
func TestRankAndFilterEvidenceFallbackWhenNoMatches(t *testing.T) {
	candidates := []EvidenceRecord{
		{ItemID: "a", Source: "tiktok", URL: "https://tiktok.com/video/1"},
		{ItemID: "b", Source: "tiktok", URL: "https://tiktok.com/video/2"},
	}
	got := rankAndFilterEvidence(candidates, "Sự kiện đặc biệt", []string{"ABC"}, nil, nil, 1)
	if len(got) != 1 || got[0].ItemID != "a" {
		t.Fatalf("expected fallback to first candidate, got %+v", got)
	}
}

// TestRankAndFilterEvidenceScoresTitlelessCaptionsAndRejectsLoneYearMatches verifies plan v0.9.18 fallback filtering.
func TestRankAndFilterEvidenceScoresTitlelessCaptionsAndRejectsLoneYearMatches(t *testing.T) {
	candidates := []EvidenceRecord{
		{ItemID: "off-fb", Source: "facebook", URL: "https://facebook.com/trollbongda/1", AnalysisText: "Anh vẫn giữ phong độ ổn định :))", Likes: i64Ptr(50000)},
		{ItemID: "off-yt-year", Source: "youtube", URL: "https://youtube.com/watch?v=1", Title: strPtr("Lý Hoàng Nam thua trận chung kết tại ĐHTT 2026"), Likes: i64Ptr(20000)},
		{ItemID: "on-tt", Source: "tiktok", URL: "https://tiktok.com/@vtv9/video/1", AnalysisText: "Pickleball VTV Cup 2026 bước vào cuộc đua chuyên nghiệp", Likes: i64Ptr(150)},
		{ItemID: "on-fb", Source: "facebook", URL: "https://facebook.com/reel/1", AnalysisText: "Highlights Chung kết đôi nam nữ Pickleball VTV Cup 2026", Likes: i64Ptr(90)},
	}
	got := rankAndFilterEvidence(candidates, "Giải Pickleball VTV Cup 2026", []string{"Pickleball VTV Cup"}, []string{"pickleball", "vtv cup"}, nil, 5)
	if len(got) != 2 {
		t.Fatalf("expected only 2 on-topic social posts, got %d: %+v", len(got), got)
	}
	for _, rec := range got {
		if rec.ItemID == "off-fb" || rec.ItemID == "off-yt-year" {
			t.Fatalf("off-topic post leaked into results: %+v", rec)
		}
	}
}

// TestTopicUsesCuratedSelectedEvidenceAndDisplayTitle verifies LLM-curated evidence order and title backfill for social posts.
func TestTopicUsesCuratedSelectedEvidenceAndDisplayTitle(t *testing.T) {
	ctx := context.Background()
	store := newFixture()
	store.evidence = []EvidenceRecord{
		{DocumentID: "doc-news", ItemID: "i1", Source: "news", URL: "https://vnexpress.net/1", Title: strPtr("Bản tin gốc báo chí")},
		{DocumentID: "doc-fb", ItemID: "i2", Source: "facebook", URL: "https://facebook.com/post/2", Title: nil, AnalysisText: "Caption gốc"},
	}
	store.topics[1].SelectedPosts = []CuratedEvidenceRecord{
		{DocumentID: "doc-news", Source: "news", DisplayTitle: "Tiêu đề LLM cho báo"},
		{DocumentID: "doc-fb", Source: "facebook", DisplayTitle: "Tiêu đề LLM cho bài Facebook"},
	}
	service := newTestService(t, store)
	page, err := service.Topic(ctx, "bbbb2222")
	if err != nil {
		t.Fatal(err)
	}
	if len(page.Evidence) != 2 {
		t.Fatalf("expected 2 curated posts, got %d: %+v", len(page.Evidence), page.Evidence)
	}
	if page.Evidence[0].Title == nil || *page.Evidence[0].Title != "Bản tin gốc báo chí" {
		t.Fatalf("news post should preserve original title, got %v", page.Evidence[0].Title)
	}
	if page.Evidence[1].Title == nil || *page.Evidence[1].Title != "Tiêu đề LLM cho bài Facebook" {
		t.Fatalf("titleless facebook post should receive LLM display_title, got %v", page.Evidence[1].Title)
	}
}

// TestTopicFacets shows every part with its own posts, and gives a title to posts without one.
func TestTopicFacets(t *testing.T) {
	store := newFixture()
	store.evidence = []EvidenceRecord{
		{DocumentID: "doc-news", ItemID: "i1", Source: "news", URL: "https://vnexpress.net/1", Title: strPtr("Bản tin gốc")},
		{DocumentID: "doc-fb", ItemID: "i2", Source: "facebook", URL: "https://facebook.com/post/2", AnalysisText: "Đội  bóng\nthắng"},
		{DocumentID: "doc-tt", ItemID: "i3", Source: "tiktok", URL: "https://tiktok.com/3", AnalysisText: strings.Repeat("dài lắm ", 40)},
	}
	store.topics[1].Facets = []FacetRecord{
		{ID: "f1", Name: "Bóng đá", Summary: strPtr("Đội tuyển thắng."), Size: 30, Share: 0.6, New24h: 5, DocumentIDs: []string{"doc-fb", "doc-gone", "doc-news"}},
		{ID: "f2", Name: "Bơi lội", Summary: strPtr("Có kỷ lục."), Size: 20, Share: 0.4, DocumentIDs: []string{"doc-tt"}},
	}
	page, err := newTestService(t, store).Topic(context.Background(), "bbbb2222")
	if err != nil || len(page.Facets) != 2 {
		t.Fatalf("facets = %+v, %v", page.Facets, err)
	}
	first, second := page.Facets[0], page.Facets[1]
	if first.Name != "Bóng đá" || first.Summary != "Đội tuyển thắng." || first.Posts != 30 || first.Share != 0.6 || first.New24h != 5 ||
		len(first.Evidence) != 2 || *first.Evidence[0].Title != "Đội bóng thắng" || *first.Evidence[1].Title != "Bản tin gốc" {
		t.Fatalf("first part = %+v", first)
	}
	if title := *second.Evidence[0].Title; !strings.HasSuffix(title, "lắm…") && !strings.HasSuffix(title, "dài…") || len([]rune(title)) > titleRunes+1 {
		t.Fatalf("a long text must be cut at a word: %q", title)
	}
	if other, err := newTestService(t, newFixture()).Topic(context.Background(), "bbbb2222"); err != nil || other.Facets == nil || len(other.Facets) != 0 {
		t.Fatalf("a topic without parts must give an empty list: %+v, %v", other.Facets, err)
	}
}
