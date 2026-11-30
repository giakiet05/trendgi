package auth

import (
	"context"
	"errors"
	"fmt"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Collections owned by the auth module.
const (
	UsersCollection       = "auth_users"
	SessionsCollection    = "auth_sessions"
	LoginStatesCollection = "auth_login_states"
)

// Store persists users, sessions and sign-in attempts.
type Store interface {
	// FindUser returns one listed email or ErrUserNotFound.
	FindUser(ctx context.Context, email string) (User, error)
	// ListUsers returns every listed email ordered by address.
	ListUsers(ctx context.Context) ([]User, error)
	// SaveUser inserts or replaces a listed email.
	SaveUser(ctx context.Context, user User) error
	// DeleteUser removes a listed email or returns ErrUserNotFound.
	DeleteUser(ctx context.Context, email string) error
	// CreateSession stores a new session.
	CreateSession(ctx context.Context, session Session) error
	// FindSession returns an unexpired session or ErrSessionNotFound.
	FindSession(ctx context.Context, id string, now time.Time) (Session, error)
	// DeleteSession removes one session; a missing one is not an error.
	DeleteSession(ctx context.Context, id string) error
	// DeleteSessionsOf removes every session of an email.
	DeleteSessionsOf(ctx context.Context, email string) error
	// SaveLoginState stores a sign-in attempt.
	SaveLoginState(ctx context.Context, state LoginState) error
	// TakeLoginState returns and deletes an unexpired sign-in attempt, or ErrLoginStateNotFound.
	TakeLoginState(ctx context.Context, id string, now time.Time) (LoginState, error)
}

// MongoStore implements Store on MongoDB.
type MongoStore struct {
	users, sessions, states *mongo.Collection
}

// NewMongoStore binds the auth collections without I/O; a nil database fails.
func NewMongoStore(database *mongo.Database) (*MongoStore, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &MongoStore{users: database.Collection(UsersCollection), sessions: database.Collection(SessionsCollection),
		states: database.Collection(LoginStatesCollection)}, nil
}

// EnsureIndexes creates the TTL indexes that expire sessions and sign-in attempts, and the session lookup by email.
//
// Called by the bootstrap job before the server starts.
func EnsureIndexes(ctx context.Context, database *mongo.Database) error {
	expire := options.Index().SetExpireAfterSeconds(0)
	if _, err := database.Collection(SessionsCollection).Indexes().CreateMany(ctx, []mongo.IndexModel{
		{Keys: bson.D{{Key: "expires_at", Value: 1}}, Options: expire.SetName("ttl_expires_at")},
		{Keys: bson.D{{Key: "email", Value: 1}}, Options: options.Index().SetName("email")},
	}); err != nil {
		return fmt.Errorf("create auth session indexes: %w", err)
	}
	if _, err := database.Collection(LoginStatesCollection).Indexes().CreateOne(ctx, mongo.IndexModel{
		Keys: bson.D{{Key: "expires_at", Value: 1}}, Options: options.Index().SetExpireAfterSeconds(0).SetName("ttl_expires_at"),
	}); err != nil {
		return fmt.Errorf("create auth login state index: %w", err)
	}
	return nil
}

// FindUser implements Store.
func (s *MongoStore) FindUser(ctx context.Context, email string) (User, error) {
	var user User
	err := s.users.FindOne(ctx, bson.M{"_id": email}).Decode(&user)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return User{}, ErrUserNotFound
	}
	if err != nil {
		return User{}, fmt.Errorf("find auth user: %w", err)
	}
	return user, nil
}

// ListUsers implements Store.
func (s *MongoStore) ListUsers(ctx context.Context) ([]User, error) {
	cursor, err := s.users.Find(ctx, bson.M{}, options.Find().SetSort(bson.D{{Key: "_id", Value: 1}}))
	if err != nil {
		return nil, fmt.Errorf("list auth users: %w", err)
	}
	users := []User{}
	if err := cursor.All(ctx, &users); err != nil {
		return nil, fmt.Errorf("decode auth users: %w", err)
	}
	return users, nil
}

// SaveUser implements Store.
func (s *MongoStore) SaveUser(ctx context.Context, user User) error {
	if _, err := s.users.ReplaceOne(ctx, bson.M{"_id": user.Email}, user, options.Replace().SetUpsert(true)); err != nil {
		return fmt.Errorf("save auth user: %w", err)
	}
	return nil
}

// DeleteUser implements Store.
func (s *MongoStore) DeleteUser(ctx context.Context, email string) error {
	result, err := s.users.DeleteOne(ctx, bson.M{"_id": email})
	if err != nil {
		return fmt.Errorf("delete auth user: %w", err)
	}
	if result.DeletedCount == 0 {
		return ErrUserNotFound
	}
	return nil
}

// CreateSession implements Store.
func (s *MongoStore) CreateSession(ctx context.Context, session Session) error {
	if _, err := s.sessions.InsertOne(ctx, session); err != nil {
		return fmt.Errorf("create auth session: %w", err)
	}
	return nil
}

// FindSession implements Store; expiry is checked here because the TTL monitor runs only once a minute.
func (s *MongoStore) FindSession(ctx context.Context, id string, now time.Time) (Session, error) {
	var session Session
	err := s.sessions.FindOne(ctx, bson.M{"_id": id, "expires_at": bson.M{"$gt": now}}).Decode(&session)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return Session{}, ErrSessionNotFound
	}
	if err != nil {
		return Session{}, fmt.Errorf("find auth session: %w", err)
	}
	return session, nil
}

// DeleteSession implements Store.
func (s *MongoStore) DeleteSession(ctx context.Context, id string) error {
	if _, err := s.sessions.DeleteOne(ctx, bson.M{"_id": id}); err != nil {
		return fmt.Errorf("delete auth session: %w", err)
	}
	return nil
}

// DeleteSessionsOf implements Store.
func (s *MongoStore) DeleteSessionsOf(ctx context.Context, email string) error {
	if _, err := s.sessions.DeleteMany(ctx, bson.M{"email": email}); err != nil {
		return fmt.Errorf("delete auth sessions of user: %w", err)
	}
	return nil
}

// SaveLoginState implements Store.
func (s *MongoStore) SaveLoginState(ctx context.Context, state LoginState) error {
	if _, err := s.states.InsertOne(ctx, state); err != nil {
		return fmt.Errorf("save auth login state: %w", err)
	}
	return nil
}

// TakeLoginState implements Store; deleting on read makes every state single-use.
func (s *MongoStore) TakeLoginState(ctx context.Context, id string, now time.Time) (LoginState, error) {
	var state LoginState
	err := s.states.FindOneAndDelete(ctx, bson.M{"_id": id, "expires_at": bson.M{"$gt": now}}).Decode(&state)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return LoginState{}, ErrLoginStateNotFound
	}
	if err != nil {
		return LoginState{}, fmt.Errorf("take auth login state: %w", err)
	}
	return state, nil
}
