package config

import (
	"fmt"
	"net/url"
	"time"
)

// BackupConfig is the private endpoint of the backup service (plan v0.8 section 3.14).
type BackupConfig struct {
	URL            string
	RequestTimeout time.Duration
	// DriveClientID and DriveClientSecret are the Google OAuth client of "Connect Google Drive"
	// (ADR-0032); they default to the sign-in client (AUTH_OIDC_CLIENT_ID/SECRET).
	DriveClientID     string
	DriveClientSecret string
	// PublicURL is the dashboard origin (AUTH_PUBLIC_URL); the Drive callback is PublicURL + its path.
	PublicURL string
}

// DriveConnectEnabled reports whether the dashboard can run the Drive OAuth flow.
func (c BackupConfig) DriveConnectEnabled() bool {
	return c.DriveClientID != "" && c.DriveClientSecret != "" && c.PublicURL != ""
}

// DefaultBackupConfig supplies the Docker service URL and a bounded request timeout.
func DefaultBackupConfig() BackupConfig {
	return BackupConfig{URL: "http://backup:8080", RequestTimeout: 10 * time.Second}
}

// loadBackup reads BACKUP_URL (default http://backup:8080), BACKUP_REQUEST_TIMEOUT (default 10s)
// and BACKUP_DRIVE_CLIENT_ID/SECRET (default the sign-in client of auth); PublicURL comes from auth.
func loadBackup(lookup lookupFunc, auth AuthConfig) (BackupConfig, error) {
	cfg := DefaultBackupConfig()
	cfg.URL = valueOrDefault(lookup, "BACKUP_URL", cfg.URL)
	u, err := url.Parse(cfg.URL)
	if err != nil || u == nil || (u.Scheme != "http" && u.Scheme != "https") || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
		return cfg, fmt.Errorf("BACKUP_URL must be an HTTP service URL without credentials, query, or fragment")
	}
	timeout, err := parsePositiveDuration(lookup, "BACKUP_REQUEST_TIMEOUT", cfg.RequestTimeout)
	if err != nil {
		return cfg, err
	}
	cfg.RequestTimeout = timeout
	cfg.DriveClientID = valueOrDefault(lookup, "BACKUP_DRIVE_CLIENT_ID", auth.ClientID)
	cfg.DriveClientSecret = valueOrDefault(lookup, "BACKUP_DRIVE_CLIENT_SECRET", auth.ClientSecret)
	cfg.PublicURL = auth.PublicURL
	return cfg, nil
}
