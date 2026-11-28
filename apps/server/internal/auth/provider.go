package auth

import (
	"context"
	"errors"
	"fmt"
	"sync"

	"github.com/coreos/go-oidc/v3/oidc"
	"golang.org/x/oauth2"
)

// Identity is what the provider vouches for after a sign-in.
type Identity struct {
	Email         string
	EmailVerified bool
	// Picture is the account's avatar URL (`profile` scope); empty when the provider sends none.
	Picture string
}

// Provider runs the OIDC authorization code flow with PKCE.
type Provider interface {
	// AuthCodeURL returns the provider URL the browser is sent to.
	AuthCodeURL(ctx context.Context, state, nonce, verifier string) (string, error)
	// Exchange redeems the callback code and verifies the ID token and its nonce.
	Exchange(ctx context.Context, code, verifier, nonce string) (Identity, error)
}

// OIDCProvider discovers the issuer lazily, so the server starts even while the provider is unreachable.
type OIDCProvider struct {
	issuer, clientID, clientSecret, redirectURL string

	mu       sync.Mutex
	config   *oauth2.Config
	verifier *oidc.IDTokenVerifier
}

// NewOIDCProvider remembers the client settings; discovery happens on first use.
func NewOIDCProvider(issuer, clientID, clientSecret, redirectURL string) *OIDCProvider {
	return &OIDCProvider{issuer: issuer, clientID: clientID, clientSecret: clientSecret, redirectURL: redirectURL}
}

// discover loads the issuer metadata once.
//
// Returns ErrProviderUnavailable wrapping the discovery error.
func (p *OIDCProvider) discover(ctx context.Context) (*oauth2.Config, *oidc.IDTokenVerifier, error) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.config != nil {
		return p.config, p.verifier, nil
	}
	provider, err := oidc.NewProvider(ctx, p.issuer)
	if err != nil {
		return nil, nil, fmt.Errorf("%w: discover %s: %v", ErrProviderUnavailable, p.issuer, err)
	}
	p.config = &oauth2.Config{ClientID: p.clientID, ClientSecret: p.clientSecret, RedirectURL: p.redirectURL,
		Endpoint: provider.Endpoint(), Scopes: []string{oidc.ScopeOpenID, "email", "profile"}}
	p.verifier = provider.Verifier(&oidc.Config{ClientID: p.clientID})
	return p.config, p.verifier, nil
}

// AuthCodeURL implements Provider.
func (p *OIDCProvider) AuthCodeURL(ctx context.Context, state, nonce, verifier string) (string, error) {
	config, _, err := p.discover(ctx)
	if err != nil {
		return "", err
	}
	return config.AuthCodeURL(state, oidc.Nonce(nonce), oauth2.S256ChallengeOption(verifier)), nil
}

// Exchange implements Provider.
func (p *OIDCProvider) Exchange(ctx context.Context, code, verifier, nonce string) (Identity, error) {
	config, idVerifier, err := p.discover(ctx)
	if err != nil {
		return Identity{}, err
	}
	token, err := config.Exchange(ctx, code, oauth2.VerifierOption(verifier))
	if err != nil {
		return Identity{}, fmt.Errorf("exchange authorization code: %w", err)
	}
	raw, ok := token.Extra("id_token").(string)
	if !ok || raw == "" {
		return Identity{}, errors.New("provider returned no id_token")
	}
	idToken, err := idVerifier.Verify(ctx, raw)
	if err != nil {
		return Identity{}, fmt.Errorf("verify id_token: %w", err)
	}
	if idToken.Nonce != nonce {
		return Identity{}, errors.New("id_token nonce does not match the sign-in attempt")
	}
	var claims struct {
		Email         string `json:"email"`
		EmailVerified bool   `json:"email_verified"`
		Picture       string `json:"picture"`
	}
	if err := idToken.Claims(&claims); err != nil {
		return Identity{}, fmt.Errorf("decode id_token claims: %w", err)
	}
	return Identity{Email: claims.Email, EmailVerified: claims.EmailVerified, Picture: claims.Picture}, nil
}
