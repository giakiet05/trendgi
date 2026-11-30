package backup

import (
	"context"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"

	"github.com/coreos/go-oidc/v3/oidc"
	"github.com/giakiet05/thesis/apps/server/internal/backupwire"
	"golang.org/x/oauth2"
)

// DriveCallbackPath is where Google returns the browser after "Connect Google Drive" (ADR-0032);
// register PublicURL + DriveCallbackPath as a redirect URI of the OAuth client.
const DriveCallbackPath = "/api/v1/admin/backup/drive/callback"

// driveScope lets rclone see and change only the files it created.
const driveScope = "https://www.googleapis.com/auth/drive.file"

// googleIssuer is the OIDC issuer whose ID token names the connected account.
const googleIssuer = "https://accounts.google.com"

// driveStateTTL bounds how long a started connection may wait for the callback.
const driveStateTTL = 10 * time.Minute

// Drive connection errors.
var (
	// ErrDriveConnectDisabled means no OAuth client or public URL is configured.
	ErrDriveConnectDisabled = errors.New("drive connect is not configured")
	// ErrDriveStateInvalid means an unknown, expired or reused state, or a different admin than the one who started.
	ErrDriveStateInvalid = errors.New("drive connection state is invalid or expired")
	// ErrDriveUnsupported means the backup remote is not a Drive remote.
	ErrDriveUnsupported = errors.New("the backup remote is not a Google Drive remote")
)

// DriveWorker is the Drive part of the backup worker's private API.
type DriveWorker interface {
	DriveStatus(ctx context.Context) (backupwire.DriveStatus, error)
	ConnectDrive(ctx context.Context, connection backupwire.DriveConnection) (backupwire.DriveStatus, error)
	DisconnectDrive(ctx context.Context) (backupwire.DriveStatus, error)
}

// DriveGrant is what the OAuth exchange yields: the token for rclone and the account email.
type DriveGrant struct {
	Token backupwire.DriveToken
	Email string
}

// DriveOAuth runs Google's authorization code flow with PKCE for the Drive scope.
type DriveOAuth interface {
	// AuthCodeURL returns the consent page URL.
	AuthCodeURL(ctx context.Context, state, verifier string) (string, error)
	// Exchange redeems the code and returns the token and the verified account email.
	Exchange(ctx context.Context, code, verifier string) (DriveGrant, error)
}

// DriveView is the body of GET /backup/drive.
type DriveView struct {
	Status backupwire.DriveStatus `json:"status"`
	// ConnectEnabled tells the dashboard whether to offer "Connect Google Drive".
	ConnectEnabled bool `json:"connect_enabled"`
	// RedirectURI must be registered on the OAuth client; empty when connecting is disabled.
	RedirectURI string `json:"redirect_uri"`
}

// pendingDrive is one started connection waiting for its callback.
type pendingDrive struct {
	verifier string
	email    string
	expires  time.Time
}

// DriveService connects, reports and disconnects the backup remote's Google Drive account.
//
// The token passes through memory only: it goes from Google to the backup worker, never to MongoDB or a log.
type DriveService struct {
	worker       DriveWorker
	oauth        DriveOAuth
	clientID     string
	clientSecret string
	redirectURI  string
	now          func() time.Time

	mu      sync.Mutex
	pending map[string]pendingDrive
}

// NewDriveService wires the service; oauth may be nil when connecting is disabled.
func NewDriveService(worker DriveWorker, oauth DriveOAuth, clientID, clientSecret, redirectURI string) (*DriveService, error) {
	if worker == nil {
		return nil, errors.New("drive backup worker is required")
	}
	return &DriveService{worker: worker, oauth: oauth, clientID: clientID, clientSecret: clientSecret, redirectURI: redirectURI,
		now: time.Now, pending: map[string]pendingDrive{}}, nil
}

// enabled reports whether the OAuth flow can run.
func (s *DriveService) enabled() bool {
	return s.oauth != nil && s.clientID != "" && s.clientSecret != "" && s.redirectURI != ""
}

// Status returns the backup worker's view of the remote plus whether connecting is possible.
//
// Errors: backup worker errors.
func (s *DriveService) Status(ctx context.Context) (DriveView, error) {
	status, err := s.worker.DriveStatus(ctx)
	if err != nil {
		return DriveView{}, err
	}
	view := DriveView{Status: status, ConnectEnabled: s.enabled() && status.Kind == backupwire.RemoteKindDrive}
	if view.ConnectEnabled {
		view.RedirectURI = s.redirectURI
	}
	return view, nil
}

// BeginConnect creates a one-time state for the admin and returns Google's consent URL.
//
// Errors: ErrDriveConnectDisabled or a provider error.
func (s *DriveService) BeginConnect(ctx context.Context, email string) (string, error) {
	if !s.enabled() {
		return "", ErrDriveConnectDisabled
	}
	state, err := randomToken()
	if err != nil {
		return "", err
	}
	verifier := oauth2.GenerateVerifier()
	target, err := s.oauth.AuthCodeURL(ctx, state, verifier)
	if err != nil {
		return "", err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	s.dropExpired()
	s.pending[state] = pendingDrive{verifier: verifier, email: strings.ToLower(email), expires: s.now().Add(driveStateTTL)}
	return target, nil
}

// CompleteConnect redeems the callback for the admin who started it and hands the token to the backup worker.
//
// Returns the connected account email.
// Errors: ErrDriveStateInvalid, an exchange error or a backup worker error (ErrWorkerBusy while a run is active).
func (s *DriveService) CompleteConnect(ctx context.Context, state, code, email string) (string, error) {
	if !s.enabled() {
		return "", ErrDriveConnectDisabled
	}
	s.mu.Lock()
	pending, ok := s.pending[state]
	delete(s.pending, state) // one use, whatever happens next
	s.mu.Unlock()
	if !ok || state == "" || s.now().After(pending.expires) || pending.email != strings.ToLower(email) {
		return "", ErrDriveStateInvalid
	}
	if code == "" {
		return "", fmt.Errorf("%w: no authorization code", ErrDriveStateInvalid)
	}
	grant, err := s.oauth.Exchange(ctx, code, pending.verifier)
	if err != nil {
		return "", err
	}
	if grant.Token.RefreshToken == "" {
		return "", errors.New("google returned no refresh token")
	}
	_, err = s.worker.ConnectDrive(ctx, backupwire.DriveConnection{ClientID: s.clientID, ClientSecret: s.clientSecret,
		Token: grant.Token, Email: grant.Email, ConnectedBy: pending.email})
	if err != nil {
		return "", err
	}
	return grant.Email, nil
}

// Disconnect removes the token from the backup worker, which also revokes it at Google.
//
// Errors: backup worker errors.
func (s *DriveService) Disconnect(ctx context.Context) (DriveView, error) {
	status, err := s.worker.DisconnectDrive(ctx)
	if err != nil {
		return DriveView{}, err
	}
	view := DriveView{Status: status, ConnectEnabled: s.enabled() && status.Kind == backupwire.RemoteKindDrive}
	if view.ConnectEnabled {
		view.RedirectURI = s.redirectURI
	}
	return view, nil
}

// dropExpired forgets states past their deadline; the caller holds mu.
func (s *DriveService) dropExpired() {
	now := s.now()
	for state, pending := range s.pending {
		if now.After(pending.expires) {
			delete(s.pending, state)
		}
	}
}

// randomToken returns 32 random bytes, URL-safe.
func randomToken() (string, error) {
	buffer := make([]byte, 32)
	if _, err := rand.Read(buffer); err != nil {
		return "", fmt.Errorf("generate state: %w", err)
	}
	return base64.RawURLEncoding.EncodeToString(buffer), nil
}

// GoogleDriveOAuth implements DriveOAuth against accounts.google.com, discovering it lazily.
type GoogleDriveOAuth struct {
	clientID, clientSecret, redirectURI string

	mu       sync.Mutex
	config   *oauth2.Config
	verifier *oidc.IDTokenVerifier
}

// NewGoogleDriveOAuth remembers the client; discovery happens on first use.
func NewGoogleDriveOAuth(clientID, clientSecret, redirectURI string) *GoogleDriveOAuth {
	return &GoogleDriveOAuth{clientID: clientID, clientSecret: clientSecret, redirectURI: redirectURI}
}

// discover loads Google's OIDC metadata once.
func (g *GoogleDriveOAuth) discover(ctx context.Context) (*oauth2.Config, *oidc.IDTokenVerifier, error) {
	g.mu.Lock()
	defer g.mu.Unlock()
	if g.config != nil {
		return g.config, g.verifier, nil
	}
	provider, err := oidc.NewProvider(ctx, googleIssuer)
	if err != nil {
		return nil, nil, fmt.Errorf("%w: discover %s: %v", ErrWorkerUnavailable, googleIssuer, err)
	}
	g.config = &oauth2.Config{ClientID: g.clientID, ClientSecret: g.clientSecret, RedirectURL: g.redirectURI,
		Endpoint: provider.Endpoint(), Scopes: []string{oidc.ScopeOpenID, "email", driveScope}}
	g.verifier = provider.Verifier(&oidc.Config{ClientID: g.clientID})
	return g.config, g.verifier, nil
}

// AuthCodeURL implements DriveOAuth; offline access with forced consent always yields a refresh token.
func (g *GoogleDriveOAuth) AuthCodeURL(ctx context.Context, state, verifier string) (string, error) {
	config, _, err := g.discover(ctx)
	if err != nil {
		return "", err
	}
	return config.AuthCodeURL(state, oauth2.AccessTypeOffline, oauth2.SetAuthURLParam("prompt", "consent"),
		oauth2.S256ChallengeOption(verifier)), nil
}

// Exchange implements DriveOAuth and verifies the ID token to read the account email.
func (g *GoogleDriveOAuth) Exchange(ctx context.Context, code, verifier string) (DriveGrant, error) {
	config, idVerifier, err := g.discover(ctx)
	if err != nil {
		return DriveGrant{}, err
	}
	token, err := config.Exchange(ctx, code, oauth2.VerifierOption(verifier))
	if err != nil {
		return DriveGrant{}, fmt.Errorf("exchange authorization code: %w", err)
	}
	grant := DriveGrant{Token: backupwire.DriveToken{AccessToken: token.AccessToken, TokenType: token.TokenType,
		RefreshToken: token.RefreshToken, Expiry: token.Expiry.UTC()}}
	if !strings.Contains(" "+fmt.Sprint(token.Extra("scope"))+" ", " "+driveScope+" ") {
		return DriveGrant{}, errors.New("the Drive permission was not granted")
	}
	raw, ok := token.Extra("id_token").(string)
	if !ok || raw == "" {
		return DriveGrant{}, errors.New("google returned no id_token")
	}
	idToken, err := idVerifier.Verify(ctx, raw)
	if err != nil {
		return DriveGrant{}, fmt.Errorf("verify id_token: %w", err)
	}
	var claims struct {
		Email string `json:"email"`
	}
	if err := idToken.Claims(&claims); err != nil {
		return DriveGrant{}, fmt.Errorf("decode id_token claims: %w", err)
	}
	grant.Email = claims.Email
	return grant, nil
}
