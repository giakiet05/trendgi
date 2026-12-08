package pipelinemongo

import (
	"context"
	"errors"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// GetClusterMap reads the display artifact and joins every topic assigned to each cluster.
// A cluster can split across topics during matching, so topics is an array rather than a guessed owner.
func (r *DocumentRepository) GetClusterMap(ctx context.Context, id string) (model.ClusterMap, error) {
	var result model.ClusterMap
	err := r.database.Collection("run_cluster_maps").FindOne(ctx, bson.M{"_id": id}).Decode(&result)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return model.ClusterMap{}, model.ErrClusterMapNotFound
	}
	if err != nil {
		return model.ClusterMap{}, classify(ctx, "read cluster map", err)
	}

	var run struct {
		EvaluatedAt *time.Time `bson:"evaluated_at"`
		FinishedAt  *time.Time `bson:"finished_at"`
		Steps       []struct {
			Name   string `bson:"name"`
			Status string `bson:"status"`
		} `bson:"steps"`
	}
	if err := r.database.Collection("pipeline_runs").FindOne(ctx, bson.M{"_id": id}).Decode(&run); err != nil {
		return model.ClusterMap{}, classify(ctx, "read cluster map run", err)
	}
	result.EvaluatedAt, result.MetadataBasis = run.EvaluatedAt, "run"
	result.MatchingStatus, result.AnalysisStatus, result.TrendsStatus = "PENDING", "PENDING", "PENDING"
	for _, step := range run.Steps {
		switch step.Name {
		case "MATCH_TOPICS":
			result.MatchingStatus = step.Status
		case "ANALYZE_TOPICS":
			result.AnalysisStatus = step.Status
		case "EVALUATE_TRENDS":
			result.TrendsStatus = step.Status
		}
	}
	pipeline := mongo.Pipeline{
		{{Key: "$match", Value: bson.M{"run_id": id, "cluster_label": bson.M{"$gte": 0}}}},
		{{Key: "$lookup", Value: bson.M{"from": "topic_assignments", "localField": "_id", "foreignField": "_id", "as": "assignment"}}},
		{{Key: "$unwind", Value: "$assignment"}},
		{{Key: "$group", Value: bson.M{"_id": bson.M{"label": "$cluster_label", "topic_id": "$assignment.topic_id"}, "size": bson.M{"$sum": 1}}}},
		{{Key: "$sort", Value: bson.D{{Key: "_id.label", Value: 1}, {Key: "_id.topic_id", Value: 1}}}},

		{{Key: "$project", Value: bson.M{"_id": 0, "label": "$_id.label", "topic_id": "$_id.topic_id", "size": 1}}},
	}
	cursor, err := r.database.Collection("run_documents").Aggregate(ctx, pipeline)
	if err != nil {
		return model.ClusterMap{}, classify(ctx, "enrich cluster map", err)
	}
	var assignments []struct {
		Label     int    `bson:"label"`
		TopicID   string `bson:"topic_id"`
		TopicName string `bson:"topic_name"`
		Size      int    `bson:"size"`
	}
	if err := cursor.All(ctx, &assignments); err != nil {
		return model.ClusterMap{}, classify(ctx, "decode cluster map topics", err)
	}

	// Read historical analysis once per topic, including reused analyses from earlier runs.
	// Never use topics.analysis/name_override: those can have changed after this run finished.
	topicMetadata := make(map[string]model.MapTopic)
	for _, row := range assignments {
		if _, exists := topicMetadata[row.TopicID]; exists {
			continue
		}
		topic := model.MapTopic{TopicID: row.TopicID, NameSource: "keywords"}
		if result.AnalysisStatus == "COMPLETED" && run.EvaluatedAt != nil {
			filter := bson.M{"topic_id": row.TopicID, "evaluated_at": bson.M{"$lte": *run.EvaluatedAt}}
			if run.FinishedAt != nil {
				filter["analyzed_at"] = bson.M{"$lte": *run.FinishedAt}
			}
			var analysis struct {
				Name      string `bson:"name"`
				RunID     string `bson:"run_id"`
				Coherence string `bson:"coherence"`
				Scope     string `bson:"scope"`
			}
			err := r.database.Collection("topic_analyses").FindOne(ctx, filter, options.FindOne().SetSort(bson.D{{Key: "evaluated_at", Value: -1}, {Key: "analyzed_at", Value: -1}, {Key: "_id", Value: 1}})).Decode(&analysis)
			if err != nil && !errors.Is(err, mongo.ErrNoDocuments) {
				return model.ClusterMap{}, classify(ctx, "read run topic analysis", err)
			}
			if err == nil {
				topic.TopicName, topic.AnalysisRunID, topic.Coherence, topic.Scope = analysis.Name, analysis.RunID, analysis.Coherence, analysis.Scope
				topic.NameSource = "analysis"
			}
		}
		if result.TrendsStatus == "COMPLETED" {
			var trend struct {
				ID     string `bson:"trend_id"`
				Status string `bson:"status"`
			}
			err := r.database.Collection("trend_observations").FindOne(ctx, bson.M{"run_id": id, "topic_id": row.TopicID, "status": bson.M{"$in": bson.A{"CANDIDATE", "RISING", "STABLE", "PEAKED", "FALLING"}}}, options.FindOne().SetSort(bson.D{{Key: "_id", Value: 1}})).Decode(&trend)
			if err != nil && !errors.Is(err, mongo.ErrNoDocuments) {
				return model.ClusterMap{}, classify(ctx, "read run trend observation", err)
			}
			if err == nil {
				topic.TrendID, topic.TrendState = trend.ID, trend.Status
			}
		}
		topicMetadata[row.TopicID] = topic
	}
	for i := range result.Clusters {
		cluster := &result.Clusters[i]
		cluster.Topics = []model.MapTopic{}
		if result.MatchingStatus != "COMPLETED" {
			continue
		}
		for _, row := range assignments {
			if row.Label != cluster.Label {
				continue
			}
			topic := topicMetadata[row.TopicID]
			topic.Size = row.Size
			if topic.TopicName == "" {
				for j, keyword := range cluster.Keywords {
					if j >= 3 {
						break
					}
					if j > 0 {
						topic.TopicName += ", "
					}
					topic.TopicName += keyword.Term
				}
			}
			cluster.Topics = append(cluster.Topics, topic)
		}
		if len(cluster.Topics) == 1 {
			topic := cluster.Topics[0]
			cluster.TopicID, cluster.TopicName = topic.TopicID, topic.TopicName
			cluster.TrendID, cluster.TrendState = topic.TrendID, topic.TrendState
		}
	}

	return result, nil
}
