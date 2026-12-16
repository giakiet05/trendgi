package publication

import (
	"math"
	"sort"
	"strings"
	"unicode"
)

// evidenceStopwords are common Vietnamese function words ignored when matching evidence titles to a trend title.
var evidenceStopwords = map[string]struct{}{
	"của": {}, "và": {}, "các": {}, "những": {}, "trong": {}, "tại": {}, "với": {}, "cho": {}, "được": {},
	"khi": {}, "sau": {}, "trước": {}, "về": {}, "từ": {}, "đến": {}, "tới": {}, "đã": {}, "đang": {},
	"sẽ": {}, "bị": {}, "do": {}, "vì": {}, "nên": {}, "nhưng": {}, "mà": {}, "hay": {}, "hoặc": {},
	"là": {}, "có": {}, "không": {}, "chưa": {}, "người": {}, "một": {}, "nhiều": {}, "rất": {}, "cũng": {},
	"này": {}, "đó": {}, "nào": {}, "gì": {}, "sao": {}, "như": {}, "hơn": {}, "nhất": {}, "lại": {},
	"the": {}, "and": {}, "for": {}, "with": {}, "from": {}, "this": {}, "that": {},
}

// rankAndFilterEvidence scores candidate evidence posts against the trend title, entities, keywords,
// and key events, dropping off-topic titled posts when at least one relevant post exists (plan v0.9.14 Phase 3).
func rankAndFilterEvidence(candidates []EvidenceRecord, title string, entities, keywords, keyEvents []string, limit int) []EvidenceRecord {
	if len(candidates) == 0 || limit <= 0 {
		return []EvidenceRecord{}
	}
	titleTokens := significantTokens(title)
	normEntities := normalizedTerms(entities)
	normKeywords := normalizedTerms(keywords)
	if len(normKeywords) > 10 {
		normKeywords = normKeywords[:10]
	}
	contextTokens := significantTokens(strings.Join(keyEvents, " "))

	type scored struct {
		record    EvidenceRecord
		hasText   bool
		relevance float64
		total     float64
		index     int
	}
	items := make([]scored, 0, len(candidates))
	anyRelevant := false
	for idx, rec := range candidates {
		text := ""
		hasTitle := rec.Title != nil && strings.TrimSpace(*rec.Title) != ""
		hasBody := strings.TrimSpace(rec.AnalysisText) != ""
		if hasTitle {
			text = normalizeEvidenceText(*rec.Title)
		} else if hasBody {
			text = normalizeEvidenceText(rec.AnalysisText)
		} else {
			text = normalizeEvidenceText(rec.URL)
		}
		rel := evidenceRelevance(text, titleTokens, normEntities, normKeywords, contextTokens)
		if rel > 0 {
			anyRelevant = true
		}
		eng := Interactions(rec.Likes, rec.Comments, rec.Shares, rec.Reposts)
		tieBreak := 0.0
		if eng != nil && *eng > 0 {
			// Keep engagement strictly as a gentle tie-breaker so viral off-topic posts never outrank relevant ones (plan v0.9.18).
			tieBreak = math.Log1p(float64(*eng)) * 0.05
		}
		items = append(items, scored{record: rec, hasText: hasTitle || hasBody, relevance: rel, total: rel + tieBreak, index: idx})
	}

	sort.SliceStable(items, func(i, j int) bool {
		if items[i].total != items[j].total {
			return items[i].total > items[j].total
		}
		return items[i].index < items[j].index
	})

	out := make([]EvidenceRecord, 0, min(limit, len(items)))
	for _, item := range items {
		// Drop any post with zero relevance once at least one candidate matches the trend's anchors.
		// Posts without title or caption (URL-only) are also dropped behind relevant posts when relevance == 0.
		if anyRelevant && item.relevance <= 0 {
			continue
		}
		out = append(out, item.record)
		if len(out) == limit {
			break
		}
	}
	return out
}

// isYearOrNumeric reports whether a token consists solely of ASCII digits (e.g. "2026"), which is too generic as a lone match.
func isYearOrNumeric(tok string) bool {
	for _, r := range tok {
		if !unicode.IsDigit(r) {
			return false
		}
	}
	return tok != ""
}

// evidenceRelevance computes a non-negative relevance score of a normalized post text against trend anchors.
func evidenceRelevance(text string, titleTokens, entities, keywords, contextTokens []string) float64 {
	if text == "" {
		return 0
	}
	score := 0.0
	entityHits := 0
	for _, entity := range entities {
		if strings.Contains(text, entity) {
			score += 3.0
			entityHits++
		}
	}
	nonNumericTitle := make([]string, 0, len(titleTokens))
	for _, tok := range titleTokens {
		if !isYearOrNumeric(tok) {
			nonNumericTitle = append(nonNumericTitle, tok)
		}
	}
	titleHits := 0
	for _, tok := range nonNumericTitle {
		if strings.Contains(text, tok) {
			titleHits++
		}
	}
	minTitleHits := 2
	if len(nonNumericTitle) <= 1 {
		minTitleHits = 1
	}
	if titleHits >= minTitleHits && len(nonNumericTitle) > 0 {
		score += 4.0 * (float64(titleHits) / float64(len(nonNumericTitle)))
	}
	// Require at least one entity match or strong title token overlap before adding weak keyword/context bonuses.
	if entityHits == 0 && titleHits < minTitleHits {
		return 0
	}
	kwScore := 0.0
	for _, kw := range keywords {
		if strings.Contains(text, kw) {
			kwScore += 0.5
		}
	}
	if kwScore > 2.0 {
		kwScore = 2.0
	}
	ctxScore := 0.0
	for _, tok := range contextTokens {
		if !isYearOrNumeric(tok) && strings.Contains(text, tok) {
			ctxScore += 0.3
		}
	}
	if ctxScore > 1.5 {
		ctxScore = 1.5
	}
	return score + kwScore + ctxScore
}

// normalizeEvidenceText lowercases text and replaces punctuation/separators with spaces.
func normalizeEvidenceText(raw string) string {
	var b strings.Builder
	b.Grow(len(raw))
	for _, r := range strings.ToLower(raw) {
		if unicode.IsLetter(r) || unicode.IsNumber(r) {
			b.WriteRune(r)
		} else {
			b.WriteByte(' ')
		}
	}
	return strings.Join(strings.Fields(b.String()), " ")
}

// significantTokens extracts deduplicated non-stopword tokens of length >= 2 runes.
func significantTokens(raw string) []string {
	fields := strings.Fields(normalizeEvidenceText(raw))
	seen := map[string]struct{}{}
	out := make([]string, 0, len(fields))
	for _, tok := range fields {
		if len([]rune(tok)) < 2 {
			continue
		}
		if _, stop := evidenceStopwords[tok]; stop {
			continue
		}
		if _, ok := seen[tok]; ok {
			continue
		}
		seen[tok] = struct{}{}
		out = append(out, tok)
	}
	return out
}

// normalizedTerms returns unique normalized non-empty phrases of length >= 2 runes.
func normalizedTerms(values []string) []string {
	seen := map[string]struct{}{}
	out := make([]string, 0, len(values))
	for _, v := range values {
		norm := normalizeEvidenceText(v)
		if len([]rune(norm)) < 2 {
			continue
		}
		if _, ok := seen[norm]; ok {
			continue
		}
		seen[norm] = struct{}{}
		out = append(out, norm)
	}
	return out
}
