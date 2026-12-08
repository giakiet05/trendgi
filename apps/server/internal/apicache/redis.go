package apicache

import (
	"context"
	"errors"
	"time"

	"github.com/google/uuid"
	"github.com/redis/go-redis/v9"
)

const generationKey = "thesis:api:v1:generation"

// RedisStore persists reconstructible API data; generation tokens prevent stale loaders resurrecting entries.
type RedisStore struct{ client *redis.Client }

// Open builds a bounded Redis pool from a URL without exposing connection credentials in errors.
func Open(url string) (*RedisStore, error) {
	options, err := redis.ParseURL(url)
	if err != nil {
		return nil, errors.New("invalid API cache Redis URL")
	}
	options.DialTimeout = 100 * time.Millisecond
	options.ReadTimeout = 100 * time.Millisecond
	options.WriteTimeout = 100 * time.Millisecond
	options.PoolSize = 8
	options.MaxRetries = -1
	options.ContextTimeoutEnabled = true
	return &RedisStore{client: redis.NewClient(options)}, nil
}

// Generation returns the shared epoch, initializing a unique token after eviction or restart.
func (s *RedisStore) Generation(ctx context.Context) (string, error) {
	if err := s.client.SetNX(ctx, generationKey, uuid.NewString(), 0).Err(); err != nil {
		return "", err
	}
	return s.client.Get(ctx, generationKey).Result()
}

// Get reads serialized data; redis.Nil is a normal miss handled by the manager.
func (s *RedisStore) Get(ctx context.Context, key string) ([]byte, error) {
	return s.client.Get(ctx, key).Bytes()
}

// Put atomically stores data only while the generation used by its loader remains current.
func (s *RedisStore) Put(ctx context.Context, key, generation string, data []byte, ttl time.Duration) error {
	return s.client.Eval(ctx, `if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('SET', KEYS[2], ARGV[2], 'PX', ARGV[3]) end return 0`, []string{generationKey, key}, generation, data, ttl.Milliseconds()).Err()
}

// Invalidate changes the shared epoch; old entries expire naturally and cannot become current again.
func (s *RedisStore) Invalidate(ctx context.Context) error {
	return s.client.Set(ctx, generationKey, uuid.NewString(), 0).Err()
}

// Close releases the Redis pool.
func (s *RedisStore) Close() error { return s.client.Close() }
