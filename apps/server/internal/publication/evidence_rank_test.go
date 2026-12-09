package publication

import "testing"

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
