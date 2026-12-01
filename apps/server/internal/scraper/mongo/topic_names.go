package scrapermongo

import (
	"context"
	"errors"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// topicsCollection holds the topics the Processor writes; this module only reads names from it.
const topicsCollection = "topics"

// TopicNames reads display names of live topics for TOPIC keywords approved without a stored name.
type TopicNames struct{ topics *mongo.Collection }

// NewTopicNames binds the topics collection without performing I/O; a nil database fails.
func NewTopicNames(database *mongo.Database) (*TopicNames, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &TopicNames{topics: database.Collection(topicsCollection)}, nil
}

// storedTopicName is the projection of a topic document needed for its display name.
type storedTopicName struct {
	ID           string  `bson:"_id"`
	Name         string  `bson:"name"`
	NameOverride *string `bson:"name_override"`
	Analysis     *struct {
		Name *string `bson:"name"`
	} `bson:"analysis"`
}

// TopicNames returns the display name of each live topic (no namespace) in topicIDs: the user's override,
// else the LLM analysis name, else the keyword name. Missing topics are absent; database failures are
// classified like other repository errors.
func (t *TopicNames) TopicNames(ctx context.Context, topicIDs []string) (map[string]string, error) {
	names := make(map[string]string, len(topicIDs))
	if len(topicIDs) == 0 {
		return names, nil
	}
	cursor, err := t.topics.Find(ctx, bson.M{"_id": bson.M{"$in": topicIDs}, "namespace": nil},
		options.Find().SetProjection(bson.M{"name": 1, "name_override": 1, "analysis.name": 1}))
	if err != nil {
		return nil, classifyMongoError(ctx, "find topic names", err)
	}
	var rows []storedTopicName
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, classifyMongoError(ctx, "decode topic names", err)
	}
	for _, row := range rows {
		names[row.ID] = topicDisplayName(row)
	}
	return names, nil
}

// topicDisplayName picks the name the dashboard shows for a topic.
func topicDisplayName(row storedTopicName) string {
	if row.NameOverride != nil && *row.NameOverride != "" {
		return *row.NameOverride
	}
	if row.Analysis != nil && row.Analysis.Name != nil && *row.Analysis.Name != "" {
		return *row.Analysis.Name
	}
	return row.Name
}
