package archiver

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/archivewire"
)

// Config is the archiver's environment (see apps/server/.env.example).
type Config struct {
	// Port of the private HTTP API.
	Port int
	// MongoURI and Database identify the database to dump and restore; the URI only reaches the tools
	// through a 0600 config file, never through process arguments.
	MongoURI string
	Database string
	// Remote is the rclone path of the archive, e.g. `gdrive:socitrend-archive`.
	Remote string
	// MediaRemote is the rclone remote of the media storage (default `minio:`), MediaBucket its bucket.
	MediaRemote string
	MediaBucket string
	// WorkDir holds the dump file while it is uploaded or restored.
	WorkDir string
	// RcloneConfig is the rclone.conf path the Drive connection writes (ADR-0032).
	RcloneConfig string
	// StepTimeout bounds one step.
	StepTimeout time.Duration
}

// StepExecutor runs one step of a job.
type StepExecutor interface {
	// Run executes the step and returns its result counters.
	//
	// A skipStep error marks the step SKIPPED instead of FAILED.
	Run(ctx context.Context, runID string, step archivewire.StepType, command archivewire.Command) (map[string]any, error)
}

// skipStep reports a step that had nothing to do by design (for example cleanup switched off).
type skipStep struct{ reason string }

// Error returns the reason.
func (s skipStep) Error() string { return s.reason }

// Steps implements StepExecutor with the external tools.
type Steps struct {
	cfg        Config
	runner     Runner
	rclone     Rclone
	store      Store
	logs       LogSink
	now        func() time.Time
	toolConfig string
}

// NewSteps wires the step implementations and writes the mongo tools config file into the work dir.
//
// Errors: missing dependencies or an unwritable work dir.
func NewSteps(cfg Config, runner Runner, store Store, logs LogSink) (*Steps, error) {
	if runner == nil || store == nil || logs == nil {
		return nil, errors.New("runner, store and log sink are required")
	}
	if cfg.Remote == "" || cfg.MediaRemote == "" || cfg.MediaBucket == "" || cfg.Database == "" || cfg.WorkDir == "" {
		return nil, errors.New("remote, media remote, media bucket, database and work dir are required")
	}
	if err := os.MkdirAll(cfg.WorkDir, 0o700); err != nil {
		return nil, fmt.Errorf("create work dir: %w", err)
	}
	toolConfig := filepath.Join(cfg.WorkDir, ".mongo-tools.yaml")
	// YAML single-quoted scalar: a quote inside is written twice.
	content := "uri: '" + strings.ReplaceAll(cfg.MongoURI, "'", "''") + "'\n"
	if err := os.WriteFile(toolConfig, []byte(content), 0o600); err != nil {
		return nil, fmt.Errorf("write mongo tools config: %w", err)
	}
	return &Steps{cfg: cfg, runner: runner, rclone: Rclone{runner: runner}, store: store, logs: logs, now: time.Now, toolConfig: toolConfig}, nil
}

// mongoDir is the remote folder of the Mongo backups.
func (s *Steps) mongoDir() string { return JoinRemote(s.cfg.Remote, "mongo") }

// mediaSource is the media bucket as an rclone path.
func (s *Steps) mediaSource() string { return JoinRemote(s.cfg.MediaRemote, s.cfg.MediaBucket) }

// mediaCopy is the bucket's copy on the archive remote; object keys are kept unchanged below it.
func (s *Steps) mediaCopy() string { return JoinRemote(s.cfg.Remote, "media/"+s.cfg.MediaBucket) }

// Run dispatches one step.
func (s *Steps) Run(ctx context.Context, runID string, step archivewire.StepType, command archivewire.Command) (map[string]any, error) {
	switch step {
	case archivewire.StepMeasure:
		return s.measure(ctx, runID)
	case archivewire.StepBackupMongo:
		return s.backupMongo(ctx, runID, command.Settings)
	case archivewire.StepBackupMedia:
		return s.backupMedia(ctx, runID)
	case archivewire.StepCleanupMedia:
		return s.cleanupMedia(ctx, runID, command.Settings)
	case archivewire.StepRestoreMongo:
		return s.restoreMongo(ctx, runID, command.Restore)
	case archivewire.StepRestoreMedia:
		return s.restoreMedia(ctx, runID, command.Restore)
	default:
		return nil, fmt.Errorf("unknown step %q", step)
	}
}

// measure stores collection sizes, the media bucket size and the archive size.
func (s *Steps) measure(ctx context.Context, runID string) (map[string]any, error) {
	mongoSize, err := s.store.MongoSize(ctx)
	if err != nil {
		return nil, err
	}
	mediaObjects, mediaBytes, err := s.rclone.Size(ctx, s.mediaSource())
	if err != nil {
		return nil, fmt.Errorf("measure media bucket: %w", err)
	}
	remoteObjects, remoteBytes, err := s.rclone.Size(ctx, s.cfg.Remote)
	if err != nil {
		return nil, fmt.Errorf("measure archive remote: %w", err)
	}
	stats := archivewire.StorageStats{ID: runID, At: s.now().UTC(), Mongo: mongoSize,
		Media: archivewire.ObjectsSize{Objects: mediaObjects, Bytes: mediaBytes}, Remote: archivewire.ObjectsSize{Objects: remoteObjects, Bytes: remoteBytes}}
	if err := s.store.SaveStorageStats(ctx, stats); err != nil {
		return nil, err
	}
	result := map[string]any{"mongo_storage_bytes": mongoSize.StorageBytes, "mongo_data_bytes": mongoSize.DataBytes, "mongo_index_bytes": mongoSize.IndexBytes,
		"collections": len(mongoSize.Collections), "media_objects": mediaObjects, "media_bytes": mediaBytes, "remote_objects": remoteObjects, "remote_bytes": remoteBytes}
	s.logs.Log(ctx, runID, archivewire.StepMeasure, "INFO", "storage measured", result)
	return result, nil
}

// progress returns a ProgressFunc that writes INFO lines into the run log of one step.
func (s *Steps) progress(ctx context.Context, runID string, step archivewire.StepType) ProgressFunc {
	return func(message string, fields map[string]any) { s.logs.Log(ctx, runID, step, "INFO", message, fields) }
}

// backupMongo dumps the database, uploads it, verifies the uploaded copy and prunes old backups.
func (s *Steps) backupMongo(ctx context.Context, runID string, settings archivewire.Settings) (map[string]any, error) {
	name := archivewire.BackupName(s.cfg.Database, s.now())
	local := filepath.Join(s.cfg.WorkDir, name)
	defer s.removeLocal(ctx, runID, archivewire.StepBackupMongo, local)
	file, err := os.OpenFile(local, os.O_CREATE|os.O_TRUNC|os.O_WRONLY, 0o600) // #nosec G304 -- name built by BackupName
	if err != nil {
		return nil, fmt.Errorf("create dump file: %w", err)
	}
	hash := sha256.New()
	counter := &countingWriter{}
	s.logs.Log(ctx, runID, archivewire.StepBackupMongo, "INFO", "mongodump started", map[string]any{"backup": name})
	dumpErr := s.runner.Run(ctx, Command{Name: "mongodump", Args: []string{"--config=" + s.toolConfig, "--db=" + s.cfg.Database, "--gzip", "--archive"},
		Stdout: io.MultiWriter(file, hash, counter), Stderr: newMongoProgress(s.progress(ctx, runID, archivewire.StepBackupMongo))})
	if closeErr := file.Close(); dumpErr == nil && closeErr != nil {
		dumpErr = fmt.Errorf("close dump file: %w", closeErr)
	}
	if dumpErr != nil {
		return nil, dumpErr
	}
	digest := hex.EncodeToString(hash.Sum(nil))
	s.logs.Log(ctx, runID, archivewire.StepBackupMongo, "INFO", "dump written", map[string]any{"backup": name, "size_bytes": counter.n, "sha256": digest})
	destination := JoinRemote(s.mongoDir(), name)
	if err := s.rclone.CopyTo(ctx, local, destination, s.progress(ctx, runID, archivewire.StepBackupMongo)); err != nil {
		return nil, fmt.Errorf("upload dump: %w", err)
	}
	// Read the uploaded copy back: the copy that matters is the one on the remote, not the local file.
	remoteHash := sha256.New()
	if err := s.rclone.Cat(ctx, destination, remoteHash); err != nil {
		return nil, fmt.Errorf("download dump for verification: %w", err)
	}
	if got := hex.EncodeToString(remoteHash.Sum(nil)); got != digest {
		return nil, fmt.Errorf("uploaded dump checksum %s differs from local %s", got, digest)
	}
	if err := s.rclone.Rcat(ctx, destination+".sha256", strings.NewReader(digest+"  "+name+"\n")); err != nil {
		return nil, fmt.Errorf("upload checksum file: %w", err)
	}
	s.logs.Log(ctx, runID, archivewire.StepBackupMongo, "INFO", "upload verified", map[string]any{"backup": name, "sha256": digest})
	pruned, kept, err := s.prune(ctx, runID, settings)
	if err != nil {
		return nil, err
	}
	return map[string]any{"backup": name, "size_bytes": counter.n, "sha256": digest, "pruned": len(pruned), "kept": kept}, nil
}

// prune deletes backups of this database that the retention policy no longer keeps.
func (s *Steps) prune(ctx context.Context, runID string, settings archivewire.Settings) ([]string, int, error) {
	backups, err := s.ListBackups(ctx)
	if err != nil {
		return nil, 0, fmt.Errorf("list backups for pruning: %w", err)
	}
	location, err := time.LoadLocation(settings.Timezone)
	if err != nil {
		return nil, 0, fmt.Errorf("load retention timezone: %w", err)
	}
	times := make([]time.Time, 0, len(backups))
	for _, backup := range backups {
		times = append(times, backup.TakenAt)
	}
	keep := KeepBackups(times, settings.RetentionDaily, settings.RetentionWeekly, location)
	var pruned []string
	for _, backup := range backups {
		if keep[backup.TakenAt.UnixNano()] {
			continue
		}
		path := JoinRemote(s.mongoDir(), backup.Name)
		if err := s.rclone.DeleteFile(ctx, path); err != nil {
			return pruned, len(keep), fmt.Errorf("delete old backup %s: %w", backup.Name, err)
		}
		if err := s.rclone.DeleteFile(ctx, path+".sha256"); err != nil {
			s.logs.Log(ctx, runID, archivewire.StepBackupMongo, "WARNING", "checksum file of pruned backup not deleted", map[string]any{"backup": backup.Name, "error": err.Error()})
		}
		pruned = append(pruned, backup.Name)
		s.logs.Log(ctx, runID, archivewire.StepBackupMongo, "INFO", "old backup pruned", map[string]any{"backup": backup.Name})
	}
	return pruned, len(keep), nil
}

// ListBackups returns the backups of the configured database on the remote, newest first.
//
// Errors: rclone failures.
func (s *Steps) ListBackups(ctx context.Context) ([]archivewire.Backup, error) {
	objects, err := s.rclone.LsJSON(ctx, s.mongoDir(), false)
	if err != nil {
		return nil, err
	}
	backups := []archivewire.Backup{}
	for _, object := range objects {
		database, at, ok := archivewire.ParseBackupName(object.Name)
		if !ok || database != s.cfg.Database {
			continue
		}
		backups = append(backups, archivewire.Backup{Name: object.Name, Database: database, TakenAt: at, Size: object.Size})
	}
	sort.Slice(backups, func(i, j int) bool { return backups[i].TakenAt.After(backups[j].TakenAt) })
	return backups, nil
}

// backupMedia copies new media objects to the remote and checks that every local object is there.
func (s *Steps) backupMedia(ctx context.Context, runID string) (map[string]any, error) {
	copied, err := s.rclone.Copy(ctx, s.mediaSource(), s.mediaCopy(), s.progress(ctx, runID, archivewire.StepBackupMedia))
	if err != nil {
		return nil, fmt.Errorf("copy media: %w", err)
	}
	s.logs.Log(ctx, runID, archivewire.StepBackupMedia, "INFO", "media copied", map[string]any{"copied": copied})
	if err := s.rclone.Check(ctx, s.mediaSource(), s.mediaCopy()); err != nil {
		return nil, fmt.Errorf("check media copy: %w", err)
	}
	s.logs.Log(ctx, runID, archivewire.StepBackupMedia, "INFO", "media copy checked", nil)
	return map[string]any{"copied": copied, "checked": true}, nil
}

// cleanupMedia deletes local media older than the hot window that the remote holds, except evidence of open trends.
func (s *Steps) cleanupMedia(ctx context.Context, runID string, settings archivewire.Settings) (map[string]any, error) {
	if !settings.CleanupEnabled {
		return nil, skipStep{reason: "cleanup is disabled in the archive settings"}
	}
	protected, err := s.store.ProtectedMediaKeys(ctx)
	if err != nil {
		return nil, err
	}
	local, err := s.rclone.LsJSON(ctx, s.mediaSource(), true)
	if err != nil {
		return nil, fmt.Errorf("list local media: %w", err)
	}
	remote, err := s.rclone.LsJSON(ctx, s.mediaCopy(), true)
	if err != nil {
		return nil, fmt.Errorf("list remote media: %w", err)
	}
	cutoff := s.now().Add(-time.Duration(settings.MediaHotDays) * 24 * time.Hour)
	plan := PlanCleanup(local, remote, protected, cutoff)
	result := map[string]any{"deleted": len(plan.Delete), "deleted_bytes": plan.Bytes, "protected": plan.Protected, "not_on_remote": plan.NotOnRemote, "cutoff": cutoff.UTC()}
	if len(plan.Delete) > 0 {
		list := filepath.Join(s.cfg.WorkDir, "cleanup-"+runID+".txt")
		var content bytes.Buffer
		for _, object := range plan.Delete {
			content.WriteString(object.Path + "\n")
		}
		if err := os.WriteFile(list, content.Bytes(), 0o600); err != nil {
			return nil, fmt.Errorf("write cleanup list: %w", err)
		}
		defer s.removeLocal(ctx, runID, archivewire.StepCleanupMedia, list)
		if err := s.rclone.DeleteListed(ctx, s.mediaSource(), list); err != nil {
			return nil, fmt.Errorf("delete local media: %w", err)
		}
	}
	s.logs.Log(ctx, runID, archivewire.StepCleanupMedia, "INFO", "local media cleaned up", result)
	return result, nil
}

// restoreSummary matches mongorestore's final line.
var restoreSummary = regexp.MustCompile(`(\d+) document\(s\) restored successfully\. (\d+) document\(s\) failed to restore`)

// restoreMongo downloads one backup, verifies it and inserts its missing documents (no --drop, no overwrite).
func (s *Steps) restoreMongo(ctx context.Context, runID string, params *archivewire.RestoreParams) (map[string]any, error) {
	if params == nil {
		return nil, errors.New("restore needs a backup name")
	}
	database, _, ok := archivewire.ParseBackupName(params.Backup)
	if !ok {
		return nil, errors.New("restore backup is not a backup file name")
	}
	if database != s.cfg.Database {
		return nil, fmt.Errorf("backup belongs to database %q, not %q", database, s.cfg.Database)
	}
	local := filepath.Join(s.cfg.WorkDir, params.Backup)
	defer s.removeLocal(ctx, runID, archivewire.StepRestoreMongo, local)
	source := JoinRemote(s.mongoDir(), params.Backup)
	if err := s.rclone.CopyTo(ctx, source, local, s.progress(ctx, runID, archivewire.StepRestoreMongo)); err != nil {
		return nil, fmt.Errorf("download backup: %w", err)
	}
	digest, err := fileSHA256(local)
	if err != nil {
		return nil, err
	}
	var sidecar bytes.Buffer
	if err := s.rclone.Cat(ctx, source+".sha256", &sidecar); err != nil {
		s.logs.Log(ctx, runID, archivewire.StepRestoreMongo, "WARNING", "checksum file missing, restoring unverified", map[string]any{"backup": params.Backup})
	} else if expected, _, _ := strings.Cut(strings.TrimSpace(sidecar.String()), " "); expected != digest {
		return nil, fmt.Errorf("downloaded backup checksum %s differs from recorded %s", digest, expected)
	}
	s.logs.Log(ctx, runID, archivewire.StepRestoreMongo, "INFO", "mongorestore started", map[string]any{"backup": params.Backup, "sha256": digest})
	tail := &tailBuffer{limit: 64 << 10}
	if err := s.runner.Run(ctx, Command{Name: "mongorestore", Args: []string{"--config=" + s.toolConfig, "--gzip", "--archive=" + local,
		"--nsInclude=" + s.cfg.Database + ".*"}, Stderr: io.MultiWriter(tail, newMongoProgress(s.progress(ctx, runID, archivewire.StepRestoreMongo)))}); err != nil {
		return nil, err
	}
	result := map[string]any{"backup": params.Backup, "sha256": digest}
	if match := restoreSummary.FindStringSubmatch(tail.String()); match != nil {
		restored, _ := strconv.ParseInt(match[1], 10, 64)
		existing, _ := strconv.ParseInt(match[2], 10, 64)
		// Documents that "failed" are the ones already present (duplicate _id): nothing is overwritten.
		result["restored"], result["already_present"] = restored, existing
	}
	s.logs.Log(ctx, runID, archivewire.StepRestoreMongo, "INFO", "mongorestore finished", result)
	return result, nil
}

// restoreMedia copies media objects back from the remote; existing objects are left untouched.
func (s *Steps) restoreMedia(ctx context.Context, runID string, params *archivewire.RestoreParams) (map[string]any, error) {
	var filters []string
	result := map[string]any{}
	if params != nil && params.From != nil {
		filters = append(filters, "--max-age", params.From.UTC().Format(time.RFC3339))
		result["from"] = params.From.UTC()
	}
	if params != nil && params.To != nil {
		filters = append(filters, "--min-age", params.To.UTC().Format(time.RFC3339))
		result["to"] = params.To.UTC()
	}
	copied, err := s.rclone.Copy(ctx, s.mediaCopy(), s.mediaSource(), s.progress(ctx, runID, archivewire.StepRestoreMedia), filters...)
	if err != nil {
		return nil, fmt.Errorf("copy media back: %w", err)
	}
	result["copied"] = copied
	s.logs.Log(ctx, runID, archivewire.StepRestoreMedia, "INFO", "media restored", result)
	return result, nil
}

// removeLocal deletes a temporary file and logs a failure.
func (s *Steps) removeLocal(ctx context.Context, runID string, step archivewire.StepType, path string) {
	if err := os.Remove(path); err != nil && !errors.Is(err, os.ErrNotExist) {
		s.logs.Log(ctx, runID, step, "WARNING", "temporary file not removed", map[string]any{"path": path, "error": err.Error()})
	}
}

// fileSHA256 hashes a local file.
func fileSHA256(path string) (string, error) {
	file, err := os.Open(path) // #nosec G304 -- path inside the work dir, built by this package
	if err != nil {
		return "", fmt.Errorf("open %s: %w", path, err)
	}
	hash := sha256.New()
	_, copyErr := io.Copy(hash, file)
	if closeErr := file.Close(); copyErr == nil && closeErr != nil {
		copyErr = closeErr
	}
	if copyErr != nil {
		return "", fmt.Errorf("hash %s: %w", path, copyErr)
	}
	return hex.EncodeToString(hash.Sum(nil)), nil
}

// countingWriter counts bytes written through it.
type countingWriter struct{ n int64 }

// Write adds len(p) to the count.
func (c *countingWriter) Write(p []byte) (int, error) {
	c.n += int64(len(p))
	return len(p), nil
}
