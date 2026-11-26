// Package model defines scraper domain values and errors.
package model

// Source identifies one supported scraper platform.
type Source string

const (
	// SourceThreads identifies the Threads scraper.
	SourceThreads Source = "threads"
	// SourceTikTok identifies the TikTok scraper.
	SourceTikTok Source = "tiktok"
	// SourceYouTube identifies the YouTube scraper.
	SourceYouTube Source = "youtube"
	// SourceNews identifies the News scraper.
	SourceNews Source = "news"
	// SourceFacebook identifies the logged-out Facebook scraper.
	SourceFacebook Source = "facebook"
)

// Sources returns every supported source in display order.
func Sources() []Source {
	return []Source{SourceThreads, SourceTikTok, SourceYouTube, SourceNews, SourceFacebook}
}

// IsValid reports whether the source is supported by the server.
func (s Source) IsValid() bool {
	switch s {
	case SourceThreads, SourceTikTok, SourceYouTube, SourceNews, SourceFacebook:
		return true
	default:
		return false
	}
}
