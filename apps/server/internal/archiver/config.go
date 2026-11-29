package archiver

import (
	"errors"
	"fmt"
	"strconv"
	"time"
)

// LoadConfig reads the archiver environment through lookup.
//
// Required: MONGODB_URI, MONGODB_DATABASE, ARCHIVER_REMOTE. Optional: ARCHIVER_PORT (8080),
// ARCHIVER_MEDIA_REMOTE (minio:), MEDIA_S3_BUCKET (thesis-media), ARCHIVER_WORK_DIR (/work),
// ARCHIVER_STEP_TIMEOUT (6h), RCLONE_CONFIG (/config/rclone/rclone.conf).
//
// Errors: a missing required value or an unparsable optional one.
func LoadConfig(lookup func(string) (string, bool)) (Config, error) {
	get := func(key, fallback string) string {
		if value, ok := lookup(key); ok && value != "" {
			return value
		}
		return fallback
	}
	cfg := Config{MongoURI: get("MONGODB_URI", ""), Database: get("MONGODB_DATABASE", ""), Remote: get("ARCHIVER_REMOTE", ""),
		MediaRemote: get("ARCHIVER_MEDIA_REMOTE", "minio:"), MediaBucket: get("MEDIA_S3_BUCKET", "thesis-media"), WorkDir: get("ARCHIVER_WORK_DIR", "/work"),
		RcloneConfig: get("RCLONE_CONFIG", "/config/rclone/rclone.conf")}
	if cfg.MongoURI == "" || cfg.Database == "" {
		return cfg, errors.New("MONGODB_URI and MONGODB_DATABASE are required")
	}
	if cfg.Remote == "" {
		return cfg, errors.New("ARCHIVER_REMOTE is required, e.g. gdrive:socitrend-archive")
	}
	port, err := strconv.Atoi(get("ARCHIVER_PORT", "8080"))
	if err != nil || port < 1 || port > 65535 {
		return cfg, errors.New("ARCHIVER_PORT must be a TCP port")
	}
	cfg.Port = port
	timeout, err := time.ParseDuration(get("ARCHIVER_STEP_TIMEOUT", "6h"))
	if err != nil || timeout < time.Minute {
		return cfg, fmt.Errorf("ARCHIVER_STEP_TIMEOUT must be a duration of at least 1m")
	}
	cfg.StepTimeout = timeout
	return cfg, nil
}
