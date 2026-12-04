package model

import (
	"errors"
	"time"
)

// ErrClusterMapNotFound means a run has no saved display map.
var ErrClusterMapNotFound = errors.New("cluster map not found")

// ClusterMap contains the bounded display artifact; positions never affect processing.
type ClusterMap struct {
	EvaluatedAt      *time.Time        `json:"evaluated_at" bson:"-"`
	MetadataBasis    string            `json:"metadata_basis" bson:"-"`
	MatchingStatus   string            `json:"matching_status" bson:"-"`
	AnalysisStatus   string            `json:"analysis_status" bson:"-"`
	TrendsStatus     string            `json:"trends_status" bson:"-"`
	RunID            string            `json:"run_id" bson:"run_id"`
	ClusteringMethod string            `json:"clustering_method" bson:"clustering_method"`
	Projection       string            `json:"projection" bson:"projection"`
	Projections      []string          `json:"projections,omitempty" bson:"projections"`
	TotalDocuments   int               `json:"total_documents" bson:"total_documents"`
	SampledDocuments int               `json:"sampled_documents" bson:"sampled_documents"`
	MaxPoints        int               `json:"max_points" bson:"max_points"`
	LineageAvailable bool              `json:"lineage_available" bson:"lineage_available"`
	CreatedAt        time.Time         `json:"created_at" bson:"created_at"`
	MacroClusters    []MapMacroCluster `json:"macro_clusters" bson:"macro_clusters"`
	Clusters         []MapCluster      `json:"clusters" bson:"clusters"`
	Points           []MapPoint        `json:"points" bson:"points"`
}

// MapPoint identifies a sampled document and its original macro membership.
type MapPoint struct {
	Positions   map[string]MapPosition `json:"positions,omitempty" bson:"positions"`
	DocumentID  string                 `json:"document_id" bson:"document_id"`
	X           float64                `json:"x" bson:"x"`
	Y           float64                `json:"y" bson:"y"`
	Label       int                    `json:"label" bson:"label"`
	CoarseLabel *int                   `json:"coarse_label,omitempty" bson:"coarse_label"`
	Carved      bool                   `json:"carved" bson:"carved"`
	Source      string                 `json:"source" bson:"source"`
	Preview     string                 `json:"preview" bson:"preview"`
}

// MapPosition is a display coordinate of the same document under a named projection.
type MapPosition struct {
	X float64 `json:"x" bson:"x"`
	Y float64 `json:"y" bson:"y"`
}

// MapKeyword is a c-TF-IDF term with its stored weight.
type MapKeyword struct {
	Term   string  `json:"term" bson:"term"`
	Weight float64 `json:"weight" bson:"weight"`
}

// MapTopic describes an actual post-matching owner, including split-cluster memberships.
type MapTopic struct {
	NameSource    string `json:"name_source" bson:"name_source"`
	AnalysisRunID string `json:"analysis_run_id,omitempty" bson:"analysis_run_id"`
	Coherence     string `json:"coherence,omitempty" bson:"coherence"`
	Scope         string `json:"scope,omitempty" bson:"scope"`
	TopicID       string `json:"topic_id" bson:"topic_id"`
	TopicName     string `json:"topic_name" bson:"topic_name"`
	Size          int    `json:"size" bson:"size"`
	TrendID       string `json:"trend_id,omitempty" bson:"trend_id"`
	TrendState    string `json:"trend_state,omitempty" bson:"trend_state"`
}

// MapCluster keeps full-population statistics separate from sampled display counts.
type MapCluster struct {
	Label        int            `json:"label" bson:"label"`
	Size         int            `json:"size" bson:"size"`
	SampledSize  int            `json:"sampled_size" bson:"sampled_size"`
	CoarseLabel  *int           `json:"coarse_label" bson:"coarse_label"`
	CoarseLabels []int          `json:"coarse_labels,omitempty" bson:"coarse_labels"`
	Carved       bool           `json:"carved" bson:"carved"`
	Keywords     []MapKeyword   `json:"keywords" bson:"keywords"`
	Sources      map[string]int `json:"sources" bson:"sources"`
	Topics       []MapTopic     `json:"topics" bson:"-"`
	TopicID      string         `json:"topic_id,omitempty" bson:"-"`
	TopicName    string         `json:"topic_name,omitempty" bson:"-"`
	TrendID      string         `json:"trend_id,omitempty" bson:"-"`
	TrendState   string         `json:"trend_state,omitempty" bson:"-"`
}

// MapMacroCluster summarizes the full macro population before carving.
type MapMacroCluster struct {
	Label       int            `json:"label" bson:"label"`
	Size        int            `json:"size" bson:"size"`
	SampledSize int            `json:"sampled_size" bson:"sampled_size"`
	Sources     map[string]int `json:"sources" bson:"sources"`
}
