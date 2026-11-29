package archiver

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/archivewire"
)

// testSettings are valid archive settings with cleanup on.
var testSettings = archivewire.Settings{RetentionDaily: 7, RetentionWeekly: 4, MediaHotDays: 30, CleanupEnabled: true, Timezone: "Asia/Ho_Chi_Minh"}

// newTestSteps builds Steps over fakes with a fixed clock.
func newTestSteps(t *testing.T, tools *fakeTools, store *fakeStore) (*Steps, *memorySink) {
	t.Helper()
	sink := &memorySink{}
	steps, err := NewSteps(Config{MongoURI: "mongodb://user:secret@mongodb:27017/db", Database: "trend_detection", Remote: "drive:archive",
		MediaRemote: "minio:", MediaBucket: "thesis-media", WorkDir: t.TempDir()}, tools, store, sink)
	if err != nil {
		t.Fatalf("NewSteps: %v", err)
	}
	steps.now = func() time.Time { return time.Date(2026, 11, 27, 19, 30, 0, 0, time.UTC) }
	return steps, sink
}

func TestKeepBackupsDailyAndWeekly(t *testing.T) {
	location, _ := time.LoadLocation("Asia/Ho_Chi_Minh")
	start := time.Date(2026, 11, 27, 19, 30, 0, 0, time.UTC)
	var times []time.Time
	for day := 0; day < 40; day++ {
		times = append(times, start.AddDate(0, 0, -day))
		// A second backup the same day: only the newest of the day counts.
		times = append(times, start.AddDate(0, 0, -day).Add(-2*time.Hour))
	}
	keep := KeepBackups(times, 7, 4, location)
	for day := 0; day < 7; day++ {
		if !keep[start.AddDate(0, 0, -day).UnixNano()] {
			t.Fatalf("newest backup of day -%d was not kept", day)
		}
		if keep[start.AddDate(0, 0, -day).Add(-2*time.Hour).UnixNano()] {
			t.Fatalf("older backup of day -%d was kept", day)
		}
	}
	// 7 daily + up to 4 weekly, some weekly ones coincide with daily ones.
	if len(keep) < 7 || len(keep) > 11 {
		t.Fatalf("kept %d backups, want between 7 and 11", len(keep))
	}
	oldest := start.AddDate(0, 0, -39)
	if keep[oldest.UnixNano()] {
		t.Fatal("a backup older than four weeks was kept")
	}
}

func TestKeepBackupsAlwaysKeepsNewest(t *testing.T) {
	at := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	keep := KeepBackups([]time.Time{at.Add(-48 * time.Hour), at}, 1, 0, time.UTC)
	if !keep[at.UnixNano()] || len(keep) != 1 {
		t.Fatalf("keep = %v, want only the newest", keep)
	}
}

func TestPlanCleanup(t *testing.T) {
	cutoff := time.Date(2026, 10, 28, 0, 0, 0, 0, time.UTC)
	old, hot := cutoff.Add(-time.Hour), cutoff.Add(time.Hour)
	local := []Object{
		{Path: "images/a", Size: 10, ModTime: old}, // deleted
		{Path: "images/b", Size: 10, ModTime: old}, // protected evidence
		{Path: "images/c", Size: 10, ModTime: old}, // not on the remote
		{Path: "images/d", Size: 10, ModTime: old}, // different size on the remote
		{Path: "images/e", Size: 10, ModTime: hot}, // still hot
		{Path: "images/f", Size: 5, ModTime: old},  // deleted
	}
	remote := []Object{{Path: "images/a", Size: 10}, {Path: "images/b", Size: 10}, {Path: "images/d", Size: 9}, {Path: "images/e", Size: 10}, {Path: "images/f", Size: 5}}
	plan := PlanCleanup(local, remote, map[string]bool{"images/b": true}, cutoff)
	var deleted []string
	for _, object := range plan.Delete {
		deleted = append(deleted, object.Path)
	}
	if !slices.Equal(deleted, []string{"images/a", "images/f"}) || plan.Bytes != 15 || plan.Protected != 1 || plan.NotOnRemote != 2 {
		t.Fatalf("plan = %+v", plan)
	}
}

func TestJoinRemote(t *testing.T) {
	cases := map[[2]string]string{{"gdrive:", "mongo"}: "gdrive:mongo", {"gdrive:archive", "mongo"}: "gdrive:archive/mongo",
		{"/data/archive/", "/media/x"}: "/data/archive/media/x", {"minio:", ""}: "minio:"}
	for in, want := range cases {
		if got := JoinRemote(in[0], in[1]); got != want {
			t.Errorf("JoinRemote(%q, %q) = %q, want %q", in[0], in[1], got, want)
		}
	}
}

func TestBackupMongoUploadsVerifiesAndPrunes(t *testing.T) {
	tools := newFakeTools()
	// Ten older daily backups; with 7 daily + 0 weekly, the new one plus 6 of them stay.
	for day := 1; day <= 10; day++ {
		name := archivewire.BackupName("trend_detection", time.Date(2026, 11, 27-day, 19, 0, 0, 0, time.UTC))
		tools.remote["drive:archive/mongo/"+name] = []byte("old")
		tools.remote["drive:archive/mongo/"+name+".sha256"] = []byte("x")
	}
	tools.remote["drive:archive/mongo/other_db-20261101T000000Z.archive.gz"] = []byte("foreign")
	steps, _ := newTestSteps(t, tools, &fakeStore{})
	settings := testSettings
	settings.RetentionWeekly = 0
	result, err := steps.Run(context.Background(), "run-1", archivewire.StepBackupMongo, archivewire.Command{Settings: settings})
	if err != nil {
		t.Fatalf("backup: %v", err)
	}
	name := archivewire.BackupName("trend_detection", steps.now())
	if !bytes.Equal(tools.remote["drive:archive/mongo/"+name], tools.dump) {
		t.Fatal("dump was not uploaded unchanged")
	}
	if sidecar := string(tools.remote["drive:archive/mongo/"+name+".sha256"]); !strings.HasSuffix(sidecar, "  "+name+"\n") || !strings.HasPrefix(sidecar, result["sha256"].(string)) {
		t.Fatalf("checksum file = %q", sidecar)
	}
	if result["pruned"] != 4 || result["kept"] != 7 {
		t.Fatalf("result = %v, want 4 pruned and 7 kept", result)
	}
	backups, err := steps.ListBackups(context.Background())
	if err != nil || len(backups) != 7 || backups[0].Name != name {
		t.Fatalf("backups after prune = %v, %v", backups, err)
	}
	if _, ok := tools.remote["drive:archive/mongo/other_db-20261101T000000Z.archive.gz"]; !ok {
		t.Fatal("backup of another database was pruned")
	}
	// The mongo URI must never appear in process arguments.
	for _, call := range tools.calls {
		if strings.Contains(call.String(), "secret") {
			t.Fatalf("credential leaked into arguments: %s", call)
		}
	}
}

func TestBackupMongoRejectsCorruptUpload(t *testing.T) {
	tools := newFakeTools()
	tools.corruptUploads = true
	steps, _ := newTestSteps(t, tools, &fakeStore{})
	_, err := steps.Run(context.Background(), "run-1", archivewire.StepBackupMongo, archivewire.Command{Settings: testSettings})
	if err == nil || !strings.Contains(err.Error(), "checksum") {
		t.Fatalf("err = %v, want checksum mismatch", err)
	}
	if slices.Contains(tools.verbs(), "rcat") || slices.Contains(tools.verbs(), "deletefile") {
		t.Fatalf("checksum file written or backups pruned after a failed verification: %v", tools.verbs())
	}
}

func TestMeasureSavesStats(t *testing.T) {
	tools := newFakeTools()
	tools.remote["minio:thesis-media/images/a"] = []byte("12345")
	store := &fakeStore{}
	steps, _ := newTestSteps(t, tools, store)
	result, err := steps.Run(context.Background(), "run-9", archivewire.StepMeasure, archivewire.Command{})
	if err != nil {
		t.Fatalf("measure: %v", err)
	}
	if len(store.saved) != 1 || store.saved[0].ID != "run-9" || store.saved[0].Media.Bytes != 5 || result["mongo_storage_bytes"] != int64(100) {
		t.Fatalf("saved = %+v, result = %v", store.saved, result)
	}
}

func TestBackupMediaCopiesThenChecks(t *testing.T) {
	tools := newFakeTools()
	steps, _ := newTestSteps(t, tools, &fakeStore{})
	result, err := steps.Run(context.Background(), "run-1", archivewire.StepBackupMedia, archivewire.Command{})
	if err != nil || result["copied"] != 2 {
		t.Fatalf("result = %v, err = %v", result, err)
	}
	if !slices.Equal(tools.verbs(), []string{"copy", "check"}) {
		t.Fatalf("verbs = %v", tools.verbs())
	}
	if args := tools.calls[0].Args; args[1] != "minio:thesis-media" || args[2] != "drive:archive/media/thesis-media" {
		t.Fatalf("copy args = %v", args)
	}
	tools.fail["check"] = errors.New("rclone failed: 3 differences found")
	if _, err := steps.Run(context.Background(), "run-2", archivewire.StepBackupMedia, archivewire.Command{}); err == nil {
		t.Fatal("a failed check did not fail the step")
	}
}

func TestCleanupMedia(t *testing.T) {
	tools := newFakeTools()
	old := time.Date(2026, 9, 1, 0, 0, 0, 0, time.UTC)
	for _, key := range []string{"images/sha256/old", "images/sha256/evidence"} {
		tools.remote["minio:thesis-media/"+key], tools.modTimes["minio:thesis-media/"+key] = []byte("img"), old
		tools.remote["drive:archive/media/thesis-media/"+key] = []byte("img")
	}
	tools.remote["minio:thesis-media/images/sha256/new"], tools.modTimes["minio:thesis-media/images/sha256/new"] = []byte("img"), time.Date(2026, 11, 26, 0, 0, 0, 0, time.UTC)
	steps, _ := newTestSteps(t, tools, &fakeStore{protected: map[string]bool{"images/sha256/evidence": true}})

	disabled := testSettings
	disabled.CleanupEnabled = false
	_, err := steps.Run(context.Background(), "run-1", archivewire.StepCleanupMedia, archivewire.Command{Settings: disabled})
	var skip skipStep
	if !errors.As(err, &skip) || len(tools.calls) != 0 {
		t.Fatalf("disabled cleanup: err = %v, calls = %v", err, tools.verbs())
	}

	result, err := steps.Run(context.Background(), "run-2", archivewire.StepCleanupMedia, archivewire.Command{Settings: testSettings})
	if err != nil {
		t.Fatalf("cleanup: %v", err)
	}
	if tools.deletedList != "images/sha256/old\n" || result["deleted"] != 1 || result["protected"] != 1 {
		t.Fatalf("deleted list = %q, result = %v", tools.deletedList, result)
	}
}

func TestRestoreMongoVerifiesAndReportsCounts(t *testing.T) {
	tools := newFakeTools()
	name := "trend_detection-20261126T193000Z.archive.gz"
	tools.remote["drive:archive/mongo/"+name] = []byte("archive")
	tools.remote["drive:archive/mongo/"+name+".sha256"] = []byte("0000000000000000000000000000000000000000000000000000000000000000  " + name + "\n")
	tools.restoreSummary = "2026-11-27T00:00:00.000+0000\t5 document(s) restored successfully. 120 document(s) failed to restore.\n"
	steps, _ := newTestSteps(t, tools, &fakeStore{})
	command := archivewire.Command{Settings: testSettings, Restore: &archivewire.RestoreParams{Backup: name}}
	if _, err := steps.Run(context.Background(), "run-1", archivewire.StepRestoreMongo, command); err == nil || !strings.Contains(err.Error(), "checksum") {
		t.Fatalf("err = %v, want checksum mismatch", err)
	}
	if slices.Contains(tools.verbs(), "mongorestore") {
		t.Fatal("mongorestore ran on an unverified archive")
	}
	digest, _ := fileSHA256Bytes([]byte("archive"))
	tools.remote["drive:archive/mongo/"+name+".sha256"] = []byte(digest + "  " + name + "\n")
	result, err := steps.Run(context.Background(), "run-2", archivewire.StepRestoreMongo, command)
	if err != nil {
		t.Fatalf("restore: %v", err)
	}
	if result["restored"] != int64(5) || result["already_present"] != int64(120) {
		t.Fatalf("result = %v", result)
	}
	restore := tools.calls[len(tools.calls)-1]
	if slices.Contains(restore.Args, "--drop") || !slices.Contains(restore.Args, "--nsInclude=trend_detection.*") {
		t.Fatalf("mongorestore args = %v", restore.Args)
	}
	other := archivewire.Command{Settings: testSettings, Restore: &archivewire.RestoreParams{Backup: "other-20261126T193000Z.archive.gz"}}
	if _, err := steps.Run(context.Background(), "run-3", archivewire.StepRestoreMongo, other); err == nil {
		t.Fatal("restored a backup of another database")
	}
}

func TestRestoreMediaFilters(t *testing.T) {
	tools := newFakeTools()
	steps, _ := newTestSteps(t, tools, &fakeStore{})
	from, to := time.Date(2026, 11, 1, 0, 0, 0, 0, time.UTC), time.Date(2026, 11, 8, 0, 0, 0, 0, time.UTC)
	_, err := steps.Run(context.Background(), "run-1", archivewire.StepRestoreMedia, archivewire.Command{Restore: &archivewire.RestoreParams{From: &from, To: &to}})
	if err != nil {
		t.Fatalf("restore media: %v", err)
	}
	args := tools.calls[0].Args
	if args[1] != "drive:archive/media/thesis-media" || args[2] != "minio:thesis-media" ||
		!slices.Contains(args, "2026-11-01T00:00:00Z") || !slices.Contains(args, "2026-11-08T00:00:00Z") {
		t.Fatalf("copy args = %v", args)
	}
}

// fileSHA256Bytes returns the hex SHA-256 of data.
func fileSHA256Bytes(data []byte) (string, error) {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:]), nil
}

// scriptedSteps is a StepExecutor whose steps block or fail on demand.
type scriptedSteps struct {
	mu      sync.Mutex
	ran     []archivewire.StepType
	fail    map[archivewire.StepType]error
	block   chan struct{}
	started chan archivewire.StepType
}

// Run records the step, signals it started and waits when a block channel is set.
func (s *scriptedSteps) Run(_ context.Context, _ string, step archivewire.StepType, _ archivewire.Command) (map[string]any, error) {
	s.mu.Lock()
	s.ran = append(s.ran, step)
	s.mu.Unlock()
	if s.started != nil {
		s.started <- step
	}
	if s.block != nil {
		<-s.block
	}
	return map[string]any{"ok": true}, s.fail[step]
}

// waitDone polls until the job is terminal.
func waitDone(t *testing.T, executor *Executor, id string) archivewire.Job {
	t.Helper()
	deadline := time.Now().Add(5 * time.Second)
	for time.Now().Before(deadline) {
		job, err := executor.Get(id)
		if err == nil && archivewire.Terminal(job.Status) {
			return job
		}
		time.Sleep(5 * time.Millisecond)
	}
	t.Fatalf("job %s did not finish", id)
	return archivewire.Job{}
}

// backupCommand is a valid command with every backup step.
func backupCommand(id string) archivewire.Command {
	return archivewire.Command{CommandID: id, Steps: archivewire.BackupSteps, Settings: testSettings}
}

func TestExecutorRunsStepsInOrderAndSkipsCleanupAfterFailure(t *testing.T) {
	steps := &scriptedSteps{fail: map[archivewire.StepType]error{archivewire.StepBackupMedia: errors.New("drive quota exceeded")}}
	executor := NewExecutor(steps, &memorySink{}, time.Minute)
	defer executor.Shutdown()
	if _, created, err := executor.Submit(backupCommand("r1")); err != nil || !created {
		t.Fatalf("submit: %v %v", created, err)
	}
	job := waitDone(t, executor, "r1")
	if job.Status != archivewire.StatusFailed {
		t.Fatalf("status = %s", job.Status)
	}
	statuses := []string{}
	for _, step := range job.Steps {
		statuses = append(statuses, step.Status)
	}
	if !slices.Equal(statuses, []string{"SUCCEEDED", "SUCCEEDED", "FAILED", "SKIPPED"}) || job.Steps[2].Error != "drive quota exceeded" {
		t.Fatalf("steps = %+v", job.Steps)
	}
	if !slices.Equal(steps.ran, []archivewire.StepType{archivewire.StepMeasure, archivewire.StepBackupMongo, archivewire.StepBackupMedia}) {
		t.Fatalf("ran = %v", steps.ran)
	}
}

func TestExecutorIdempotencyBusyAndCancel(t *testing.T) {
	steps := &scriptedSteps{block: make(chan struct{}), started: make(chan archivewire.StepType, 4)}
	executor := NewExecutor(steps, &memorySink{}, time.Minute)
	defer executor.Shutdown()
	if _, _, err := executor.Submit(backupCommand("r1")); err != nil {
		t.Fatalf("submit: %v", err)
	}
	<-steps.started // MEASURE is running
	if _, created, err := executor.Submit(backupCommand("r1")); err != nil || created {
		t.Fatalf("replay: created=%v err=%v", created, err)
	}
	changed := backupCommand("r1")
	changed.Steps = []archivewire.StepType{archivewire.StepMeasure}
	if _, _, err := executor.Submit(changed); !errors.Is(err, ErrCommandConflict) {
		t.Fatalf("conflict err = %v", err)
	}
	if _, _, err := executor.Submit(backupCommand("r2")); !errors.Is(err, ErrBusy) {
		t.Fatalf("busy err = %v", err)
	}
	if job, err := executor.Cancel("r1"); err != nil || !job.CancelRequested {
		t.Fatalf("cancel: %+v %v", job, err)
	}
	steps.block <- struct{}{} // MEASURE finishes; the job stops before BACKUP_MONGO
	job := waitDone(t, executor, "r1")
	if job.Status != archivewire.StatusCancelled || job.Steps[0].Status != archivewire.StatusSucceeded || job.Steps[1].Status != archivewire.StatusCancelled {
		t.Fatalf("job = %+v", job)
	}
	if _, err := executor.Get("missing"); !errors.Is(err, ErrJobNotFound) {
		t.Fatalf("get missing err = %v", err)
	}
	close(steps.block)
	if _, created, err := executor.Submit(backupCommand("r2")); err != nil || !created {
		t.Fatalf("submit after finish: %v %v", created, err)
	}
	waitDone(t, executor, "r2")
}

func TestAPI(t *testing.T) {
	steps := &scriptedSteps{}
	executor := NewExecutor(steps, &memorySink{}, time.Minute)
	defer executor.Shutdown()
	server := httptest.NewServer(NewAPI(executor, fakeLister{}, nil, slog.New(slog.NewTextHandler(io.Discard, nil))).Handler())
	defer server.Close()
	post := func(path string, body any) *http.Response {
		data, _ := json.Marshal(body)
		response, err := http.Post(server.URL+path, "application/json", bytes.NewReader(data))
		if err != nil {
			t.Fatalf("POST %s: %v", path, err)
		}
		return response
	}
	if response := post("/internal/jobs", backupCommand("api-1")); response.StatusCode != http.StatusAccepted {
		t.Fatalf("submit status = %d", response.StatusCode)
	}
	waitDone(t, executor, "api-1")
	if response := post("/internal/jobs", backupCommand("api-1")); response.StatusCode != http.StatusOK {
		t.Fatalf("replay status = %d", response.StatusCode)
	}
	if response := post("/internal/jobs", map[string]any{"command_id": "x", "steps": []string{"NOPE"}}); response.StatusCode != http.StatusUnprocessableEntity {
		t.Fatalf("invalid status = %d", response.StatusCode)
	}
	response, err := http.Get(server.URL + "/internal/jobs/missing")
	if err != nil || response.StatusCode != http.StatusNotFound {
		t.Fatalf("missing job: %v %v", response, err)
	}
	var failure archivewire.ErrorBody
	_ = json.NewDecoder(response.Body).Decode(&failure)
	if failure.Error.Code != archivewire.CodeJobNotFound {
		t.Fatalf("code = %q", failure.Error.Code)
	}
	response, err = http.Get(server.URL + "/internal/backups")
	if err != nil || response.StatusCode != http.StatusOK {
		t.Fatalf("backups: %v %v", response, err)
	}
}

// fakeLister returns one backup.
type fakeLister struct{}

// ListBackups returns one fixed backup.
func (fakeLister) ListBackups(context.Context) ([]archivewire.Backup, error) {
	return []archivewire.Backup{{Name: "trend_detection-20261126T193000Z.archive.gz"}}, nil
}

func TestLoadConfig(t *testing.T) {
	env := map[string]string{"MONGODB_URI": "mongodb://x", "MONGODB_DATABASE": "db", "ARCHIVER_REMOTE": "gdrive:archive"}
	lookup := func(key string) (string, bool) { value, ok := env[key]; return value, ok }
	cfg, err := LoadConfig(lookup)
	if err != nil || cfg.Port != 8080 || cfg.MediaRemote != "minio:" || cfg.StepTimeout != 6*time.Hour {
		t.Fatalf("cfg = %+v, err = %v", cfg, err)
	}
	delete(env, "ARCHIVER_REMOTE")
	if _, err := LoadConfig(lookup); err == nil {
		t.Fatal("missing remote accepted")
	}
}
