package backup

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/backupwire"
	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
	"github.com/gin-gonic/gin"
)

// fakeDriveWorker records the connection it receives.
type fakeDriveWorker struct {
	status      backupwire.DriveStatus
	connectErr  error
	connected   *backupwire.DriveConnection
	disconnects int
}

// DriveStatus implements DriveWorker.
func (f *fakeDriveWorker) DriveStatus(context.Context) (backupwire.DriveStatus, error) {
	return f.status, nil
}

// ConnectDrive implements DriveWorker.
func (f *fakeDriveWorker) ConnectDrive(_ context.Context, connection backupwire.DriveConnection) (backupwire.DriveStatus, error) {
	if f.connectErr != nil {
		return backupwire.DriveStatus{}, f.connectErr
	}
	f.connected = &connection
	return f.status, nil
}

// DisconnectDrive implements DriveWorker.
func (f *fakeDriveWorker) DisconnectDrive(context.Context) (backupwire.DriveStatus, error) {
	f.disconnects++
	return f.status, nil
}

// fakeOAuth hands out a fixed consent URL and grant, and records the verifier it was given.
type fakeOAuth struct {
	verifiers map[string]string
	grant     DriveGrant
	err       error
}

// AuthCodeURL implements DriveOAuth.
func (f *fakeOAuth) AuthCodeURL(_ context.Context, state, verifier string) (string, error) {
	f.verifiers[state] = verifier
	return "https://accounts.example/consent?state=" + state, nil
}

// Exchange implements DriveOAuth.
func (f *fakeOAuth) Exchange(_ context.Context, code, verifier string) (DriveGrant, error) {
	if f.err != nil {
		return DriveGrant{}, f.err
	}
	if code != "good-code" || verifier == "" {
		return DriveGrant{}, errors.New("bad code")
	}
	return f.grant, nil
}

// newTestDriveService returns a service with connecting enabled.
func newTestDriveService(t *testing.T) (*DriveService, *fakeDriveWorker, *fakeOAuth) {
	t.Helper()
	worker := &fakeDriveWorker{status: backupwire.DriveStatus{Kind: backupwire.RemoteKindDrive, Remote: "gdrive:backup", RemoteName: "gdrive"}}
	oauth := &fakeOAuth{verifiers: map[string]string{}, grant: DriveGrant{Email: "owner@example.com",
		Token: backupwire.DriveToken{AccessToken: "access", RefreshToken: "refresh", TokenType: "Bearer"}}}
	service, err := NewDriveService(worker, oauth, "client", "secret", "https://dash.example"+DriveCallbackPath)
	if err != nil {
		t.Fatal(err)
	}
	return service, worker, oauth
}

// stateOf extracts the state from a fake consent URL.
func stateOf(target string) string { return target[strings.Index(target, "state=")+len("state="):] }

func TestDriveConnectFlow(t *testing.T) {
	ctx := context.Background()
	service, worker, _ := newTestDriveService(t)
	target, err := service.BeginConnect(ctx, "Admin@Example.com")
	if err != nil {
		t.Fatal(err)
	}
	state := stateOf(target)
	email, err := service.CompleteConnect(ctx, state, "good-code", "admin@example.com")
	if err != nil || email != "owner@example.com" {
		t.Fatalf("CompleteConnect() = %q, %v", email, err)
	}
	got := worker.connected
	if got == nil || got.ClientID != "client" || got.ClientSecret != "secret" || got.Token.RefreshToken != "refresh" || got.ConnectedBy != "admin@example.com" {
		t.Fatalf("connection sent to backup worker: %+v", got)
	}
	// A state is single-use.
	if _, err := service.CompleteConnect(ctx, state, "good-code", "admin@example.com"); !errors.Is(err, ErrDriveStateInvalid) {
		t.Fatalf("reused state: %v", err)
	}
}

func TestDriveConnectRejectsOtherAdminExpiryAndMissingRefreshToken(t *testing.T) {
	ctx := context.Background()
	service, worker, oauth := newTestDriveService(t)
	target, err := service.BeginConnect(ctx, "admin@example.com")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := service.CompleteConnect(ctx, stateOf(target), "good-code", "viewer@example.com"); !errors.Is(err, ErrDriveStateInvalid) {
		t.Fatalf("other user: %v", err)
	}
	now := time.Date(2026, 11, 29, 15, 0, 0, 0, time.UTC)
	service.now = func() time.Time { return now }
	target, err = service.BeginConnect(ctx, "admin@example.com")
	if err != nil {
		t.Fatal(err)
	}
	now = now.Add(driveStateTTL + time.Second)
	if _, err := service.CompleteConnect(ctx, stateOf(target), "good-code", "admin@example.com"); !errors.Is(err, ErrDriveStateInvalid) {
		t.Fatalf("expired: %v", err)
	}
	oauth.grant.Token.RefreshToken = ""
	target, err = service.BeginConnect(ctx, "admin@example.com")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := service.CompleteConnect(ctx, stateOf(target), "good-code", "admin@example.com"); err == nil {
		t.Fatal("expected an error without refresh token")
	}
	if worker.connected != nil {
		t.Fatalf("backup worker received a connection: %+v", worker.connected)
	}
}

func TestDriveDisabledAndStatus(t *testing.T) {
	worker := &fakeDriveWorker{status: backupwire.DriveStatus{Kind: backupwire.RemoteKindDrive}}
	service, err := NewDriveService(worker, nil, "", "", "")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := service.BeginConnect(context.Background(), "admin@example.com"); !errors.Is(err, ErrDriveConnectDisabled) {
		t.Fatalf("disabled: %v", err)
	}
	view, err := service.Status(context.Background())
	if err != nil || view.ConnectEnabled || view.RedirectURI != "" {
		t.Fatalf("disabled view: %+v (%v)", view, err)
	}
	enabled, _, _ := newTestDriveService(t)
	view, err = enabled.Status(context.Background())
	if err != nil || !view.ConnectEnabled || view.RedirectURI != "https://dash.example"+DriveCallbackPath {
		t.Fatalf("enabled view: %+v (%v)", view, err)
	}
	local, _, _ := newTestDriveService(t)
	local.worker.(*fakeDriveWorker).status.Kind = backupwire.RemoteKindLocal
	if view, _ = local.Status(context.Background()); view.ConnectEnabled {
		t.Fatalf("local remote must not offer connecting: %+v", view)
	}
}

func TestDriveCallbackRedirects(t *testing.T) {
	gin.SetMode(gin.TestMode)
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	service, _, _ := newTestDriveService(t)
	backup, _, _, _, _ := newTestService(t)
	logs, err := runlogs.NewHandler(stubLogs{}, logger)
	if err != nil {
		t.Fatal(err)
	}
	handler, err := NewHandler(backup, service, logs, logger)
	if err != nil {
		t.Fatal(err)
	}
	router := gin.New()
	if err := RegisterRoutes(router.Group("/api/v1/admin/backup"), handler); err != nil {
		t.Fatal(err)
	}
	do := func(method, path string) *httptest.ResponseRecorder {
		recorder := httptest.NewRecorder()
		router.ServeHTTP(recorder, httptest.NewRequest(method, path, nil))
		return recorder
	}
	// Without a principal the email is empty on both sides, which is how AUTH_MODE=off behaves too.
	response := do(http.MethodPost, "/api/v1/admin/backup/drive/connect")
	var body struct {
		Data struct {
			URL string `json:"url"`
		} `json:"data"`
	}
	if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil || response.Code != http.StatusOK || body.Data.URL == "" {
		t.Fatalf("connect: %d %s", response.Code, response.Body.String())
	}
	cases := map[string]string{
		"/api/v1/admin/backup/drive/callback?state=" + stateOf(body.Data.URL) + "&code=good-code": backupPage + "?drive=connected",
		"/api/v1/admin/backup/drive/callback?state=unknown&code=good-code":                        backupPage + "?drive_error=expired",
		"/api/v1/admin/backup/drive/callback?error=access_denied":                                 backupPage + "?drive_error=consent_access_denied",
	}
	for path, want := range cases {
		response := do(http.MethodGet, path)
		if response.Code != http.StatusFound || response.Header().Get("Location") != want {
			t.Errorf("%s: %d -> %q, want %q", path, response.Code, response.Header().Get("Location"), want)
		}
	}
}

func TestClientMapsDriveErrors(t *testing.T) {
	worker := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		if r.Method == http.MethodPut {
			w.WriteHeader(http.StatusConflict)
			_, _ = io.WriteString(w, `{"error":{"code":"WORKER_BUSY","message":"busy"}}`)
			return
		}
		w.WriteHeader(http.StatusConflict)
		_, _ = io.WriteString(w, `{"error":{"code":"DRIVE_UNSUPPORTED","message":"local"}}`)
	}))
	defer worker.Close()
	client, err := NewClient(worker.URL, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := client.ConnectDrive(context.Background(), backupwire.DriveConnection{}); !errors.Is(err, ErrWorkerBusy) {
		t.Fatalf("busy: %v", err)
	}
	if _, err := client.DisconnectDrive(context.Background()); !errors.Is(err, ErrDriveUnsupported) {
		t.Fatalf("unsupported: %v", err)
	}
}
