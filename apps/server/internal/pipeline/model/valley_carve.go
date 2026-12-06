package model

import (
	"encoding/json"
	"fmt"
	"strings"
)

// ValleyCarveParameters are the valley_carve clustering parameters (ADR-0042, ADR-0048) of the worker's
// `parameters.valley_carve` block. The first 28 mirror the worker's ValleyCarveConfig, the fragment_* fields are
// the same-story fragment merge thresholds, and MinTopicSize turns smaller final clusters into outliers.
//
// Runs created before v0.9.7 carry no block; the worker then applies DefaultValleyCarveParameters.
type ValleyCarveParameters struct {
	K                         int64   `bson:"k" json:"k"`
	LexicalWeight             float64 `bson:"lexical_weight" json:"lexical_weight"`
	SimMin                    float64 `bson:"sim_min" json:"sim_min"`
	GraphMode                 string  `bson:"graph_mode" json:"graph_mode"`
	SNNPower                  float64 `bson:"snn_power" json:"snn_power"`
	BlockSize                 int64   `bson:"block_size" json:"block_size"`
	MinDF                     int64   `bson:"min_df" json:"min_df"`
	MaxDF                     float64 `bson:"max_df" json:"max_df"`
	MaxFeatures               int64   `bson:"max_features" json:"max_features"`
	CoarseRes                 float64 `bson:"coarse_res" json:"coarse_res"`
	CoarseMergeEmb            float64 `bson:"coarse_merge_emb" json:"coarse_merge_emb"`
	CoarseMergeLex            float64 `bson:"coarse_merge_lex" json:"coarse_merge_lex"`
	CoarseMergeCond           float64 `bson:"coarse_merge_cond" json:"coarse_merge_cond"`
	SubGammaCPM               float64 `bson:"sub_gamma_cpm" json:"sub_gamma_cpm"`
	SubMinMicro               int64   `bson:"sub_min_micro" json:"sub_min_micro"`
	SubMergeCond              float64 `bson:"sub_merge_cond" json:"sub_merge_cond"`
	SubMergeEmb               float64 `bson:"sub_merge_emb" json:"sub_merge_emb"`
	SubMergeLex               float64 `bson:"sub_merge_lex" json:"sub_merge_lex"`
	MinSubSize                int64   `bson:"min_sub_size" json:"min_sub_size"`
	MaxCarveShare             float64 `bson:"max_carve_share" json:"max_carve_share"`
	MinSubCohesion            float64 `bson:"min_sub_cohesion" json:"min_sub_cohesion"`
	MaxCondR                  float64 `bson:"max_cond_r" json:"max_cond_r"`
	MaxEmbR                   float64 `bson:"max_emb_r" json:"max_emb_r"`
	MaxLexR                   float64 `bson:"max_lex_r" json:"max_lex_r"`
	MinCoarseKeep             int64   `bson:"min_coarse_keep" json:"min_coarse_keep"`
	MinCoarseCohesion         float64 `bson:"min_coarse_cohesion" json:"min_coarse_cohesion"`
	KeepRemainderMinSize      int64   `bson:"keep_remainder_min_size" json:"keep_remainder_min_size"`
	MinRemainderCohesion      float64 `bson:"min_remainder_cohesion" json:"min_remainder_cohesion"`
	MinTopicSize              int64   `bson:"min_topic_size" json:"min_topic_size"`
	FragmentMinEmb            float64 `bson:"fragment_min_emb" json:"fragment_min_emb"`
	FragmentMinLex            float64 `bson:"fragment_min_lex" json:"fragment_min_lex"`
	FragmentMinDuplicateShare float64 `bson:"fragment_min_duplicate_share" json:"fragment_min_duplicate_share"`
}

// DefaultValleyCarveParameters returns the values production ran with before they became configurable; they must
// equal the worker's ValleyCarveParameters defaults so a missing environment variable changes nothing.
func DefaultValleyCarveParameters() ValleyCarveParameters {
	return ValleyCarveParameters{
		K: 20, LexicalWeight: 0.35, SimMin: 0.35, GraphMode: "snn", SNNPower: 1.0, BlockSize: 512,
		MinDF: 3, MaxDF: 0.35, MaxFeatures: 30000,
		CoarseRes: 0.8, CoarseMergeEmb: 0.82, CoarseMergeLex: 0.48, CoarseMergeCond: 0.01,
		SubGammaCPM: 0.02, SubMinMicro: 8, SubMergeCond: 0.10, SubMergeEmb: 0.62, SubMergeLex: 0.22,
		MinSubSize: 18, MaxCarveShare: 0.80, MinSubCohesion: 0.81, MaxCondR: 0.070, MaxEmbR: 0.88, MaxLexR: 0.48,
		MinCoarseKeep: 75, MinCoarseCohesion: 0.58, KeepRemainderMinSize: 60, MinRemainderCohesion: 0.45,
		MinTopicSize: 18, FragmentMinEmb: 0.79, FragmentMinLex: 0.25, FragmentMinDuplicateShare: 0.50,
	}
}

// Clustering methods that scope config fields through ConfigField.VisibleWhen.
const (
	clusteringHDBSCAN     = "hdbscan"
	clusteringValleyCarve = "valley_carve"
)

// Valley carve form subgroups, in the order of plan v0.9.7 section 3.2.
const (
	subgroupValleyGraph    = "valley_graph"
	subgroupValleyTFIDF    = "valley_tfidf"
	subgroupValleyCoarse   = "valley_coarse"
	subgroupValleyCarve    = "valley_carve"
	subgroupValleyGates    = "valley_gates"
	subgroupValleyFragment = "valley_fragment"
)

// valley builds a valley_carve numeric field shown only while clustering_method is valley_carve.
func valley(key, subgroup, label, kind, description string, min, max float64) ConfigField {
	f := field("valley_carve."+key, "clustering", label, kind, description, min, max)
	f.Subgroup = subgroup
	f.VisibleWhen = map[string]string{"clustering_method": clusteringValleyCarve}
	return f
}

// hdbscanOnly marks a field as used by HDBSCAN only, so the form hides it for other methods.
func hdbscanOnly(f ConfigField) ConfigField {
	f.VisibleWhen = map[string]string{"clustering_method": clusteringHDBSCAN}
	return f
}

// ValleyCarveFields lists the editable valley_carve parameters with their accepted ranges. The ranges are at least
// as strict as the worker's; exclusive worker bounds (> 0) are given a small positive minimum here.
// The server environment (PROCESSING_VALLEY_CARVE_<KEY>) is validated against the same list.
var ValleyCarveFields = []ConfigField{
	valley("k", subgroupValleyGraph, "Neighbours per post", "integer", "Nearest neighbours each post links to in the hybrid graph.", 2, 200),
	valley("lexical_weight", subgroupValleyGraph, "Lexical weight", "number", "Share of TF-IDF cosine in the hybrid similarity; the rest is embedding cosine.", 0, 1),
	valley("sim_min", subgroupValleyGraph, "Minimum edge similarity", "number", "Hybrid similarity a neighbour needs to keep its edge.", 0, 1),
	{Key: "valley_carve.graph_mode", Group: "clustering", Subgroup: subgroupValleyGraph, Label: "Graph weighting", Kind: "enum",
		Description: "snn weights edges by shared neighbours; mutual_snn keeps mutual neighbours only; symmetric and mutual use the raw similarity.",
		Options:     []string{"snn", "mutual_snn", "symmetric", "mutual"}, VisibleWhen: map[string]string{"clustering_method": clusteringValleyCarve}},
	valley("snn_power", subgroupValleyGraph, "Shared-neighbour exponent", "number", "Exponent on the shared-neighbour ratio of an edge.", 0.1, 4),
	valley("block_size", subgroupValleyGraph, "Block size", "integer", "Posts per block while searching neighbours; changes memory and speed only, not the result.", 16, 8192),
	valley("min_df", subgroupValleyTFIDF, "Minimum posts per term", "integer", "A term must appear in at least this many posts to be a TF-IDF feature.", 1, 1000),
	valley("max_df", subgroupValleyTFIDF, "Maximum post share per term", "number", "Terms in a larger share of posts are dropped as too common.", 0.01, 1),
	valley("max_features", subgroupValleyTFIDF, "Vocabulary size", "integer", "Most frequent terms kept as TF-IDF features.", 100, 1000000),
	valley("coarse_res", subgroupValleyCoarse, "Coarse resolution", "number", "Louvain resolution of the coarse communities; higher gives more, smaller communities.", 0.01, 10),
	valley("coarse_merge_emb", subgroupValleyCoarse, "Coarse merge embedding cosine", "number", "Coarse communities merge when their centred embedding centroids are at least this close; 1 turns merging off.", 0, 1),
	valley("coarse_merge_lex", subgroupValleyCoarse, "Coarse merge lexical cosine", "number", "...and their TF-IDF centroids at least this close.", 0, 1),
	valley("coarse_merge_cond", subgroupValleyCoarse, "Coarse merge conductance", "number", "...and the graph cut between them at least this share of their edges.", 0, 1),
	valley("sub_gamma_cpm", subgroupValleyCarve, "Sub-community resolution", "number", "CPM resolution used to split a coarse community into micro-communities.", 0.0001, 1),
	valley("sub_min_micro", subgroupValleyCarve, "Minimum micro-community", "integer", "Micro-communities smaller than this are ignored when carving.", 1, 1000),
	valley("sub_merge_cond", subgroupValleyCarve, "Micro merge conductance", "number", "Micro-communities merge when the cut between them is at least this share of their edges...", 0, 1),
	valley("sub_merge_emb", subgroupValleyCarve, "Micro merge embedding cosine", "number", "...their embedding centroids are at least this close...", 0, 1),
	valley("sub_merge_lex", subgroupValleyCarve, "Micro merge lexical cosine", "number", "...and their TF-IDF centroids at least this close.", 0, 1),
	valley("min_sub_size", subgroupValleyCarve, "Minimum carved size", "integer", "Smallest event carved out of a coarse community; coarse communities smaller than this are dropped.", 2, 5000),
	valley("max_carve_share", subgroupValleyCarve, "Maximum carved share", "number", "A carved event may hold at most this share of its coarse community.", 0.05, 1),
	valley("min_sub_cohesion", subgroupValleyCarve, "Minimum carved cohesion", "number", "Mean centred cosine of a carved event's posts to its centroid; also the cohesion small coarse communities need.", 0, 1),
	valley("max_cond_r", subgroupValleyCarve, "Maximum valley conductance", "number", "A carved event's cut to the rest of its community may be at most this share of its edges.", 0, 1),
	valley("max_emb_r", subgroupValleyCarve, "Maximum valley embedding cosine", "number", "A carved event's centroid may be at most this close to the rest of its community.", 0, 1),
	valley("max_lex_r", subgroupValleyCarve, "Maximum valley lexical cosine", "number", "A carved event's TF-IDF centroid may be at most this close to the rest of its community.", 0, 1),
	valley("min_coarse_keep", subgroupValleyGates, "Large community size", "integer", "Uncarved coarse communities of at least this size use the looser cohesion below.", 2, 100000),
	valley("min_coarse_cohesion", subgroupValleyGates, "Large community cohesion", "number", "Cohesion a large uncarved community needs to stay a cluster.", 0, 1),
	valley("keep_remainder_min_size", subgroupValleyGates, "Large remainder size", "integer", "What is left after carving uses the looser cohesion below from this size.", 2, 100000),
	valley("min_remainder_cohesion", subgroupValleyGates, "Large remainder cohesion", "number", "Cohesion a large remainder needs to stay a cluster.", 0, 1),
	valley("min_topic_size", subgroupValleyGates, "Minimum topic size", "integer", "Final clusters with fewer posts become outliers, so no topic is smaller (v0.9.7 3.5).", 2, 5000),
	valley("fragment_min_emb", subgroupValleyFragment, "Fragment embedding cosine", "number", "A copy-heavy cluster joins a larger one of the same story when their centroids are at least this close...", 0, 1),
	valley("fragment_min_lex", subgroupValleyFragment, "Fragment lexical cosine", "number", "...their TF-IDF centroids at least this close...", 0, 1),
	valley("fragment_min_duplicate_share", subgroupValleyFragment, "Fragment duplicate share", "number", "...and at least this share of its posts are exact copies.", 0.01, 1),
}

// ValidateConfigValue checks one value against a field's kind and range, as a config PUT does.
//
// Numbers must be float64 and enums strings; it returns the accepted value or an error without the field name.
func ValidateConfigValue(f ConfigField, value any) (any, error) {
	return checkValue(f, value)
}

// ValleyCarveFromValues builds the parameters from flat `valley_carve.<key>` values (numbers as float64).
//
// Errors: a key outside ValleyCarveFields or a value of the wrong type.
func ValleyCarveFromValues(values map[string]any) (ValleyCarveParameters, error) {
	nested := make(map[string]any, len(values))
	for key, value := range values {
		name, ok := strings.CutPrefix(key, "valley_carve.")
		if !ok {
			return ValleyCarveParameters{}, fmt.Errorf("%s is not a valley_carve parameter", key)
		}
		nested[name] = value
	}
	data, err := json.Marshal(nested)
	if err != nil {
		return ValleyCarveParameters{}, fmt.Errorf("encode valley_carve parameters: %w", err)
	}
	var parameters ValleyCarveParameters
	if err := json.Unmarshal(data, &parameters); err != nil {
		return ValleyCarveParameters{}, fmt.Errorf("decode valley_carve parameters: %w", err)
	}
	return parameters, nil
}
