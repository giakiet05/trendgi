package auth

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"log/slog"
	"time"

	"golang.org/x/oauth2"
)

// loginStateTTL bounds how long a user may stay on the provider's sign-in page.
const loginStateTTL = 10 * time.Minute

// Options configures the service.
type Options struct {
	// Disabled treats every request as a dev admin (AUTH_MODE=off on a dev stack).
	Disabled bool
	// BootstrapAdmin is always an admin and cannot be edited in the Access tab.
	BootstrapAdmin string
	SessionTTL     time.Duration
	// ServiceToken authenticates non-human clients as admin; empty disables it.
	ServiceToken string
}

// Service signs users in and out, resolves principals and edits the email list.
type Service struct {
	store    Store
	provider Provider
	options  Options
	logger   *slog.Logger
	now      func() time.Time
}

// NewService wires the service; provider may be nil only when auth is disabled.
func NewService(store Store, provider Provider, options Options, logger *slog.Logger) (*Service, error) {
	if store == nil || logger == nil {
		return nil, errors.New("auth store and logger are required")
	}
	if provider == nil && !options.Disabled {
		return nil, errors.New("an OIDC provider is required unless auth is disabled")
	}
	return &Service{store: store, provider: provider, options: options, logger: logger, now: func() time.Time { return time.Now().UTC() }}, nil
}

// randomToken returns n random bytes in URL-safe base64.
func randomToken(n int) (string, error) {
	buffer := make([]byte, n)
	if _, err := rand.Read(buffer); err != nil {
		return "", fmt.Errorf("read random bytes: %w", err)
	}
	return base64.RawURLEncoding.EncodeToString(buffer), nil
}

// sessionID hashes a cookie value, so a database dump never holds usable session tokens.
func sessionID(token string) string {
	sum := sha256.Sum256([]byte(token))
	return hex.EncodeToString(sum[:])
}

// BeginLogin stores a single-use sign-in attempt and returns the provider URL.
//
// Returns ErrProviderUnavailable when discovery fails, or a database error.
func (s *Service) BeginLogin(ctx context.Context, returnTo string) (string, error) {
	state, err := randomToken(24)
	if err != nil {
		return "", err
	}
	nonce, err := randomToken(24)
	if err != nil {
		return "", err
	}
	verifier := oauth2.GenerateVerifier()
	url, err := s.provider.AuthCodeURL(ctx, state, nonce, verifier)
	if err != nil {
		return "", err
	}
	if err := s.store.SaveLoginState(ctx, LoginState{ID: state, Nonce: nonce, Verifier: verifier, ReturnTo: SafeReturnPath(returnTo),
		ExpiresAt: s.now().Add(loginStateTTL)}); err != nil {
		return "", err
	}
	return url, nil
}

// CompleteLogin redeems the callback and opens a session for a listed, verified email.
//
// Returns the cookie value, the path to return to, and ErrLoginStateNotFound, ErrEmailNotVerified,
// ErrNotAllowed, ErrProviderUnavailable or a database/exchange error.
func (s *Service) CompleteLogin(ctx context.Context, state, code string) (string, string, error) {
	attempt, err := s.store.TakeLoginState(ctx, state, s.now())
	if err != nil {
		return "", "", err
	}
	identity, err := s.provider.Exchange(ctx, code, attempt.Verifier, attempt.Nonce)
	if err != nil {
		return "", "", err
	}
	if !identity.EmailVerified {
		return "", "", ErrEmailNotVerified
	}
	email, err := NormalizeEmail(identity.Email)
	if err != nil {
		return "", "", ErrNotAllowed
	}
	if _, err := s.roleOf(ctx, email); err != nil {
		if errors.Is(err, ErrUserNotFound) {
			s.logger.WarnContext(ctx, "sign-in refused for unlisted email", "email", email)
			return "", "", ErrNotAllowed
		}
		return "", "", err
	}
	token, err := randomToken(32)
	if err != nil {
		return "", "", err
	}
	now := s.now()
	if err := s.store.CreateSession(ctx, Session{ID: sessionID(token), Email: email, Picture: SafePicture(identity.Picture),
		CreatedAt: now, ExpiresAt: now.Add(s.options.SessionTTL)}); err != nil {
		return "", "", err
	}
	s.logger.InfoContext(ctx, "user signed in", "email", email)
	return token, attempt.ReturnTo, nil
}

// roleOf returns the role of an email: ADMIN for the bootstrap admin, else the listed role.
func (s *Service) roleOf(ctx context.Context, email string) (Role, error) {
	if email == s.options.BootstrapAdmin {
		return RoleAdmin, nil
	}
	user, err := s.store.FindUser(ctx, email)
	if err != nil {
		return "", err
	}
	return user.Role, nil
}

// Authenticate resolves a request's principal from its bearer token or session cookie.
//
// Parameters:
//   - bearer: value after `Bearer ` in Authorization, or empty.
//   - cookie: session cookie value, or empty.
//
// Returns nil without an error for an anonymous request (no or stale credentials), or a database error.
// The role is read on every request, so removing an email or changing its role applies at once.
func (s *Service) Authenticate(ctx context.Context, bearer, cookie string) (*Principal, error) {
	if s.options.Disabled {
		return &Principal{Email: "dev@localhost", Role: RoleAdmin, Kind: KindDev}, nil
	}
	if bearer != "" && s.options.ServiceToken != "" &&
		subtle.ConstantTimeCompare([]byte(bearer), []byte(s.options.ServiceToken)) == 1 {
		return &Principal{Email: "service", Role: RoleAdmin, Kind: KindService}, nil
	}
	if cookie == "" {
		return nil, nil
	}
	session, err := s.store.FindSession(ctx, sessionID(cookie), s.now())
	if errors.Is(err, ErrSessionNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	role, err := s.roleOf(ctx, session.Email)
	if errors.Is(err, ErrUserNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &Principal{Email: session.Email, Role: role, Kind: KindUser, Picture: session.Picture}, nil
}

// Logout deletes the session of a cookie value; an unknown cookie is not an error.
func (s *Service) Logout(ctx context.Context, cookie string) error {
	if cookie == "" {
		return nil
	}
	return s.store.DeleteSession(ctx, sessionID(cookie))
}

// ListUsers returns the bootstrap admin first, then every listed email.
func (s *Service) ListUsers(ctx context.Context) ([]User, error) {
	users, err := s.store.ListUsers(ctx)
	if err != nil {
		return nil, err
	}
	listed := []User{}
	if s.options.BootstrapAdmin != "" {
		listed = append(listed, User{Email: s.options.BootstrapAdmin, Role: RoleAdmin, AddedBy: "AUTH_BOOTSTRAP_ADMIN_EMAIL", Bootstrap: true})
	}
	for _, user := range users {
		if user.Email != s.options.BootstrapAdmin {
			listed = append(listed, user)
		}
	}
	return listed, nil
}

// SaveUser adds an email or changes its role; roles are read on every request, so a change applies at once.
//
// Returns the stored user, a ValidationError, ErrBootstrapUser or a database error.
func (s *Service) SaveUser(ctx context.Context, rawEmail string, role Role, by string) (User, error) {
	email, err := NormalizeEmail(rawEmail)
	if err != nil {
		return User{}, err
	}
	if !role.Valid() {
		return User{}, &ValidationError{Field: "role", Message: "must be ADMIN or VIEWER"}
	}
	if email == s.options.BootstrapAdmin {
		return User{}, ErrBootstrapUser
	}
	now := s.now()
	user := User{Email: email, Role: role, AddedBy: by, CreatedAt: now, UpdatedAt: now}
	existing, err := s.store.FindUser(ctx, email)
	switch {
	case err == nil:
		user.CreatedAt, user.AddedBy = existing.CreatedAt, existing.AddedBy
	case !errors.Is(err, ErrUserNotFound):
		return User{}, err
	}
	if err := s.store.SaveUser(ctx, user); err != nil {
		return User{}, err
	}
	s.logger.InfoContext(ctx, "access list changed", "email", email, "role", role, "by", by)
	return user, nil
}

// DeleteUser removes an email and ends its sessions.
//
// Returns ErrBootstrapUser, ErrUserNotFound, a ValidationError or a database error.
func (s *Service) DeleteUser(ctx context.Context, rawEmail, by string) error {
	email, err := NormalizeEmail(rawEmail)
	if err != nil {
		return err
	}
	if email == s.options.BootstrapAdmin {
		return ErrBootstrapUser
	}
	if err := s.store.DeleteUser(ctx, email); err != nil {
		return err
	}
	if err := s.store.DeleteSessionsOf(ctx, email); err != nil {
		return err
	}
	s.logger.InfoContext(ctx, "access list changed", "email", email, "role", "removed", "by", by)
	return nil
}
