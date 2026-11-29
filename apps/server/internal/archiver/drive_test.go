package archiver

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/archivewire"
)

// aboutRunner answers `rclone about` with a fixed body or error.
type aboutRunner struct {
	body string
	err  error
	args []string
}

// Run implements Runner.
func (a *aboutRunner) Run(_ context.Context, command Command) error {
	a.args = command.Args
	if a.err != nil {
		return a.err
	}
	_, err := io.WriteString(command.Stdout, a.body)
	return err
}

// testConnection is a complete Drive connection with fake secrets.
func testConnection() archivewire.DriveConnection {
	return archivewire.DriveConnection{ClientID: "client-id", ClientSecret: "client-secret", Email: "owner@example.com", ConnectedBy: "admin@example.com",
		Token: archivewire.DriveToken{AccessToken: "access", TokenType: "Bearer", RefreshToken: "refresh", Expiry: time.Date(2026, 11, 29, 15, 0, 0, 0, time.UTC)}}
}

// newTestDrive creates a manager on a temporary rclone.conf with the given content.
func newTestDrive(t *testing.T, remote, content string, runner Runner) (*Drive, string) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "rclone.conf")
	if content != "" {
		if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	drive, err := NewDrive(path, remote, runner)
	if err != nil {
		t.Fatal(err)
	}
	drive.now = func() time.Time { return time.Date(2026, 11, 29, 14, 0, 0, 0, time.UTC) }
	return drive, path
}

func TestRemoteName(t *testing.T) {
	cases := map[string]struct {
		name string
		ok   bool
	}{"gdrive:socitrend-archive": {"gdrive", true}, "gdrive:": {"gdrive", true}, "/archive": {"", false}, "./dir:x/y": {"", false}, ":x": {"", false}}
	for remote, want := range cases {
		name, ok := RemoteName(remote)
		if name != want.name || ok != want.ok {
			t.Errorf("RemoteName(%q) = %q, %v; want %q, %v", remote, name, ok, want.name, want.ok)
		}
	}
}

func TestConnectKeepsOtherSectionsAndDisconnectRemovesOnlyDrive(t *testing.T) {
	existing := "[backup]\ntype = s3\nprovider = Minio\n\n[gdrive]\ntype = drive\ntoken = {\"refresh_token\":\"old\"}\n"
	drive, path := newTestDrive(t, "gdrive:archive", existing, &aboutRunner{})
	if err := drive.Connect(testConnection()); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	content := string(data)
	if strings.Count(content, "[gdrive]") != 1 || !strings.Contains(content, "[backup]\ntype = s3\nprovider = Minio\n") {
		t.Fatalf("unexpected config:\n%s", content)
	}
	fields, _ := readSection(content, "gdrive")
	var token archivewire.DriveToken
	if err := json.Unmarshal([]byte(fields["token"]), &token); err != nil || token.RefreshToken != "refresh" {
		t.Fatalf("token not written: %q (%v)", fields["token"], err)
	}
	if fields["scope"] != "drive.file" || fields["client_id"] != "client-id" || fields["type"] != "drive" {
		t.Fatalf("section fields: %v", fields)
	}
	info, err := os.Stat(path)
	if err != nil || info.Mode().Perm() != 0o600 {
		t.Fatalf("config mode: %v (%v)", info.Mode(), err)
	}
	refresh, err := drive.Disconnect()
	if err != nil || refresh != "refresh" {
		t.Fatalf("Disconnect() = %q, %v", refresh, err)
	}
	data, err = os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(data), "gdrive") || !strings.Contains(string(data), "[backup]") {
		t.Fatalf("after disconnect:\n%s", data)
	}
	if _, err := os.Stat(filepath.Join(filepath.Dir(path), driveAccountFile)); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("account file still present: %v", err)
	}
}

func TestConnectRejectsLocalRemoteAndIncompleteToken(t *testing.T) {
	drive, _ := newTestDrive(t, "/archive", "", &aboutRunner{})
	if err := drive.Connect(testConnection()); !errors.Is(err, ErrDriveUnsupported) {
		t.Fatalf("local remote: %v", err)
	}
	drive, _ = newTestDrive(t, "gdrive:archive", "", &aboutRunner{})
	incomplete := testConnection()
	incomplete.Token.RefreshToken = ""
	if err := drive.Connect(incomplete); err == nil {
		t.Fatal("expected a validation error without refresh token")
	}
}

func TestStatus(t *testing.T) {
	runner := &aboutRunner{body: `{"total":16106127360,"used":1000,"free":16106126360,"trashed":0}`}
	drive, _ := newTestDrive(t, "gdrive:archive", "", runner)
	status := drive.Status(context.Background())
	if status.Kind != archivewire.RemoteKindDrive || status.Configured || status.Quota != nil {
		t.Fatalf("unconfigured status: %+v", status)
	}
	if err := drive.Connect(testConnection()); err != nil {
		t.Fatal(err)
	}
	status = drive.Status(context.Background())
	if !status.Configured || status.Email != "owner@example.com" || status.ConnectedBy != "admin@example.com" || status.ConnectedAt == nil {
		t.Fatalf("connected status: %+v", status)
	}
	if status.Quota == nil || *status.Quota.TotalBytes != 16106127360 || status.Problem != "" {
		t.Fatalf("quota: %+v problem %q", status.Quota, status.Problem)
	}
	if strings.Join(runner.args, " ") != "about gdrive: --json" {
		t.Fatalf("about args: %v", runner.args)
	}
	runner.err = errors.New(`rclone failed: exit status 1: oauth2: "invalid_grant" "Token has been expired or revoked."`)
	if status = drive.Status(context.Background()); status.Problem != archivewire.DriveProblemTokenInvalid {
		t.Fatalf("problem: %q", status.Problem)
	}
	runner.err = errors.New("rclone failed: dial tcp: no route")
	if status = drive.Status(context.Background()); status.Problem != archivewire.DriveProblemUnreachable {
		t.Fatalf("problem: %q", status.Problem)
	}
	local, _ := newTestDrive(t, "/archive", "", runner)
	if status = local.Status(context.Background()); status.Kind != archivewire.RemoteKindLocal || status.Configured {
		t.Fatalf("local status: %+v", status)
	}
	other, _ := newTestDrive(t, "s3:bucket", "[s3]\ntype = s3\n", &aboutRunner{body: `{}`})
	if status = other.Status(context.Background()); status.Kind != archivewire.RemoteKindOther || !status.Configured {
		t.Fatalf("other status: %+v", status)
	}
}

func TestRevokePostsToken(t *testing.T) {
	var got string
	google := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if err := r.ParseForm(); err != nil {
			t.Error(err)
		}
		got = r.PostForm.Get("token")
	}))
	defer google.Close()
	drive, _ := newTestDrive(t, "gdrive:archive", "", &aboutRunner{})
	drive.revokeURL = google.URL
	if err := drive.Revoke(context.Background(), "refresh"); err != nil || got != "refresh" {
		t.Fatalf("Revoke() = %v, token %q", err, got)
	}
	if err := drive.Revoke(context.Background(), ""); err != nil {
		t.Fatalf("empty token: %v", err)
	}
}

// blockingSteps keeps a job running until release is closed.
type blockingSteps struct{ release chan struct{} }

// Run implements StepExecutor.
func (b blockingSteps) Run(ctx context.Context, _ string, _ archivewire.StepType, _ archivewire.Command) (map[string]any, error) {
	select {
	case <-b.release:
	case <-ctx.Done():
	}
	return map[string]any{}, nil
}

func TestDriveEndpointsRefuseWhileJobRuns(t *testing.T) {
	steps := blockingSteps{release: make(chan struct{})}
	executor := NewExecutor(steps, &memorySink{}, time.Minute)
	defer executor.Shutdown()
	drive, _ := newTestDrive(t, "gdrive:archive", "", &aboutRunner{body: `{"total":1}`})
	server := httptest.NewServer(NewAPI(executor, fakeLister{}, drive, slog.New(slog.NewTextHandler(io.Discard, nil))).Handler())
	defer server.Close()
	body, err := json.Marshal(testConnection())
	if err != nil {
		t.Fatal(err)
	}
	put := func() int {
		request, err := http.NewRequest(http.MethodPut, server.URL+"/internal/drive", strings.NewReader(string(body)))
		if err != nil {
			t.Fatal(err)
		}
		response, err := http.DefaultClient.Do(request)
		if err != nil {
			t.Fatal(err)
		}
		defer response.Body.Close()
		return response.StatusCode
	}
	if _, _, err := executor.Submit(archivewire.Command{CommandID: "run-1", Steps: []archivewire.StepType{archivewire.StepMeasure}, Settings: testSettings}); err != nil {
		t.Fatal(err)
	}
	if status := put(); status != http.StatusConflict {
		t.Fatalf("PUT while running: %d", status)
	}
	close(steps.release)
	deadline := time.Now().Add(2 * time.Second)
	for status := put(); status != http.StatusOK; status = put() {
		if time.Now().After(deadline) {
			t.Fatalf("PUT after job: %d", status)
		}
		time.Sleep(20 * time.Millisecond)
	}
	response, err := http.Get(server.URL + "/internal/drive")
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	var status archivewire.DriveStatus
	if err := json.NewDecoder(response.Body).Decode(&status); err != nil || !status.Configured || status.Email != "owner@example.com" {
		t.Fatalf("GET status: %+v (%v)", status, err)
	}
}

func TestMongoProgressThrottles(t *testing.T) {
	var reports []map[string]any
	throttle := newMongoProgress(func(_ string, fields map[string]any) { reports = append(reports, fields) })
	now := time.Date(2026, 11, 29, 14, 0, 0, 0, time.UTC)
	throttle.now = func() time.Time { return now }
	line := "2026-11-29T14:00:00.000+0000\t[####....................]  trend_detection.items  1.2GB/3.4GB  (35.3%)\n"
	if _, err := io.WriteString(throttle, line+"not progress\n"+line); err != nil {
		t.Fatal(err)
	}
	now = now.Add(31 * time.Second)
	if _, err := io.WriteString(throttle, "2026-11-29T14:00:31.000+0000\t[########................]  trend_detection.items  2.4GB/3.4"); err != nil {
		t.Fatal(err)
	}
	if _, err := io.WriteString(throttle, "GB  (70.6%)\n"); err != nil {
		t.Fatal(err)
	}
	if len(reports) != 2 || reports[0]["percent"] != "35.3" || reports[1]["amount"] != "2.4GB/3.4GB" || reports[1]["namespace"] != "trend_detection.items" {
		t.Fatalf("reports: %v", reports)
	}
}

func TestCopyCounterForwardsStats(t *testing.T) {
	var reports []map[string]any
	counter := &copyCounter{progress: func(_ string, fields map[string]any) { reports = append(reports, fields) }}
	log := `{"level":"info","msg":"Copied (new)","object":"a.jpg"}` + "\n" +
		`{"level":"info","msg":"stats","stats":{"bytes":100,"totalBytes":400,"transfers":1,"totalTransfers":4,"speed":12.5,"eta":24}}` + "\n"
	if _, err := io.WriteString(counter, log); err != nil {
		t.Fatal(err)
	}
	if counter.Count() != 1 || len(reports) != 1 || reports[0]["total_bytes"] != int64(400) || reports[0]["eta_seconds"] != int64(24) {
		t.Fatalf("count %d, reports %v", counter.Count(), reports)
	}
}
