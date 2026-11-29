package archive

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

	"github.com/giakiet05/thesis/apps/server/internal/archivewire"
	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
	"github.com/gin-gonic/gin"
)

// fakeDriveArchiver records the connection it receives.
type fakeDriveArchiver struct {
	status      archivewire.DriveStatus
	connectErr  error
	connected   *archivewire.DriveConnection
	disconnects int
}

// DriveStatus implements DriveArchiver.
func (f *fakeDriveArchiver) DriveStatus(context.Context) (archivewire.DriveStatus, error) {
	return f.status, nil
}

// ConnectDrive implements DriveArchiver.
func (f *fakeDriveArchiver) ConnectDrive(_ context.Context, connection archivewire.DriveConnection) (archivewire.DriveStatus, error) {
	if f.connectErr != nil {
		return archivewire.DriveStatus{}, f.connectErr
	}
	f.connected = &connection
	return f.status, nil
}

// DisconnectDrive implements DriveArchiver.
func (f *fakeDriveArchiver) DisconnectDrive(context.Context) (archivewire.DriveStatus, error) {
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
func newTestDriveService(t *testing.T) (*DriveService, *fakeDriveArchiver, *fakeOAuth) {
	t.Helper()
	archiver := &fakeDriveArchiver{status: archivewire.DriveStatus{Kind: archivewire.RemoteKindDrive, Remote: "gdrive:archive", RemoteName: "gdrive"}}
	oauth := &fakeOAuth{verifiers: map[string]string{}, grant: DriveGrant{Email: "owner@example.com",
		Token: archivewire.DriveToken{AccessToken: "access", RefreshToken: "refresh", TokenType: "Bearer"}}}
	service, err := NewDriveService(archiver, oauth, "client", "secret", "https://dash.example"+DriveCallbackPath)
	if err != nil {
		t.Fatal(err)
	}
	return service, archiver, oauth
}

// stateOf extracts the state from a fake consent URL.
func stateOf(target string) string { return target[strings.Index(target, "state=")+len("state="):] }

func TestDriveConnectFlow(t *testing.T) {
	ctx := context.Background()
	service, archiver, _ := newTestDriveService(t)
	target, err := service.BeginConnect(ctx, "Admin@Example.com")
	if err != nil {
		t.Fatal(err)
	}
	state := stateOf(target)
	email, err := service.CompleteConnect(ctx, state, "good-code", "admin@example.com")
	if err != nil || email != "owner@example.com" {
		t.Fatalf("CompleteConnect() = %q, %v", email, err)
	}
	got := archiver.connected
	if got == nil || got.ClientID != "client" || got.ClientSecret != "secret" || got.Token.RefreshToken != "refresh" || got.ConnectedBy != "admin@example.com" {
		t.Fatalf("connection sent to archiver: %+v", got)
	}
	// A state is single-use.
	if _, err := service.CompleteConnect(ctx, state, "good-code", "admin@example.com"); !errors.Is(err, ErrDriveStateInvalid) {
		t.Fatalf("reused state: %v", err)
	}
}

func TestDriveConnectRejectsOtherAdminExpiryAndMissingRefreshToken(t *testing.T) {
	ctx := context.Background()
	service, archiver, oauth := newTestDriveService(t)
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
	if archiver.connected != nil {
		t.Fatalf("archiver received a connection: %+v", archiver.connected)
	}
}

func TestDriveDisabledAndStatus(t *testing.T) {
	archiver := &fakeDriveArchiver{status: archivewire.DriveStatus{Kind: archivewire.RemoteKindDrive}}
	service, err := NewDriveService(archiver, nil, "", "", "")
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
	local.archiver.(*fakeDriveArchiver).status.Kind = archivewire.RemoteKindLocal
	if view, _ = local.Status(context.Background()); view.ConnectEnabled {
		t.Fatalf("local remote must not offer connecting: %+v", view)
	}
}

func TestDriveCallbackRedirects(t *testing.T) {
	gin.SetMode(gin.TestMode)
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	service, _, _ := newTestDriveService(t)
	archive, _, _, _, _ := newTestService(t)
	logs, err := runlogs.NewHandler(stubLogs{}, logger)
	if err != nil {
		t.Fatal(err)
	}
	handler, err := NewHandler(archive, service, logs, logger)
	if err != nil {
		t.Fatal(err)
	}
	router := gin.New()
	if err := RegisterRoutes(router.Group("/api/v1/admin/archive"), handler); err != nil {
		t.Fatal(err)
	}
	do := func(method, path string) *httptest.ResponseRecorder {
		recorder := httptest.NewRecorder()
		router.ServeHTTP(recorder, httptest.NewRequest(method, path, nil))
		return recorder
	}
	// Without a principal the email is empty on both sides, which is how AUTH_MODE=off behaves too.
	response := do(http.MethodPost, "/api/v1/admin/archive/drive/connect")
	var body struct {
		Data struct {
			URL string `json:"url"`
		} `json:"data"`
	}
	if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil || response.Code != http.StatusOK || body.Data.URL == "" {
		t.Fatalf("connect: %d %s", response.Code, response.Body.String())
	}
	cases := map[string]string{
		"/api/v1/admin/archive/drive/callback?state=" + stateOf(body.Data.URL) + "&code=good-code": archivePage + "?drive=connected",
		"/api/v1/admin/archive/drive/callback?state=unknown&code=good-code":                        archivePage + "?drive_error=expired",
		"/api/v1/admin/archive/drive/callback?error=access_denied":                                 archivePage + "?drive_error=consent_access_denied",
	}
	for path, want := range cases {
		response := do(http.MethodGet, path)
		if response.Code != http.StatusFound || response.Header().Get("Location") != want {
			t.Errorf("%s: %d -> %q, want %q", path, response.Code, response.Header().Get("Location"), want)
		}
	}
}

func TestClientMapsDriveErrors(t *testing.T) {
	archiver := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		if r.Method == http.MethodPut {
			w.WriteHeader(http.StatusConflict)
			_, _ = io.WriteString(w, `{"error":{"code":"WORKER_BUSY","message":"busy"}}`)
			return
		}
		w.WriteHeader(http.StatusConflict)
		_, _ = io.WriteString(w, `{"error":{"code":"DRIVE_UNSUPPORTED","message":"local"}}`)
	}))
	defer archiver.Close()
	client, err := NewClient(archiver.URL, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := client.ConnectDrive(context.Background(), archivewire.DriveConnection{}); !errors.Is(err, ErrArchiverBusy) {
		t.Fatalf("busy: %v", err)
	}
	if _, err := client.DisconnectDrive(context.Background()); !errors.Is(err, ErrDriveUnsupported) {
		t.Fatalf("unsupported: %v", err)
	}
}
