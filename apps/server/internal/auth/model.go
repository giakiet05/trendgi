// Package auth signs dashboard users in with OpenID Connect and decides what each request may do
// (plan v0.8 section 3.15, ADR-0030).
//
// Users sign in with an OIDC provider (Google by default); the server keeps a session in MongoDB and
// sends only an opaque cookie. The email list with roles lives in MongoDB and is edited in the
// dashboard's Access tab; one bootstrap email from the environment is always an admin.
package auth

import (
	"errors"
	"net/mail"
	"net/url"
	"strings"
	"time"
)

// Role is what a signed-in user may do.
type Role string

const (
	// RoleAdmin may do everything, including controls, configuration, the Access tab and archive restores.
	RoleAdmin Role = "ADMIN"
	// RoleViewer may read every page but change nothing.
	RoleViewer Role = "VIEWER"
)

// Valid reports whether the role is known.
func (r Role) Valid() bool { return r == RoleAdmin || r == RoleViewer }

// Principal kinds.
const (
	// KindUser is a person signed in through OIDC.
	KindUser = "user"
	// KindService is a non-human client holding SERVER_SERVICE_TOKEN.
	KindService = "service"
	// KindDev is every request while AUTH_MODE=off on a dev stack.
	KindDev = "dev"
)

// Principal is who sent a request.
type Principal struct {
	Email string `json:"email"`
	Role  Role   `json:"role"`
	Kind  string `json:"kind"`
	// Picture is the provider avatar URL of a signed-in user; empty for service and dev principals.
	Picture string `json:"picture,omitempty"`
}

// IsAdmin reports whether the principal holds the ADMIN role.
func (p *Principal) IsAdmin() bool { return p != nil && p.Role == RoleAdmin }

// User is one email allowed to sign in.
type User struct {
	Email     string    `bson:"_id" json:"email"`
	Role      Role      `bson:"role" json:"role"`
	AddedBy   string    `bson:"added_by" json:"added_by"`
	CreatedAt time.Time `bson:"created_at" json:"created_at"`
	UpdatedAt time.Time `bson:"updated_at" json:"updated_at"`
	// Bootstrap marks the environment admin, listed for visibility but not editable.
	Bootstrap bool `bson:"-" json:"bootstrap"`
}

// Session is a signed-in browser; only the SHA-256 of its cookie value is stored.
type Session struct {
	ID        string    `bson:"_id"`
	Email     string    `bson:"email"`
	Picture   string    `bson:"picture,omitempty"`
	CreatedAt time.Time `bson:"created_at"`
	ExpiresAt time.Time `bson:"expires_at"`
}

// LoginState protects one sign-in attempt between the redirect to the provider and the callback.
type LoginState struct {
	ID        string    `bson:"_id"`
	Nonce     string    `bson:"nonce"`
	Verifier  string    `bson:"verifier"`
	ReturnTo  string    `bson:"return_to"`
	ExpiresAt time.Time `bson:"expires_at"`
}

var (
	// ErrUserNotFound reports an email that is not on the list.
	ErrUserNotFound = errors.New("user not found")
	// ErrSessionNotFound reports a missing or expired session.
	ErrSessionNotFound = errors.New("session not found")
	// ErrLoginStateNotFound reports a callback without a matching, unexpired sign-in attempt.
	ErrLoginStateNotFound = errors.New("sign-in attempt not found or expired")
	// ErrNotAllowed reports a verified email that is not on the list.
	ErrNotAllowed = errors.New("email is not allowed to sign in")
	// ErrEmailNotVerified reports a provider account whose email the provider has not verified.
	ErrEmailNotVerified = errors.New("provider has not verified this email")
	// ErrBootstrapUser reports an attempt to change the environment admin through the Access tab.
	ErrBootstrapUser = errors.New("the bootstrap admin is set by AUTH_BOOTSTRAP_ADMIN_EMAIL and cannot be changed here")
	// ErrProviderUnavailable reports that the OIDC provider could not be reached.
	ErrProviderUnavailable = errors.New("sign-in provider unavailable")
)

// ValidationError names an invalid input field.
type ValidationError struct {
	Field   string
	Message string
}

// Error implements error.
func (e *ValidationError) Error() string { return e.Field + " " + e.Message }

// NormalizeEmail lower-cases and validates a plain email address.
//
// Returns the normalized address or a ValidationError for `email`.
func NormalizeEmail(raw string) (string, error) {
	email := strings.ToLower(strings.TrimSpace(raw))
	parsed, err := mail.ParseAddress(email)
	if err != nil || parsed.Address != email {
		return "", &ValidationError{Field: "email", Message: "must be a plain email address"}
	}
	return email, nil
}

// SafeReturnPath keeps a post-login redirect inside the dashboard: a path starting with one slash, else "/admin".
func SafeReturnPath(raw string) string {
	if !strings.HasPrefix(raw, "/") || strings.HasPrefix(raw, "//") || strings.Contains(raw, "\\") || strings.ContainsAny(raw, "\r\n") {
		return "/admin"
	}
	return raw
}

// SafePicture keeps an avatar URL only when it is https, so the dashboard never loads an image over plain HTTP
// or from a javascript: or data: URL a misbehaving provider might send.
func SafePicture(raw string) string {
	parsed, err := url.Parse(raw)
	if err != nil || parsed.Scheme != "https" || parsed.Host == "" {
		return ""
	}
	return parsed.String()
}
