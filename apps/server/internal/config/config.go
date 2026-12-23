// Package config loads and validates process configuration.
package config

import (
	"fmt"
	"os"
	"strconv"
	"strings"
	"time"
)

const (
	envAppEnvironment     = "APP_ENV"
	envAppMode            = "APP_MODE"
	envBacktestEnabled    = "BACKTEST_ENABLED"
	envAppVersion         = "APP_VERSION"
	envHTTPPort           = "HTTP_PORT"
	envReadHeaderTimeout  = "HTTP_READ_HEADER_TIMEOUT"
	envIdleTimeout        = "HTTP_IDLE_TIMEOUT"
	envShutdownTimeout    = "HTTP_SHUTDOWN_TIMEOUT"
	envReadinessTimeout   = "HTTP_READINESS_TIMEOUT"
	envMongoDBURI         = "MONGODB_URI"
	envMongoDBDatabase    = "MONGODB_DATABASE"
	envMongoDBConnect     = "MONGODB_CONNECT_TIMEOUT"
	envMongoDBOperation   = "MONGODB_OPERATION_TIMEOUT"
	envMongoDBMaxPoolSize = "MONGODB_MAX_POOL_SIZE"
	defaultAppVersion     = "dev"
	defaultHTTPPort       = 8080
	defaultReadHeader     = 5 * time.Second
	defaultIdle           = 60 * time.Second
	defaultShutdown       = 10 * time.Second
	defaultReadiness      = 2 * time.Second
	defaultMongoConnect   = 5 * time.Second
	defaultMongoOperation = 5 * time.Second
	defaultMongoPoolSize  = 20
)

// Environment identifies the application runtime environment.
type Environment string

const (
	// EnvironmentDevelopment enables local development behavior.
	EnvironmentDevelopment Environment = "development"
	// EnvironmentTest identifies automated test execution.
	EnvironmentTest Environment = "test"
	// EnvironmentProduction identifies a production deployment.
	EnvironmentProduction Environment = "production"
)

// Mode is the system mode: which features the deployment exposes, independent of APP_ENV.
type Mode string

const (
	// ModeDev enables development-only features such as backtest series (ADR-0020).
	ModeDev Mode = "dev"
	// ModeProduction exposes only the features meant for live operation.
	ModeProduction Mode = "production"
)

// Config contains the validated configuration required to build the server.
type Config struct {
	Environment Environment
	Mode        Mode
	// BacktestEnabled allows admin backtest series and authenticated admin namespace previews independently of APP_MODE.
	BacktestEnabled bool
	// Version is the release tag the deployment runs (APP_VERSION, set from Coolify's TAG); "dev" when unset.
	// RedisURL configures optional reconstructible API caching; empty disables Redis.
	RedisURL   string
	Version    string
	HTTP       HTTPConfig
	MongoDB    MongoDBConfig
	Scrapers   ScraperConfig
	Processor  ProcessorConfig
	Processing ProcessingConfig
	Auth       AuthConfig
	Backup     BackupConfig
	Notify     NotifyConfig
}

// HTTPConfig contains listener and lifecycle timeout settings.
type HTTPConfig struct {
	Port              int
	ReadHeaderTimeout time.Duration
	IdleTimeout       time.Duration
	ShutdownTimeout   time.Duration
	ReadinessTimeout  time.Duration
}

// MongoDBConfig contains MongoDB connection, timeout, and pool settings.
type MongoDBConfig struct {
	URI              string
	Database         string
	ConnectTimeout   time.Duration
	OperationTimeout time.Duration
	MaxPoolSize      uint64
}

// lookupFunc resolves one environment variable without exposing global process
// state to configuration tests.
type lookupFunc func(key string) (string, bool)

// Load reads process environment variables and returns validated configuration.
func Load() (Config, error) {
	return load(os.LookupEnv)
}

// load reads configuration through the supplied lookup function.
func load(lookup lookupFunc) (Config, error) {
	environment, err := parseEnvironment(valueOrDefault(lookup, envAppEnvironment, string(EnvironmentDevelopment)))
	if err != nil {
		return Config{}, err
	}

	mode, err := parseMode(valueOrDefault(lookup, envAppMode, string(ModeProduction)))
	if err != nil {
		return Config{}, err
	}

	backtestEnabled, err := parseOptionalBool(lookup, envBacktestEnabled, mode == ModeDev)
	if err != nil {
		return Config{}, err
	}

	port, err := parsePort(valueOrDefault(lookup, envHTTPPort, strconv.Itoa(defaultHTTPPort)))
	if err != nil {
		return Config{}, err
	}

	readHeaderTimeout, err := parsePositiveDuration(lookup, envReadHeaderTimeout, defaultReadHeader)
	if err != nil {
		return Config{}, err
	}

	idleTimeout, err := parsePositiveDuration(lookup, envIdleTimeout, defaultIdle)
	if err != nil {
		return Config{}, err
	}

	shutdownTimeout, err := parsePositiveDuration(lookup, envShutdownTimeout, defaultShutdown)
	if err != nil {
		return Config{}, err
	}

	readinessTimeout, err := parsePositiveDuration(lookup, envReadinessTimeout, defaultReadiness)
	if err != nil {
		return Config{}, err
	}

	mongoURI, err := parseRequiredString(lookup, envMongoDBURI)
	if err != nil {
		return Config{}, err
	}

	mongoDatabase, err := parseRequiredString(lookup, envMongoDBDatabase)
	if err != nil {
		return Config{}, err
	}

	mongoConnectTimeout, err := parsePositiveDuration(lookup, envMongoDBConnect, defaultMongoConnect)
	if err != nil {
		return Config{}, err
	}

	mongoOperationTimeout, err := parsePositiveDuration(lookup, envMongoDBOperation, defaultMongoOperation)
	if err != nil {
		return Config{}, err
	}

	mongoMaxPoolSize, err := parsePositiveUint64(
		valueOrDefault(lookup, envMongoDBMaxPoolSize, strconv.FormatUint(defaultMongoPoolSize, 10)),
		envMongoDBMaxPoolSize,
	)
	if err != nil {
		return Config{}, err
	}

	scrapers, err := loadScrapers(lookup)
	if err != nil {
		return Config{}, err
	}
	processor, err := loadProcessor(lookup)
	if err != nil {
		return Config{}, err
	}
	processing, err := loadProcessing(lookup)
	if err != nil {
		return Config{}, err
	}
	auth, err := loadAuth(lookup, mode)
	if err != nil {
		return Config{}, err
	}
	backupConfig, err := loadBackup(lookup, auth)
	if err != nil {
		return Config{}, err
	}
	notifyConfig, err := loadNotify(lookup, auth, mode)
	if err != nil {
		return Config{}, err
	}
	return Config{
		Auth:            auth,
		Backup:          backupConfig,
		Notify:          notifyConfig,
		Scrapers:        scrapers,
		Processor:       processor,
		Processing:      processing,
		Environment:     environment,
		Mode:            mode,
		BacktestEnabled: backtestEnabled,
		Version:         valueOrDefault(lookup, envAppVersion, defaultAppVersion),
		RedisURL:        valueOrDefault(lookup, "API_CACHE_REDIS_URL", ""),
		HTTP: HTTPConfig{
			Port:              port,
			ReadHeaderTimeout: readHeaderTimeout,
			IdleTimeout:       idleTimeout,
			ShutdownTimeout:   shutdownTimeout,
			ReadinessTimeout:  readinessTimeout,
		},
		MongoDB: MongoDBConfig{
			URI:              mongoURI,
			Database:         mongoDatabase,
			ConnectTimeout:   mongoConnectTimeout,
			OperationTimeout: mongoOperationTimeout,
			MaxPoolSize:      mongoMaxPoolSize,
		},
	}, nil
}

// valueOrDefault returns a trimmed environment value or its default when unset.
func valueOrDefault(lookup lookupFunc, key string, fallback string) string {
	value, exists := lookup(key)
	if !exists || strings.TrimSpace(value) == "" {
		return fallback
	}

	return strings.TrimSpace(value)
}

// parseEnvironment validates one supported application environment.
func parseEnvironment(value string) (Environment, error) {
	environment := Environment(strings.ToLower(strings.TrimSpace(value)))
	switch environment {
	case EnvironmentDevelopment, EnvironmentTest, EnvironmentProduction:
		return environment, nil
	default:
		return "", fmt.Errorf(
			"%s must be one of development, test, or production: %q",
			envAppEnvironment,
			value,
		)
	}
}

// parsePort validates a TCP port number.
func parsePort(value string) (int, error) {
	port, err := strconv.Atoi(strings.TrimSpace(value))
	if err != nil || port < 1 || port > 65535 {
		return 0, fmt.Errorf("%s must be an integer between 1 and 65535: %q", envHTTPPort, value)
	}

	return port, nil
}

// parsePositiveDuration parses a positive duration from environment input.
func parsePositiveDuration(lookup lookupFunc, key string, fallback time.Duration) (time.Duration, error) {
	raw := valueOrDefault(lookup, key, fallback.String())
	duration, err := time.ParseDuration(raw)
	if err != nil || duration <= 0 {
		return 0, fmt.Errorf("%s must be a positive Go duration: %q", key, raw)
	}

	return duration, nil
}

// parseRequiredString returns one required nonempty environment value.
func parseRequiredString(lookup lookupFunc, key string) (string, error) {
	value, exists := lookup(key)
	if !exists || strings.TrimSpace(value) == "" {
		return "", fmt.Errorf("%s is required", key)
	}

	return strings.TrimSpace(value), nil
}

// parsePositiveUint64 parses one positive unsigned integer setting.
func parsePositiveUint64(value string, key string) (uint64, error) {
	parsed, err := strconv.ParseUint(strings.TrimSpace(value), 10, 64)
	if err != nil || parsed == 0 {
		return 0, fmt.Errorf("%s must be a positive integer: %q", key, value)
	}

	return parsed, nil
}

// parseMode validates the system mode; an unset mode is production so dev-only features stay off by default.
func parseMode(value string) (Mode, error) {
	mode := Mode(strings.ToLower(strings.TrimSpace(value)))
	switch mode {
	case ModeDev, ModeProduction:
		return mode, nil
	default:
		return "", fmt.Errorf("%s must be dev or production: %q", envAppMode, value)
	}
}

// parseOptionalBool parses an optional boolean environment variable, returning fallback when unset or blank.
func parseOptionalBool(lookup lookupFunc, key string, fallback bool) (bool, error) {
	raw, exists := lookup(key)
	if !exists || strings.TrimSpace(raw) == "" {
		return fallback, nil
	}
	parsed, err := strconv.ParseBool(strings.TrimSpace(raw))
	if err != nil {
		return false, fmt.Errorf("%s must be a boolean: %q", key, raw)
	}
	return parsed, nil
}
