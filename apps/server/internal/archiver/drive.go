package archiver

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/archivewire"
)

// driveAccountFile sits next to rclone.conf and records who connected the remote (no secret inside).
const driveAccountFile = "drive-account.json"

// googleRevokeURL revokes a Google OAuth token.
const googleRevokeURL = "https://oauth2.googleapis.com/revoke"

// ErrDriveUnsupported reports an archive remote that is not an rclone remote (a plain directory).
var ErrDriveUnsupported = errors.New("the archive remote is not an rclone remote")

// driveAccount is the content of drive-account.json.
type driveAccount struct {
	Email       string    `json:"email"`
	ConnectedAt time.Time `json:"connected_at"`
	ConnectedBy string    `json:"connected_by"`
}

// Drive manages the Google Drive section of rclone.conf for the archive remote (ADR-0032).
//
// Writes are not synchronised here: callers run them through Executor.Exclusive so no rclone
// process (which rewrites the file when it refreshes the token) runs at the same time.
type Drive struct {
	configPath string
	remote     string
	rclone     Rclone
	revokeURL  string
	http       *http.Client
	now        func() time.Time
}

// NewDrive creates the manager.
//
// Parameters:
//   - configPath: rclone.conf path (RCLONE_CONFIG).
//   - remote: ARCHIVER_REMOTE.
//   - runner: runs `rclone about`.
func NewDrive(configPath, remote string, runner Runner) (*Drive, error) {
	if configPath == "" || remote == "" || runner == nil {
		return nil, errors.New("rclone config path, remote and runner are required")
	}
	return &Drive{configPath: configPath, remote: remote, rclone: Rclone{runner: runner}, revokeURL: googleRevokeURL,
		http: &http.Client{Timeout: 15 * time.Second}, now: time.Now}, nil
}

// RemoteName returns the rclone remote name of an archive path (`gdrive:folder` -> `gdrive`).
//
// Returns false for a plain directory path such as `/archive`.
func RemoteName(remote string) (string, bool) {
	name, _, found := strings.Cut(remote, ":")
	if !found || name == "" || strings.ContainsAny(name, `/\`) {
		return "", false
	}
	return name, true
}

// Status reports the remote kind, whether rclone.conf holds it, who connected it and the account quota.
//
// The quota call is bounded by ctx; a failure is reported in Problem, never as an error.
func (d *Drive) Status(ctx context.Context) archivewire.DriveStatus {
	status := archivewire.DriveStatus{Kind: archivewire.RemoteKindLocal, Remote: d.remote, CheckedAt: d.now().UTC()}
	name, ok := RemoteName(d.remote)
	if !ok {
		return status
	}
	status.Kind, status.RemoteName = archivewire.RemoteKindDrive, name
	content, err := os.ReadFile(d.configPath) // #nosec G703 G304 -- RCLONE_CONFIG from the environment, not from requests
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		status.Problem = archivewire.DriveProblemUnreachable
		return status
	}
	fields, found := readSection(string(content), name)
	if !found {
		return status
	}
	if kind := fields["type"]; kind != "" && kind != "drive" {
		status.Kind = archivewire.RemoteKindOther
	}
	status.Configured = true
	if account, err := d.readAccount(); err == nil {
		status.Email, status.ConnectedBy = account.Email, account.ConnectedBy
		connected := account.ConnectedAt
		status.ConnectedAt = &connected
	}
	quota, err := d.rclone.About(ctx, name+":")
	switch {
	case err == nil:
		status.Quota = &quota
	case strings.Contains(err.Error(), "invalid_grant"):
		status.Problem = archivewire.DriveProblemTokenInvalid
	default:
		status.Problem = archivewire.DriveProblemUnreachable
	}
	return status
}

// Connect writes the remote section with the token and records the account.
//
// Errors: ErrDriveUnsupported, a validation error or a file error.
func (d *Drive) Connect(connection archivewire.DriveConnection) error {
	name, ok := RemoteName(d.remote)
	if !ok {
		return ErrDriveUnsupported
	}
	if err := connection.Validate(); err != nil {
		return err
	}
	token, err := json.Marshal(connection.Token) // #nosec G117 -- rclone.conf must hold the token; this is its only destination
	if err != nil {
		return fmt.Errorf("encode token: %w", err)
	}
	content, err := os.ReadFile(d.configPath) // #nosec G703 G304 -- RCLONE_CONFIG from the environment, not from requests
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		return fmt.Errorf("read rclone config: %w", err)
	}
	section := []string{"type = drive", "client_id = " + connection.ClientID, "client_secret = " + connection.ClientSecret,
		"scope = drive.file", "token = " + string(token), "team_drive = "}
	if err := writeFileAtomic(d.configPath, []byte(replaceSection(string(content), name, section))); err != nil {
		return fmt.Errorf("write rclone config: %w", err)
	}
	account, err := json.Marshal(driveAccount{Email: connection.Email, ConnectedAt: d.now().UTC(), ConnectedBy: connection.ConnectedBy})
	if err != nil {
		return fmt.Errorf("encode drive account: %w", err)
	}
	if err := writeFileAtomic(d.accountPath(), account); err != nil {
		return fmt.Errorf("write drive account: %w", err)
	}
	return nil
}

// Disconnect removes the remote section and the account record.
//
// Returns the refresh token that was stored (empty when none), so the caller can revoke it after
// releasing the executor.
// Errors: ErrDriveUnsupported or a file error.
func (d *Drive) Disconnect() (string, error) {
	name, ok := RemoteName(d.remote)
	if !ok {
		return "", ErrDriveUnsupported
	}
	content, err := os.ReadFile(d.configPath) // #nosec G703 G304 -- RCLONE_CONFIG from the environment, not from requests
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		return "", fmt.Errorf("read rclone config: %w", err)
	}
	fields, found := readSection(string(content), name)
	refresh := ""
	if raw := fields["token"]; raw != "" {
		var token archivewire.DriveToken
		if json.Unmarshal([]byte(raw), &token) == nil {
			refresh = token.RefreshToken
		}
	}
	if found {
		if err := writeFileAtomic(d.configPath, []byte(removeSection(string(content), name))); err != nil {
			return "", fmt.Errorf("write rclone config: %w", err)
		}
	}
	if err := os.Remove(d.accountPath()); err != nil && !errors.Is(err, os.ErrNotExist) {
		return "", fmt.Errorf("remove drive account: %w", err)
	}
	return refresh, nil
}

// Revoke asks Google to revoke a token.
//
// Errors: a transport error or a non-200 answer (an already revoked token answers 400).
func (d *Drive) Revoke(ctx context.Context, token string) error {
	if token == "" {
		return nil
	}
	// #nosec G704 -- revokeURL is Google's constant endpoint (replaced only in tests), never a request value.
	request, err := http.NewRequestWithContext(ctx, http.MethodPost, d.revokeURL, strings.NewReader(url.Values{"token": {token}}.Encode()))
	if err != nil {
		return fmt.Errorf("build revoke request: %w", err)
	}
	request.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	response, err := d.http.Do(request) // #nosec G704 -- see above
	if err != nil {
		return fmt.Errorf("send revoke request: %w", err)
	}
	defer response.Body.Close()
	_, _ = io.Copy(io.Discard, io.LimitReader(response.Body, 4096)) // drain so the connection is reused
	if response.StatusCode != http.StatusOK {
		return fmt.Errorf("revoke answered HTTP %d", response.StatusCode)
	}
	return nil
}

// accountPath is drive-account.json next to rclone.conf.
func (d *Drive) accountPath() string {
	return filepath.Join(filepath.Dir(d.configPath), driveAccountFile)
}

// readAccount reads drive-account.json.
func (d *Drive) readAccount() (driveAccount, error) {
	var account driveAccount
	data, err := os.ReadFile(d.accountPath()) // #nosec G703 G304 -- next to RCLONE_CONFIG, not from requests
	if err != nil {
		return account, err
	}
	if err := json.Unmarshal(data, &account); err != nil {
		return account, fmt.Errorf("decode drive account: %w", err)
	}
	return account, nil
}

// sectionHeader returns the section name of an INI header line, or false.
func sectionHeader(line string) (string, bool) {
	trimmed := strings.TrimSpace(line)
	if len(trimmed) < 2 || trimmed[0] != '[' || trimmed[len(trimmed)-1] != ']' {
		return "", false
	}
	return strings.TrimSpace(trimmed[1 : len(trimmed)-1]), true
}

// readSection returns the key/value pairs of one rclone.conf section.
func readSection(content, name string) (map[string]string, bool) {
	fields, found, inside := map[string]string{}, false, false
	scanner := bufio.NewScanner(strings.NewReader(content))
	scanner.Buffer(make([]byte, 0, 64*1024), 1<<20)
	for scanner.Scan() {
		line := scanner.Text()
		if header, ok := sectionHeader(line); ok {
			inside = header == name
			found = found || inside
			continue
		}
		if !inside {
			continue
		}
		if key, value, ok := strings.Cut(line, "="); ok {
			fields[strings.TrimSpace(key)] = strings.TrimSpace(value)
		}
	}
	return fields, found
}

// removeSection drops one section (header and body) and keeps every other line unchanged.
func removeSection(content, name string) string {
	var out bytes.Buffer
	inside := false
	for _, line := range strings.SplitAfter(content, "\n") {
		if header, ok := sectionHeader(line); ok {
			inside = header == name
		}
		if !inside && line != "" {
			out.WriteString(line)
		}
	}
	return out.String()
}

// replaceSection removes the section and appends it with the given body lines.
func replaceSection(content, name string, body []string) string {
	rest := strings.TrimRight(removeSection(content, name), "\n")
	var out strings.Builder
	if rest != "" {
		out.WriteString(rest + "\n\n")
	}
	out.WriteString("[" + name + "]\n")
	for _, line := range body {
		out.WriteString(line + "\n")
	}
	return out.String()
}

// writeFileAtomic writes a 0600 file through a temporary file in the same directory and a rename.
func writeFileAtomic(path string, data []byte) error {
	temp, err := os.CreateTemp(filepath.Dir(path), "."+filepath.Base(path)+".tmp-*")
	if err != nil {
		return err
	}
	name := temp.Name()
	defer func() { _ = os.Remove(name) }() // no-op after a successful rename
	if err := temp.Chmod(0o600); err != nil {
		_ = temp.Close()
		return err
	}
	if _, err := temp.Write(data); err != nil {
		_ = temp.Close()
		return err
	}
	if err := temp.Close(); err != nil {
		return err
	}
	return os.Rename(name, path)
}
