// Package model defines pipeline runs (Backend-owned) and read models of the
// Processor-written data collections.
package model

import (
	"fmt"
	"slices"
	"time"
)

// Filter vocabularies of the read endpoints.
var (
	Sources = []string{"threads", "tiktok", "youtube", "news", "facebook"}
	// DocumentFlags are the boolean flags a document list can filter on.
	DocumentFlags = []string{"empty_text", "short_text"}
)

// TextPart records which observation contributed one part of the analysis text.
type TextPart struct {
	Part          string `bson:"part"`
	ObservationID string `bson:"observation_id"`
	// Chars and Truncated exist from document v3 on; older documents decode them as 0 and false.
	Chars     int64 `bson:"chars"`
	Truncated bool  `bson:"truncated"`
}

// DocumentFlagValues marks documents that need attention without excluding them.
type DocumentFlagValues struct {
	EmptyText bool `bson:"empty_text"`
	ShortText bool `bson:"short_text"`
}

// ItemDocument is the preprocessed analysis text of one item for one version.
type ItemDocument struct {
	ID                   string     `bson:"_id"`
	ContentItemID        string     `bson:"content_item_id"`
	PreprocessingVersion string     `bson:"preprocessing_version"`
	ObservationID        string     `bson:"observation_id"`
	Source               string     `bson:"source"`
	PublishedAt          *time.Time `bson:"published_at"`
	CollectedAt          time.Time  `bson:"collected_at"`
	AnalysisText         string     `bson:"analysis_text"`
	TextParts            []TextPart `bson:"text_parts"`
	// Parts are the cleaned content parts processing composes with a recipe (ADR-0035); nil before they existed.
	Parts        *DocumentParts     `bson:"parts"`
	CharLength   int64              `bson:"char_length"`
	Flags        DocumentFlagValues `bson:"flags"`
	BuiltByRunID string             `bson:"built_by_run_id"`
	BuiltAt      time.Time          `bson:"built_at"`
}

// ContentItem is the stable identity and current state of one source item.
type ContentItem struct {
	ID                  string     `bson:"_id"`
	Source              string     `bson:"source"`
	ExternalID          string     `bson:"external_id"`
	ContentType         string     `bson:"content_type"`
	CanonicalURL        string     `bson:"canonical_url"`
	PublishedAt         *time.Time `bson:"published_at"`
	AuthorExternalID    *string    `bson:"author_external_id"`
	FirstSeenAt         time.Time  `bson:"first_seen_at"`
	LastSeenAt          time.Time  `bson:"last_seen_at"`
	ObservationCount    int64      `bson:"observation_count"`
	LatestObservationID string     `bson:"latest_observation_id"`
}

// Transcript is the subtitle outcome observed in one event.
type Transcript struct {
	Status    string  `bson:"status" json:"status"`
	Language  *string `bson:"language" json:"language"`
	Text      *string `bson:"text" json:"text"`
	ErrorCode *string `bson:"error_code" json:"error_code"`
}

// ObservationContent holds the raw textual fields of one observation.
type ObservationContent struct {
	Title      *string     `bson:"title"`
	Text       *string     `bson:"text"`
	Tags       []string    `bson:"tags"`
	Language   *string     `bson:"language"`
	Transcript *Transcript `bson:"transcript"`
}

// ObservationAuthor is the author snapshot of one observation.
type ObservationAuthor struct {
	ExternalID  *string `bson:"external_id"`
	Username    *string `bson:"username"`
	DisplayName *string `bson:"display_name"`
	Followers   *int64  `bson:"followers"`
}

// ObservationMetrics is one engagement snapshot; nil means not observed.
type ObservationMetrics struct {
	ObservedAt string `bson:"observed_at"`
	Method     string `bson:"method"`
	Views      *int64 `bson:"views"`
	Likes      *int64 `bson:"likes"`
	Comments   *int64 `bson:"comments"`
	Shares     *int64 `bson:"shares"`
	Reposts    *int64 `bson:"reposts"`
	Quotes     *int64 `bson:"quotes"`
	Saves      *int64 `bson:"saves"`
}

// ObservationDiscovery records how the scraper found the item.
type ObservationDiscovery struct {
	Method string  `bson:"method"`
	Scope  string  `bson:"scope"`
	Target *string `bson:"target"`
	Query  *string `bson:"query"`
}

// KafkaCoordinates locate the raw record an observation came from.
type KafkaCoordinates struct {
	Topic     string `bson:"topic"`
	Partition int64  `bson:"partition"`
	Offset    int64  `bson:"offset"`
}

// Observation is the raw event subset shown for traceability (timestamps stay raw strings).
type Observation struct {
	ID          string               `bson:"_id"`
	URL         string               `bson:"url"`
	PublishedAt *string              `bson:"published_at"`
	CollectedAt string               `bson:"collected_at"`
	Content     ObservationContent   `bson:"content"`
	Author      ObservationAuthor    `bson:"author"`
	Metrics     *ObservationMetrics  `bson:"metrics"`
	Discovery   ObservationDiscovery `bson:"discovery"`
	Kafka       KafkaCoordinates     `bson:"kafka"`
}

// DocumentDetail joins a document with its item and the observations behind it.
type DocumentDetail struct {
	Document     ItemDocument
	Item         *ContentItem
	Observations []Observation
}

// VersionCount summarizes stored documents of one preprocessing version.
type VersionCount struct {
	Version   string `bson:"_id"`
	Documents int64  `bson:"documents"`
	EmptyText int64  `bson:"empty_text"`
	ShortText int64  `bson:"short_text"`
}

// Summary aggregates sizes of the Processor-written collections.
type Summary struct {
	Observations int64
	Items        int64
	Documents    []VersionCount
}

// DocumentListOptions is the closed document filter.
type DocumentListOptions struct {
	Source     string
	Version    string
	Flag       string
	Search     string
	RunID      string
	PageNumber int64
	PageSize   int64
}

// Page is one page of results and the total match count.
type Page[T any] struct {
	Items      []T
	TotalItems int64
}

const (
	maxPageSize    = 100
	maxSearchRunes = 100
)

// ValidateDocumentListOptions rejects unknown filters, long searches and invalid paging.
func ValidateDocumentListOptions(o DocumentListOptions) error {
	if o.Source != "" && !slices.Contains(Sources, o.Source) {
		return NewValidationError("filter[source]", "must be threads, tiktok, youtube or news")
	}
	if o.Flag != "" && !slices.Contains(DocumentFlags, o.Flag) {
		return NewValidationError("filter[flag]", "must be empty_text or short_text")
	}
	if len([]rune(o.Search)) > maxSearchRunes {
		return NewValidationError("filter[q]", fmt.Sprintf("must be at most %d characters", maxSearchRunes))
	}
	return validatePage(o.PageNumber, o.PageSize)
}

// validatePage enforces 1-based pages and a bounded page size.
func validatePage(number, size int64) error {
	if number < 1 {
		return NewValidationError("page[number]", "must be a positive integer")
	}
	if size < 1 || size > maxPageSize {
		return NewValidationError("page[size]", fmt.Sprintf("must be between 1 and %d", maxPageSize))
	}
	return nil
}

// DocumentParts are the cleaned, uncut content parts of a document (plan v0.8 section 3.19, ADR-0035).
type DocumentParts struct {
	Title      *string  `bson:"title"`
	Text       *string  `bson:"text"`
	Transcript *string  `bson:"transcript"`
	OCR        *string  `bson:"ocr"`
	Hashtags   []string `bson:"hashtags"`
}
