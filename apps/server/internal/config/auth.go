package config

import (
	"errors"
	"fmt"
	"net/mail"
	"net/url"
	"strings"
	"time"
)

// AuthMode selects how dashboard users sign in (plan v0.8 section 3.15, ADR-0030).
type AuthMode string

const (
	// AuthModeOIDC signs users in with an OpenID Connect provider (Google by default).
	AuthModeOIDC AuthMode = "oidc"
	// AuthModeOff treats every request as an admin; allowed only in dev mode for the local stack.
	AuthModeOff AuthMode = "off"

	defaultOIDCIssuer = "https://accounts.google.com"
	defaultSessionTTL = 30 * 24 * time.Hour
	minServiceToken   = 32
)

// AuthConfig holds sign-in and session settings.
type AuthConfig struct {
	Mode AuthMode
	// Issuer is the OIDC issuer URL used for discovery.
	Issuer       string
	ClientID     string
	ClientSecret string
	// PublicURL is the dashboard origin users reach, e.g. https://trends.example.org; the callback is
	// PublicURL + /api/v1/auth/callback and state-changing requests must come from this origin.
	PublicURL string
	// BootstrapAdminEmail always has the ADMIN role, so the Access tab can never lock everyone out.
	BootstrapAdminEmail string
	SessionTTL          time.Duration
	// ServiceToken authenticates non-human clients (the processor backtest CLI) as ADMIN; empty disables it.
	ServiceToken string
}

// SecureCookies reports whether session cookies must be marked Secure (HTTPS public URL).
func (c AuthConfig) SecureCookies() bool { return strings.HasPrefix(c.PublicURL, "https://") }

// loadAuth reads AUTH_* variables.
//
// Parameters:
//   - lookup: environment lookup.
//   - mode: application mode; AUTH_MODE=off is rejected outside dev mode.
//
// Returns the validated settings or an error naming the first invalid variable.
func loadAuth(lookup lookupFunc, mode Mode) (AuthConfig, error) {
	cfg := AuthConfig{
		Mode:                AuthMode(valueOrDefault(lookup, "AUTH_MODE", string(AuthModeOIDC))),
		Issuer:              valueOrDefault(lookup, "AUTH_OIDC_ISSUER", defaultOIDCIssuer),
		ClientID:            valueOrDefault(lookup, "AUTH_OIDC_CLIENT_ID", ""),
		ClientSecret:        valueOrDefault(lookup, "AUTH_OIDC_CLIENT_SECRET", ""),
		PublicURL:           strings.TrimRight(valueOrDefault(lookup, "AUTH_PUBLIC_URL", ""), "/"),
		BootstrapAdminEmail: strings.ToLower(valueOrDefault(lookup, "AUTH_BOOTSTRAP_ADMIN_EMAIL", "")),
		ServiceToken:        valueOrDefault(lookup, "SERVER_SERVICE_TOKEN", ""),
		SessionTTL:          defaultSessionTTL,
	}
	if raw := valueOrDefault(lookup, "AUTH_SESSION_TTL", ""); raw != "" {
		ttl, err := time.ParseDuration(raw)
		if err != nil || ttl < time.Hour {
			return AuthConfig{}, fmt.Errorf("AUTH_SESSION_TTL must be a duration of at least 1h: %q", raw)
		}
		cfg.SessionTTL = ttl
	}
	if cfg.ServiceToken != "" && len(cfg.ServiceToken) < minServiceToken {
		return AuthConfig{}, fmt.Errorf("SERVER_SERVICE_TOKEN must be at least %d characters", minServiceToken)
	}
	switch cfg.Mode {
	case AuthModeOff:
		if mode != ModeDev {
			return AuthConfig{}, errors.New("AUTH_MODE=off is only allowed with APP_MODE=dev")
		}
		return cfg, nil
	case AuthModeOIDC:
	default:
		return AuthConfig{}, fmt.Errorf("AUTH_MODE must be oidc or off: %q", cfg.Mode)
	}
	for name, value := range map[string]string{"AUTH_OIDC_CLIENT_ID": cfg.ClientID, "AUTH_OIDC_CLIENT_SECRET": cfg.ClientSecret,
		"AUTH_PUBLIC_URL": cfg.PublicURL, "AUTH_BOOTSTRAP_ADMIN_EMAIL": cfg.BootstrapAdminEmail} {
		if value == "" {
			return AuthConfig{}, fmt.Errorf("%s is required when AUTH_MODE=oidc", name)
		}
	}
	if parsed, err := url.Parse(cfg.PublicURL); err != nil || parsed.Host == "" || (parsed.Scheme != "https" && parsed.Scheme != "http") {
		return AuthConfig{}, fmt.Errorf("AUTH_PUBLIC_URL must be an absolute http(s) URL: %q", cfg.PublicURL)
	}
	if parsed, err := mail.ParseAddress(cfg.BootstrapAdminEmail); err != nil || parsed.Address != cfg.BootstrapAdminEmail {
		return AuthConfig{}, fmt.Errorf("AUTH_BOOTSTRAP_ADMIN_EMAIL must be a plain email address")
	}
	return cfg, nil
}
