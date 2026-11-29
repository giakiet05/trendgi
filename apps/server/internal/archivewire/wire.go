// Package archivewire defines the private job API shared by the server and the archiver service
// (plan v0.8 section 3.14, ADR-0031).
//
// The server owns schedules, settings and run history; the archiver only executes one job at a time.
// A job is an ordered list of steps; the server's run ID is the job's idempotent command ID.
package archivewire

import (
	"errors"
	"fmt"
	"regexp"
	"slices"
	"time"
)

// StepType names one unit of archive work.
type StepType string

// Step types in the only order a job may list them.
const (
	// StepMeasure records MongoDB collection sizes and media bucket size into `storage_stats`.
	StepMeasure StepType = "MEASURE"
	// StepBackupMongo uploads a gzip mongodump archive, verifies its checksum and prunes old copies.
	StepBackupMongo StepType = "BACKUP_MONGO"
	// StepBackupMedia copies new media objects to the archive remote and checks the copy.
	StepBackupMedia StepType = "BACKUP_MEDIA"
	// StepCleanupMedia deletes local media older than the hot window that the remote already holds.
	StepCleanupMedia StepType = "CLEANUP_MEDIA"
	// StepRestoreMongo inserts the documents of one backup that are missing locally, never overwriting.
	StepRestoreMongo StepType = "RESTORE_MONGO"
	// StepRestoreMedia copies media objects back from the remote, optionally for a date range.
	StepRestoreMedia StepType = "RESTORE_MEDIA"
)

// StepOrder is the canonical execution order; BackupSteps and RestoreSteps never mix in one job.
var StepOrder = []StepType{StepMeasure, StepBackupMongo, StepBackupMedia, StepCleanupMedia, StepRestoreMongo, StepRestoreMedia}

// BackupSteps are the steps a scheduled or manual archive run may contain.
var BackupSteps = []StepType{StepMeasure, StepBackupMongo, StepBackupMedia, StepCleanupMedia}

// RestoreSteps are the steps a restore run may contain.
var RestoreSteps = []StepType{StepRestoreMongo, StepRestoreMedia}

// Job and step statuses.
const (
	StatusPending   = "PENDING"
	StatusRunning   = "RUNNING"
	StatusSucceeded = "SUCCEEDED"
	StatusFailed    = "FAILED"
	StatusSkipped   = "SKIPPED"
	StatusCancelled = "CANCELLED"
)

// Error codes of the private API.
const (
	CodeJobNotFound     = "JOB_NOT_FOUND"
	CodeWorkerBusy      = "WORKER_BUSY"
	CodeCommandConflict = "COMMAND_CONFLICT"
	CodeInvalidCommand  = "INVALID_COMMAND"
	CodeRemoteFailed    = "REMOTE_FAILED"
)

// Settings are the archive parameters the server snapshots into every job.
type Settings struct {
	// RetentionDaily is how many most recent days keep their newest Mongo backup.
	RetentionDaily int `json:"retention_daily" bson:"retention_daily"`
	// RetentionWeekly is how many most recent ISO weeks keep their newest Mongo backup.
	RetentionWeekly int `json:"retention_weekly" bson:"retention_weekly"`
	// MediaHotDays is the age after which a media object may leave local storage.
	MediaHotDays int `json:"media_hot_days" bson:"media_hot_days"`
	// CleanupEnabled must be true for CLEANUP_MEDIA to delete anything (default false, plan Q8).
	CleanupEnabled bool `json:"cleanup_enabled" bson:"cleanup_enabled"`
	// Timezone is the IANA zone that defines "day" and "week" for retention.
	Timezone string `json:"timezone" bson:"timezone"`
}

// Validate checks the ranges of every setting.
//
// Returns an error naming the first invalid field.
func (s Settings) Validate() error {
	switch {
	case s.RetentionDaily < 1 || s.RetentionDaily > 60:
		return errors.New("retention_daily must be between 1 and 60")
	case s.RetentionWeekly < 0 || s.RetentionWeekly > 52:
		return errors.New("retention_weekly must be between 0 and 52")
	case s.MediaHotDays < 7 || s.MediaHotDays > 3650:
		return errors.New("media_hot_days must be between 7 and 3650")
	}
	if s.Timezone == "" || s.Timezone == "Local" {
		return errors.New("timezone must be an IANA zone name")
	}
	if _, err := time.LoadLocation(s.Timezone); err != nil {
		return fmt.Errorf("timezone %q is unknown", s.Timezone)
	}
	return nil
}

// RestoreParams selects what a restore job brings back.
type RestoreParams struct {
	// Backup is the Mongo backup file name for RESTORE_MONGO.
	Backup string `json:"backup,omitempty" bson:"backup,omitempty"`
	// From and To bound the modification time of media objects for RESTORE_MEDIA; nil means unbounded.
	From *time.Time `json:"from,omitempty" bson:"from,omitempty"`
	To   *time.Time `json:"to,omitempty" bson:"to,omitempty"`
}

// Command is the body of `POST /internal/jobs`.
type Command struct {
	CommandID string         `json:"command_id"`
	Steps     []StepType     `json:"steps"`
	Settings  Settings       `json:"settings"`
	Restore   *RestoreParams `json:"restore,omitempty"`
}

// backupNamePattern matches the file names BACKUP_MONGO writes: <database>-<UTC timestamp>.archive.gz.
var backupNamePattern = regexp.MustCompile(`^([A-Za-z0-9_-]{1,64})-(\d{8}T\d{6}Z)\.archive\.gz$`)

// backupTimeLayout is the timestamp layout inside a backup name.
const backupTimeLayout = "20060102T150405Z"

// BackupName returns the archive file name of a database dump taken at the given time.
//
// Parameters:
//   - database: MongoDB database name.
//   - at: dump time; it is converted to UTC.
func BackupName(database string, at time.Time) string {
	return database + "-" + at.UTC().Format(backupTimeLayout) + ".archive.gz"
}

// ParseBackupName returns the database and dump time of a backup file name.
//
// Returns false when the name was not written by BACKUP_MONGO (which also rules out path separators).
func ParseBackupName(name string) (string, time.Time, bool) {
	match := backupNamePattern.FindStringSubmatch(name)
	if match == nil {
		return "", time.Time{}, false
	}
	at, err := time.Parse(backupTimeLayout, match[2])
	if err != nil {
		return "", time.Time{}, false
	}
	return match[1], at, true
}

// Validate checks the command ID, the step list and the parameters the steps need.
//
// Steps must be unique, in StepOrder, and either all backup steps or all restore steps.
// Returns an error describing the first problem.
func (c Command) Validate() error {
	if c.CommandID == "" || len(c.CommandID) > 128 {
		return errors.New("command_id is required (at most 128 characters)")
	}
	if len(c.Steps) == 0 {
		return errors.New("steps must list at least one step")
	}
	last := -1
	for _, step := range c.Steps {
		index := slices.Index(StepOrder, step)
		if index < 0 {
			return fmt.Errorf("unknown step %q", step)
		}
		if index <= last {
			return errors.New("steps must be unique and in canonical order")
		}
		last = index
	}
	restore := slices.ContainsFunc(c.Steps, func(s StepType) bool { return slices.Contains(RestoreSteps, s) })
	backup := slices.ContainsFunc(c.Steps, func(s StepType) bool { return slices.Contains(BackupSteps, s) })
	if restore && backup {
		return errors.New("restore steps cannot be combined with backup steps")
	}
	if err := c.Settings.Validate(); err != nil {
		return err
	}
	if slices.Contains(c.Steps, StepRestoreMongo) {
		if c.Restore == nil {
			return errors.New("RESTORE_MONGO needs restore.backup")
		}
		if _, _, ok := ParseBackupName(c.Restore.Backup); !ok {
			return errors.New("restore.backup is not a backup file name")
		}
	}
	if c.Restore != nil && c.Restore.From != nil && c.Restore.To != nil && !c.Restore.From.Before(*c.Restore.To) {
		return errors.New("restore.from must be before restore.to")
	}
	return nil
}

// StepState is the progress of one step of a job.
type StepState struct {
	Type       StepType       `json:"type" bson:"type"`
	Status     string         `json:"status" bson:"status"`
	StartedAt  *time.Time     `json:"started_at,omitempty" bson:"started_at,omitempty"`
	FinishedAt *time.Time     `json:"finished_at,omitempty" bson:"finished_at,omitempty"`
	Error      string         `json:"error,omitempty" bson:"error,omitempty"`
	Result     map[string]any `json:"result,omitempty" bson:"result,omitempty"`
}

// Job is the archiver's snapshot of one job, returned by every endpoint.
type Job struct {
	ID              string      `json:"id"`
	CommandID       string      `json:"command_id"`
	Status          string      `json:"status"`
	Steps           []StepState `json:"steps"`
	CancelRequested bool        `json:"cancel_requested"`
	CreatedAt       time.Time   `json:"created_at"`
	StartedAt       *time.Time  `json:"started_at,omitempty"`
	FinishedAt      *time.Time  `json:"finished_at,omitempty"`
}

// Terminal reports whether a job or step status is final.
func Terminal(status string) bool {
	return status == StatusSucceeded || status == StatusFailed || status == StatusCancelled || status == StatusSkipped
}

// Backup is one Mongo backup stored on the remote.
type Backup struct {
	Name     string    `json:"name"`
	Database string    `json:"database"`
	TakenAt  time.Time `json:"taken_at"`
	Size     int64     `json:"size_bytes"`
}

// ErrorBody is the error envelope of the private API.
type ErrorBody struct {
	Error struct {
		Code    string `json:"code"`
		Message string `json:"message"`
	} `json:"error"`
}

// StorageStatsCollection holds one measurement per MEASURE step; the server reads it for the storage chart.
const StorageStatsCollection = "storage_stats"

// CollectionSize is the size of one MongoDB collection.
type CollectionSize struct {
	Name         string `json:"name" bson:"name"`
	Documents    int64  `json:"documents" bson:"documents"`
	DataBytes    int64  `json:"data_bytes" bson:"data_bytes"`
	StorageBytes int64  `json:"storage_bytes" bson:"storage_bytes"`
	IndexBytes   int64  `json:"index_bytes" bson:"index_bytes"`
}

// MongoSize totals the collections of the measured database.
type MongoSize struct {
	DataBytes    int64            `json:"data_bytes" bson:"data_bytes"`
	StorageBytes int64            `json:"storage_bytes" bson:"storage_bytes"`
	IndexBytes   int64            `json:"index_bytes" bson:"index_bytes"`
	Collections  []CollectionSize `json:"collections" bson:"collections"`
}

// ObjectsSize is an object count and byte total of a bucket or remote folder.
type ObjectsSize struct {
	Objects int64 `json:"objects" bson:"objects"`
	Bytes   int64 `json:"bytes" bson:"bytes"`
}

// StorageStats is one MEASURE result; its ID is the run ID.
type StorageStats struct {
	ID     string      `json:"run_id" bson:"_id"`
	At     time.Time   `json:"at" bson:"at"`
	Mongo  MongoSize   `json:"mongo" bson:"mongo"`
	Media  ObjectsSize `json:"media" bson:"media"`
	Remote ObjectsSize `json:"remote" bson:"remote"`
}

// Drive error codes of the private API (ADR-0032).
const (
	// CodeDriveUnsupported means the archive remote is not a Google Drive remote.
	CodeDriveUnsupported = "DRIVE_UNSUPPORTED"
	// CodeInvalidDrive means a malformed Drive connection body.
	CodeInvalidDrive = "INVALID_DRIVE"
)

// Remote kinds reported by DriveStatus.
const (
	// RemoteKindDrive is an rclone remote such as `gdrive:folder`; connecting from the dashboard applies.
	RemoteKindDrive = "drive"
	// RemoteKindLocal is a plain directory path (local stack, external disk).
	RemoteKindLocal = "local"
	// RemoteKindOther is an rclone remote of another type (S3, SFTP...), configured by hand.
	RemoteKindOther = "other"
)

// Drive status problems reported by DriveStatus.Problem.
const (
	// DriveProblemTokenInvalid means Google refused the token (revoked or expired); reconnect.
	DriveProblemTokenInvalid = "TOKEN_INVALID"
	// DriveProblemUnreachable means rclone could not read the account for another reason.
	DriveProblemUnreachable = "REMOTE_UNREACHABLE"
)

// DriveQuota is the storage of the connected account as `rclone about` reports it.
type DriveQuota struct {
	TotalBytes   *int64 `json:"total_bytes"`
	UsedBytes    *int64 `json:"used_bytes"`
	FreeBytes    *int64 `json:"free_bytes"`
	TrashedBytes *int64 `json:"trashed_bytes"`
}

// DriveStatus is the body of `GET /internal/drive`.
type DriveStatus struct {
	// Kind is RemoteKindDrive, RemoteKindLocal or RemoteKindOther.
	Kind string `json:"kind"`
	// Remote is ARCHIVER_REMOTE, e.g. `gdrive:socitrend-archive`.
	Remote string `json:"remote"`
	// RemoteName is the rclone remote (the part before `:`), empty for a local path.
	RemoteName string `json:"remote_name"`
	// Configured is true when rclone.conf holds a section for RemoteName.
	Configured bool `json:"configured"`
	// Email is the Google account; empty when the remote was configured outside the dashboard.
	Email string `json:"email"`
	// ConnectedAt and ConnectedBy are recorded by a dashboard connection.
	ConnectedAt *time.Time `json:"connected_at"`
	ConnectedBy string     `json:"connected_by"`
	// Quota is nil when the account could not be read.
	Quota *DriveQuota `json:"quota"`
	// Problem is empty, DriveProblemTokenInvalid or DriveProblemUnreachable.
	Problem string `json:"problem"`
	// CheckedAt is when the archiver asked rclone.
	CheckedAt time.Time `json:"checked_at"`
}

// DriveConnection is the body of `PUT /internal/drive`: an OAuth token for the archive remote.
type DriveConnection struct {
	ClientID     string `json:"client_id"`
	ClientSecret string `json:"client_secret"`
	// Token is the rclone token JSON: access_token, token_type, refresh_token, expiry.
	Token       DriveToken `json:"token"`
	Email       string     `json:"email"`
	ConnectedBy string     `json:"connected_by"`
}

// DriveToken is the OAuth token in the shape rclone stores in rclone.conf.
type DriveToken struct {
	AccessToken  string    `json:"access_token"`
	TokenType    string    `json:"token_type"`
	RefreshToken string    `json:"refresh_token"`
	Expiry       time.Time `json:"expiry"`
}

// Validate checks the fields rclone needs to refresh the token.
//
// Returns an error naming the first missing field.
func (c DriveConnection) Validate() error {
	switch {
	case c.ClientID == "" || c.ClientSecret == "":
		return errors.New("client_id and client_secret are required")
	case c.Token.RefreshToken == "":
		return errors.New("token.refresh_token is required")
	case c.Token.AccessToken == "":
		return errors.New("token.access_token is required")
	}
	return nil
}
