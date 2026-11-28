package auth

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
)

// memoryStore is an in-memory Store for tests.
type memoryStore struct {
	users    map[string]User
	sessions map[string]Session
	states   map[string]LoginState
}

func newMemoryStore() *memoryStore {
	return &memoryStore{users: map[string]User{}, sessions: map[string]Session{}, states: map[string]LoginState{}}
}

func (m *memoryStore) FindUser(_ context.Context, email string) (User, error) {
	user, ok := m.users[email]
	if !ok {
		return User{}, ErrUserNotFound
	}
	return user, nil
}
func (m *memoryStore) ListUsers(context.Context) ([]User, error) {
	users := []User{}
	for _, user := range m.users {
		users = append(users, user)
	}
	return users, nil
}
func (m *memoryStore) SaveUser(_ context.Context, user User) error {
	m.users[user.Email] = user
	return nil
}
func (m *memoryStore) DeleteUser(_ context.Context, email string) error {
	if _, ok := m.users[email]; !ok {
		return ErrUserNotFound
	}
	delete(m.users, email)
	return nil
}
func (m *memoryStore) CreateSession(_ context.Context, session Session) error {
	m.sessions[session.ID] = session
	return nil
}
func (m *memoryStore) FindSession(_ context.Context, id string, now time.Time) (Session, error) {
	session, ok := m.sessions[id]
	if !ok || !session.ExpiresAt.After(now) {
		return Session{}, ErrSessionNotFound
	}
	return session, nil
}
func (m *memoryStore) DeleteSession(_ context.Context, id string) error {
	delete(m.sessions, id)
	return nil
}
func (m *memoryStore) DeleteSessionsOf(_ context.Context, email string) error {
	for id, session := range m.sessions {
		if session.Email == email {
			delete(m.sessions, id)
		}
	}
	return nil
}
func (m *memoryStore) SaveLoginState(_ context.Context, state LoginState) error {
	m.states[state.ID] = state
	return nil
}
func (m *memoryStore) TakeLoginState(_ context.Context, id string, now time.Time) (LoginState, error) {
	state, ok := m.states[id]
	delete(m.states, id)
	if !ok || !state.ExpiresAt.After(now) {
		return LoginState{}, ErrLoginStateNotFound
	}
	return state, nil
}

// fakeProvider returns a fixed identity and checks the nonce round trip.
type fakeProvider struct {
	identity  Identity
	lastNonce string
}

func (f *fakeProvider) AuthCodeURL(_ context.Context, state, nonce, _ string) (string, error) {
	f.lastNonce = nonce
	return "https://provider.example/auth?state=" + state, nil
}
func (f *fakeProvider) Exchange(_ context.Context, code, _ string, nonce string) (Identity, error) {
	if code != "good" || nonce != f.lastNonce {
		return Identity{}, errors.New("bad exchange")
	}
	return f.identity, nil
}

const (
	publicURL      = "https://trends.example.org"
	bootstrapAdmin = "boss@example.org"
	serviceToken   = "0123456789abcdef0123456789abcdef"
)

func discard() *slog.Logger { return slog.New(slog.NewTextHandler(io.Discard, nil)) }

func newTestService(t *testing.T, identity Identity) (*Service, *memoryStore, *fakeProvider) {
	t.Helper()
	store, provider := newMemoryStore(), &fakeProvider{identity: identity}
	service, err := NewService(store, provider, Options{BootstrapAdmin: bootstrapAdmin, SessionTTL: time.Hour, ServiceToken: serviceToken}, discard())
	if err != nil {
		t.Fatal(err)
	}
	return service, store, provider
}

// signIn runs the whole flow and returns the cookie value.
func signIn(t *testing.T, service *Service, store *memoryStore) (string, error) {
	t.Helper()
	ctx := context.Background()
	if _, err := service.BeginLogin(ctx, "/admin/trends"); err != nil {
		t.Fatal(err)
	}
	var state string
	for id := range store.states {
		state = id
	}
	token, returnTo, err := service.CompleteLogin(ctx, state, "good")
	if err == nil && returnTo != "/admin/trends" {
		t.Fatalf("unexpected return path %q", returnTo)
	}
	return token, err
}

func TestRequiredAccess(t *testing.T) {
	cases := []struct {
		method, path string
		want         Access
	}{
		{http.MethodGet, "/api/v1/admin/overview", AccessPublic},
		{http.MethodGet, "/api/v1/admin/analytics/snapshot", AccessPublic},
		{http.MethodGet, "/api/v1/admin/analytics/topics/t1/analyses", AccessPublic},
		{http.MethodGet, "/api/v1/admin/system/info", AccessPublic},
		{http.MethodGet, "/api/v1/admin/analytics/actions", AccessViewer},
		{http.MethodGet, "/api/v1/admin/events", AccessViewer},
		{http.MethodGet, "/api/v1/admin/pipeline/runs", AccessViewer},
		{http.MethodGet, "/api/v1/admin/system/access", AccessAdmin},
		{http.MethodPost, "/api/v1/admin/analytics/topics/t1/hide", AccessAdmin},
		{http.MethodPut, "/api/v1/admin/pipeline/config", AccessAdmin},
		{http.MethodGet, "/api/v1/admin/overviewx", AccessViewer},
	}
	for _, c := range cases {
		if got := RequiredAccess(c.method, c.path); got != c.want {
			t.Errorf("%s %s: got %d, want %d", c.method, c.path, got, c.want)
		}
	}
}

func TestSignInAllowsOnlyListedVerifiedEmails(t *testing.T) {
	service, store, _ := newTestService(t, Identity{Email: "Guest@Example.org", EmailVerified: true, Picture: "https://lh3.example.com/a.png"})
	if _, err := signIn(t, service, store); !errors.Is(err, ErrNotAllowed) {
		t.Fatalf("unlisted email must be refused, got %v", err)
	}
	if _, err := service.SaveUser(context.Background(), "guest@example.org", RoleViewer, bootstrapAdmin); err != nil {
		t.Fatal(err)
	}
	token, err := signIn(t, service, store)
	if err != nil {
		t.Fatalf("listed email: %v", err)
	}
	principal, err := service.Authenticate(context.Background(), "", token)
	if err != nil || principal == nil || principal.Email != "guest@example.org" || principal.Role != RoleViewer ||
		principal.Picture != "https://lh3.example.com/a.png" {
		t.Fatalf("unexpected principal %+v %v", principal, err)
	}
	if err := service.DeleteUser(context.Background(), "guest@example.org", bootstrapAdmin); err != nil {
		t.Fatal(err)
	}
	if principal, _ := service.Authenticate(context.Background(), "", token); principal != nil {
		t.Fatal("removing an email must end its sessions")
	}

	unverified, store2, _ := newTestService(t, Identity{Email: bootstrapAdmin, EmailVerified: false})
	if _, err := signIn(t, unverified, store2); !errors.Is(err, ErrEmailNotVerified) {
		t.Fatalf("unverified email must be refused, got %v", err)
	}
}

func TestLoginStateIsSingleUseAndBootstrapIsProtected(t *testing.T) {
	service, store, _ := newTestService(t, Identity{Email: bootstrapAdmin, EmailVerified: true})
	if _, err := service.BeginLogin(context.Background(), "//evil.example"); err != nil {
		t.Fatal(err)
	}
	var state string
	for id, attempt := range store.states {
		state = id
		if attempt.ReturnTo != "/admin" {
			t.Fatalf("open redirect not neutralized: %q", attempt.ReturnTo)
		}
	}
	if _, _, err := service.CompleteLogin(context.Background(), state, "good"); err != nil {
		t.Fatal(err)
	}
	if _, _, err := service.CompleteLogin(context.Background(), state, "good"); !errors.Is(err, ErrLoginStateNotFound) {
		t.Fatalf("a state must be single-use, got %v", err)
	}
	if _, err := service.SaveUser(context.Background(), bootstrapAdmin, RoleViewer, "x"); !errors.Is(err, ErrBootstrapUser) {
		t.Fatalf("bootstrap admin must not be editable, got %v", err)
	}
	if _, err := service.SaveUser(context.Background(), "a@example.org", Role("OWNER"), "x"); err == nil {
		t.Fatal("unknown role must be rejected")
	}
	users, _ := service.ListUsers(context.Background())
	if len(users) != 1 || !users[0].Bootstrap {
		t.Fatalf("bootstrap admin must be listed first: %+v", users)
	}
}

// serve runs one request through the middleware and a trivial handler.
func serve(t *testing.T, service *Service, method, path string, header http.Header) int {
	t.Helper()
	gin.SetMode(gin.TestMode)
	router := gin.New()
	group := router.Group("/api/v1/admin", Middleware(service, publicURL, discard()))
	group.Handle(method, strings.TrimPrefix(path, "/api/v1/admin"), func(c *gin.Context) { c.Status(http.StatusOK) })
	request := httptest.NewRequest(method, path, nil)
	for key, values := range header {
		request.Header[key] = values
	}
	recorder := httptest.NewRecorder()
	router.ServeHTTP(recorder, request)
	return recorder.Code
}

func TestMiddlewareEnforcesRolesAndOrigin(t *testing.T) {
	service, store, _ := newTestService(t, Identity{Email: bootstrapAdmin, EmailVerified: true})
	adminToken, err := signIn(t, service, store)
	if err != nil {
		t.Fatal(err)
	}
	cookie := func(token string, origin string) http.Header {
		header := http.Header{"Cookie": {SessionCookie + "=" + token}}
		if origin != "" {
			header.Set("Origin", origin)
		}
		return header
	}
	checks := []struct {
		name         string
		method, path string
		header       http.Header
		want         int
	}{
		{"public read", http.MethodGet, "/api/v1/admin/overview", nil, http.StatusOK},
		{"anonymous viewer read", http.MethodGet, "/api/v1/admin/pipeline/runs", nil, http.StatusUnauthorized},
		{"anonymous write", http.MethodPost, "/api/v1/admin/pipeline/runs", nil, http.StatusUnauthorized},
		{"admin write from dashboard", http.MethodPost, "/api/v1/admin/pipeline/runs", cookie(adminToken, publicURL), http.StatusOK},
		{"admin write cross-site", http.MethodPost, "/api/v1/admin/pipeline/runs", cookie(adminToken, "https://evil.example"), http.StatusForbidden},
		{"admin write without origin", http.MethodPost, "/api/v1/admin/pipeline/runs", cookie(adminToken, ""), http.StatusForbidden},
		{"service token", http.MethodPost, "/api/v1/admin/pipeline/runs", http.Header{"Authorization": {"Bearer " + serviceToken}}, http.StatusOK},
		{"wrong token", http.MethodPost, "/api/v1/admin/pipeline/runs", http.Header{"Authorization": {"Bearer nope"}}, http.StatusUnauthorized},
	}
	for _, check := range checks {
		if got := serve(t, service, check.method, check.path, check.header); got != check.want {
			t.Errorf("%s: got %d, want %d", check.name, got, check.want)
		}
	}

	if _, err := service.SaveUser(context.Background(), "viewer@example.org", RoleViewer, bootstrapAdmin); err != nil {
		t.Fatal(err)
	}
	viewerService := service
	viewerService.provider = &fakeProvider{identity: Identity{Email: "viewer@example.org", EmailVerified: true}}
	viewerToken, err := signIn(t, viewerService, store)
	if err != nil {
		t.Fatal(err)
	}
	if got := serve(t, service, http.MethodGet, "/api/v1/admin/pipeline/runs", cookie(viewerToken, "")); got != http.StatusOK {
		t.Errorf("viewer read: got %d", got)
	}
	if got := serve(t, service, http.MethodPost, "/api/v1/admin/pipeline/runs", cookie(viewerToken, publicURL)); got != http.StatusForbidden {
		t.Errorf("viewer write: got %d", got)
	}
	if got := serve(t, service, http.MethodGet, "/api/v1/admin/system/access", cookie(viewerToken, "")); got != http.StatusForbidden {
		t.Errorf("viewer access tab: got %d", got)
	}
}

func TestDisabledModeActsAsDevAdmin(t *testing.T) {
	service, err := NewService(newMemoryStore(), nil, Options{Disabled: true}, discard())
	if err != nil {
		t.Fatal(err)
	}
	if got := serve(t, service, http.MethodPost, "/api/v1/admin/pipeline/runs", nil); got != http.StatusOK {
		t.Fatalf("dev mode write: got %d", got)
	}
	if _, err := NewService(newMemoryStore(), nil, Options{}, discard()); err == nil {
		t.Fatal("a provider is required when auth is on")
	}
}

func TestSafeReturnPathAndEmail(t *testing.T) {
	for raw, want := range map[string]string{"/admin/trends?x=1": "/admin/trends?x=1", "https://evil": "/admin", "//evil": "/admin", "": "/admin", "/\\evil": "/admin"} {
		if got := SafeReturnPath(raw); got != want {
			t.Errorf("SafeReturnPath(%q) = %q, want %q", raw, got, want)
		}
	}
	for raw, want := range map[string]string{"https://lh3.example.com/a.png": "https://lh3.example.com/a.png", "http://x/a.png": "", "javascript:alert(1)": "", "": ""} {
		if got := SafePicture(raw); got != want {
			t.Errorf("SafePicture(%q) = %q, want %q", raw, got, want)
		}
	}
	if _, err := NormalizeEmail("Name <a@b.c>"); err == nil {
		t.Error("display-name addresses must be rejected")
	}
	if email, err := NormalizeEmail(" A@B.org "); err != nil || email != "a@b.org" {
		t.Errorf("normalize: %q %v", email, err)
	}
}
