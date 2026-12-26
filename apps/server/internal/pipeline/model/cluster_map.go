package model

import (
	"errors"
	"time"
)

// ErrClusterMapNotFound means a run has no saved display map.
var ErrClusterMapNotFound = errors.New("cluster map not found")

// ClusterMap contains the bounded display artifact; positions never affect processing.
type ClusterMap struct {
	EvaluatedAt      *time.Time   `json:"evaluated_at" bson:"-"`
	MatchingStatus   string       `json:"matching_status" bson:"-"`
	AnalysisStatus   string       `json:"analysis_status" bson:"-"`
	TrendsStatus     string       `json:"trends_status" bson:"-"`
	RunID            string       `json:"run_id" bson:"run_id"`
	Projection       string       `json:"projection" bson:"projection"`
	Projections      []string     `json:"projections" bson:"projections"`
	TotalDocuments   int          `json:"total_documents" bson:"total_documents"`
	SampledDocuments int          `json:"sampled_documents" bson:"sampled_documents"`
	MaxPoints        int          `json:"max_points" bson:"max_points"`
	CreatedAt        time.Time    `json:"created_at" bson:"created_at"`
	Clusters         []MapCluster `json:"clusters" bson:"clusters"`
	Points           []MapPoint   `json:"points" bson:"points"`
}

// MapPoint identifies a sampled document and its cluster (-1 for outliers).
type MapPoint struct {
	Positions  map[string]MapPosition `json:"positions" bson:"positions"`
	DocumentID string                 `json:"document_id" bson:"document_id"`
	X          float64                `json:"x" bson:"x"`
	Y          float64                `json:"y" bson:"y"`
	Label      int                    `json:"label" bson:"label"`
	Source     string                 `json:"source" bson:"source"`
	Preview    string                 `json:"preview" bson:"preview"`
}

// MapPosition is a display coordinate of the same document under a named projection.
type MapPosition struct {
	X float64 `json:"x" bson:"x"`
	Y float64 `json:"y" bson:"y"`
}

// MapCluster keeps full-population statistics separate from sampled display counts, and says what MATCH_TOPICS
// decided about the cluster.
type MapCluster struct {
	Label       int            `json:"label" bson:"label"`
	Size        int            `json:"size" bson:"size"`
	SampledSize int            `json:"sampled_size" bson:"sampled_size"`
	Sources     map[string]int `json:"sources" bson:"sources"`
	// Decision is nil until MATCH_TOPICS completed, and for the outlier row.
	Decision *ClusterDecision `json:"decision" bson:"-"`
	// TopicName and TrendState belong to the topic the cluster joined or created.
	TopicName  string `json:"topic_name,omitempty" bson:"-"`
	TrendID    string `json:"trend_id,omitempty" bson:"-"`
	TrendState string `json:"trend_state,omitempty" bson:"-"`
}

// ClusterDecision is the outcome of MATCH_TOPICS for one cluster.
type ClusterDecision struct {
	// Action is CREATED, JOINED, DROPPED or SKIPPED.
	Action  string  `json:"action" bson:"action"`
	TopicID *string `json:"topic_id" bson:"topic_id"`
	// Reason explains a DROPPED or SKIPPED cluster, e.g. NOT_VIETNAMESE, ADVERTISING or NOT_ONE_STORY.
	Reason *string `json:"reason" bson:"reason"`
	// OneStory and Advertising are LLM probabilities; null when the LLM did not judge the cluster.
	OneStory    *float64          `json:"one_story" bson:"one_story"`
	Advertising *float64          `json:"advertising" bson:"advertising"`
	Compared    []ClusterCompared `json:"compared" bson:"compared"`
}

// ClusterCompared is one existing topic the cluster was compared with.
type ClusterCompared struct {
	TopicID   string `json:"topic_id" bson:"topic_id"`
	TopicName string `json:"topic_name" bson:"-"`
	// Similarity is the centered cosine; ClusterShare and TopicShare are the shares of common posts on each side.
	Similarity   float64 `json:"similarity" bson:"similarity"`
	ClusterShare float64 `json:"cluster_share" bson:"cluster_share"`
	TopicShare   float64 `json:"topic_share" bson:"topic_share"`
	// Same is the LLM probability that both tell the same story; null without the LLM.
	Same *float64 `json:"same" bson:"same"`
}
