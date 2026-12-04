package model

import "time"

// AnalyticsResetCollections are the collections Processing derives from documents; a reset empties them
// for live data, and for every backtest series when asked (v0.6 round 1, D1). Documents, embeddings, run
// history and run logs are never touched.
var AnalyticsResetCollections = []string{"topics", "topic_assignments", "topic_observations", "topic_analyses", "trends", "trend_observations",
	"trend_analyses", "run_clusters", "run_cluster_maps", "run_documents", "keyword_proposals", "manual_actions"}

// AnalyticsReset records one reset: when, its scope and how many documents each collection lost.
//
// Live evaluations completed before At no longer bound the next evaluation time.
type AnalyticsReset struct {
	ID               string           `bson:"_id" json:"id"`
	At               time.Time        `bson:"at" json:"at"`
	IncludeBacktests bool             `bson:"include_backtests" json:"include_backtests"`
	Deleted          map[string]int64 `bson:"deleted" json:"deleted"`
}

// ReclusterPreview describes the EVALUATE run that re-clusters every stored document at one time T.
type ReclusterPreview struct {
	// EvaluatedAt is T: the requested time, or the newest publication time of the stored documents.
	EvaluatedAt time.Time `json:"evaluated_at"`
	// Earliest is the oldest publication time inside the window.
	Earliest *time.Time `json:"earliest"`
	// WindowHours covers Earliest..T, capped at MaxReclusterWindowHours.
	WindowHours int `json:"window_hours"`
	// Documents counts documents of the preprocessing version published inside the window.
	Documents int64 `json:"documents"`
	// MissingVectors counts those documents without any stored embedding; EMBED_DOCUMENTS encodes them.
	MissingVectors int64 `json:"missing_vectors"`
	// PreprocessingVersion is the document version the Processor selects: the one the latest pipeline run
	// recorded, or the newest stored version before any run recorded one.
	PreprocessingVersion string `json:"preprocessing_version"`
	// StoredVersions counts stored documents per version, so a missing REPROCESS is visible.
	StoredVersions map[string]int64 `json:"stored_versions"`
}

// MaxReclusterWindowHours is the largest cluster window the configuration accepts (90 days).
const MaxReclusterWindowHours = 2160
