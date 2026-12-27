package pipelinemongo

import (
	"context"
	"errors"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// GetClusterMap reads the display artifact of a run and joins what MATCH_TOPICS decided about each cluster.
//
// Topic names are the topic's current ones: a name is written once and never changes afterwards. Trend states come
// from the numbers this run stored, so an old map does not show a later state.
// Errors: ErrClusterMapNotFound without a stored map (older runs, or detail that expired); database errors.
func (r *DocumentRepository) GetClusterMap(ctx context.Context, id string) (model.ClusterMap, error) {
	var result model.ClusterMap
	err := r.database.Collection("run_cluster_maps").FindOne(ctx, bson.M{"_id": id}).Decode(&result)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return model.ClusterMap{}, model.ErrClusterMapNotFound
	}
	if err != nil {
		return model.ClusterMap{}, classify(ctx, "read cluster map", err)
	}
	var run model.PipelineRun
	if err := r.database.Collection(runsCollection).FindOne(ctx, bson.M{"_id": id}).Decode(&run); err != nil {
		return model.ClusterMap{}, classify(ctx, "read cluster map run", err)
	}
	if result.EvaluatedAt = run.EvaluatedAt; run.Sealed != nil && run.Sealed.EvaluatedAt != nil {
		result.EvaluatedAt = run.Sealed.EvaluatedAt
	}
	result.MatchingStatus, result.AnalysisStatus, result.TrendsStatus = string(model.StepPending), string(model.StepPending), string(model.StepPending)
	for _, step := range run.Steps {
		switch step.Name {
		case model.StepMatchTopics:
			result.MatchingStatus = string(step.Status)
		case model.StepAnalyzeTopics:
			result.AnalysisStatus = string(step.Status)
		case model.StepUpdateTrends:
			result.TrendsStatus = string(step.Status)
		}
	}
	if result.MatchingStatus != string(model.StepCompleted) {
		return result, nil
	}
	decisions, err := r.clusterDecisions(ctx, id)
	if err != nil {
		return model.ClusterMap{}, err
	}
	names, err := r.topicNames(ctx, decisions)
	if err != nil {
		return model.ClusterMap{}, err
	}
	trends, err := r.runTrends(ctx, id, result.TrendsStatus == string(model.StepCompleted))
	if err != nil {
		return model.ClusterMap{}, err
	}
	for i := range result.Clusters {
		cluster := &result.Clusters[i]
		decision, ok := decisions[cluster.Label]
		if !ok {
			continue
		}
		for j := range decision.Compared {
			decision.Compared[j].TopicName = names[decision.Compared[j].TopicID]
		}
		cluster.Decision = &decision
		if decision.TopicID != nil {
			cluster.TopicName = names[*decision.TopicID]
			cluster.TrendID, cluster.TrendState = trends[*decision.TopicID].ID, trends[*decision.TopicID].Status
		}
	}
	return result, nil
}

// clusterDecisions returns the decision per cluster label of a run.
func (r *DocumentRepository) clusterDecisions(ctx context.Context, runID string) (map[int]model.ClusterDecision, error) {
	cursor, err := r.database.Collection("run_clusters").Find(ctx, bson.M{"run_id": runID, "decision": bson.M{"$type": "object"}},
		options.Find().SetProjection(bson.M{"label": 1, "decision": 1}))
	if err != nil {
		return nil, classify(ctx, "read cluster decisions", err)
	}
	var rows []struct {
		Label    int                   `bson:"label"`
		Decision model.ClusterDecision `bson:"decision"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, classify(ctx, "decode cluster decisions", err)
	}
	decisions := make(map[int]model.ClusterDecision, len(rows))
	for _, row := range rows {
		if row.Decision.Compared == nil {
			row.Decision.Compared = []model.ClusterCompared{}
		}
		decisions[row.Label] = row.Decision
	}
	return decisions, nil
}

// topicNames returns the display name of every topic the decisions mention.
func (r *DocumentRepository) topicNames(ctx context.Context, decisions map[int]model.ClusterDecision) (map[string]string, error) {
	ids := bson.A{}
	for _, decision := range decisions {
		if decision.TopicID != nil {
			ids = append(ids, *decision.TopicID)
		}
		for _, entry := range decision.Compared {
			ids = append(ids, entry.TopicID)
		}
	}
	cursor, err := r.database.Collection("topics").Find(ctx, bson.M{"_id": bson.M{"$in": ids}}, options.Find().SetProjection(bson.M{"name": 1, "name_override": 1}))
	if err != nil {
		return nil, classify(ctx, "read cluster topic names", err)
	}
	var rows []struct {
		ID       string `bson:"_id"`
		Name     string `bson:"name"`
		Override string `bson:"name_override"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, classify(ctx, "decode cluster topic names", err)
	}
	names := make(map[string]string, len(rows))
	for _, row := range rows {
		if names[row.ID] = row.Name; row.Override != "" {
			names[row.ID] = row.Override
		}
	}
	return names, nil
}

// runTrend is the trend of one topic as a run left it.
type runTrend struct {
	ID     string
	Status string
}

// runTrends returns the trend per topic a run recorded; empty while its trend steps have not completed.
func (r *DocumentRepository) runTrends(ctx context.Context, runID string, completed bool) (map[string]runTrend, error) {
	trends := map[string]runTrend{}
	if !completed {
		return trends, nil
	}
	cursor, err := r.database.Collection("topic_observations").Find(ctx, bson.M{"run_id": runID, "trend_id": bson.M{"$type": "string"}},
		options.Find().SetProjection(bson.M{"topic_id": 1, "trend_id": 1, "trend_status": 1}))
	if err != nil {
		return nil, classify(ctx, "read run trends", err)
	}
	var rows []struct {
		TopicID string `bson:"topic_id"`
		TrendID string `bson:"trend_id"`
		Status  string `bson:"trend_status"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, classify(ctx, "decode run trends", err)
	}
	for _, row := range rows {
		trends[row.TopicID] = runTrend{ID: row.TrendID, Status: row.Status}
	}
	return trends, nil
}
