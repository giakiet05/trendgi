package archiver

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"strings"
	"sync"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/archivewire"
)

// Object is one entry of `rclone lsjson`.
type Object struct {
	Path    string    `json:"Path"`
	Name    string    `json:"Name"`
	Size    int64     `json:"Size"`
	ModTime time.Time `json:"ModTime"`
	IsDir   bool      `json:"IsDir"`
}

// Rclone wraps the rclone commands the steps use.
type Rclone struct {
	runner Runner
}

// JoinRemote appends a sub path to an rclone remote path such as `gdrive:archive`, `gdrive:` or `/data`.
func JoinRemote(base, sub string) string {
	sub = strings.Trim(sub, "/")
	if sub == "" {
		return base
	}
	if strings.HasSuffix(base, ":") || strings.HasSuffix(base, "/") {
		return base + sub
	}
	return base + "/" + sub
}

// LsJSON lists files (never directories) below path; a missing directory lists as empty.
//
// Parameters:
//   - path: remote path.
//   - recursive: whether to descend into sub directories.
func (r Rclone) LsJSON(ctx context.Context, path string, recursive bool) ([]Object, error) {
	args := []string{"lsjson", path, "--files-only", "--no-mimetype"}
	if recursive {
		args = append(args, "--recursive")
	}
	var out bytes.Buffer
	if err := r.runner.Run(ctx, Command{Name: "rclone", Args: args, Stdout: &out}); err != nil {
		if strings.Contains(err.Error(), "directory not found") {
			return nil, nil
		}
		return nil, err
	}
	var objects []Object
	if err := json.Unmarshal(out.Bytes(), &objects); err != nil {
		return nil, fmt.Errorf("decode rclone lsjson of %s: %w", path, err)
	}
	return objects, nil
}

// CopyTo copies one file to an exact destination path; rclone verifies size and hash after the transfer.
//
// Parameters:
//   - progress: receives rclone's periodic transfer stats; nil ignores them.
func (r Rclone) CopyTo(ctx context.Context, source, destination string, progress ProgressFunc) error {
	args := append([]string{"copyto", source, destination}, rcloneLogArgs()...)
	return r.runner.Run(ctx, Command{Name: "rclone", Args: args, Stderr: &copyCounter{progress: progress}})
}

// Copy copies new and changed files from source to destination and returns how many were transferred.
//
// Parameters:
//   - progress: receives rclone's periodic transfer stats; nil ignores them.
//   - extra: additional flags such as filters (`--max-age 2026-11-01`).
func (r Rclone) Copy(ctx context.Context, source, destination string, progress ProgressFunc, extra ...string) (int, error) {
	args := append(append([]string{"copy", source, destination}, rcloneLogArgs()...), extra...)
	counter := &copyCounter{progress: progress}
	err := r.runner.Run(ctx, Command{Name: "rclone", Args: args, Stderr: counter})
	return counter.Count(), err
}

// Check verifies that every file of source exists at destination with the same size and hash.
func (r Rclone) Check(ctx context.Context, source, destination string) error {
	return r.runner.Run(ctx, Command{Name: "rclone", Args: []string{"check", source, destination, "--one-way"}})
}

// Cat streams one remote file to w.
func (r Rclone) Cat(ctx context.Context, path string, w io.Writer) error {
	return r.runner.Run(ctx, Command{Name: "rclone", Args: []string{"cat", path}, Stdout: w})
}

// Rcat writes the content of reader to one remote file.
func (r Rclone) Rcat(ctx context.Context, path string, reader io.Reader) error {
	return r.runner.Run(ctx, Command{Name: "rclone", Args: []string{"rcat", path}, Stdin: reader})
}

// DeleteFile removes one remote file (Drive moves it to the trash).
func (r Rclone) DeleteFile(ctx context.Context, path string) error {
	return r.runner.Run(ctx, Command{Name: "rclone", Args: []string{"deletefile", path}})
}

// DeleteListed removes the files under root named, one per line, in listFile.
func (r Rclone) DeleteListed(ctx context.Context, root, listFile string) error {
	return r.runner.Run(ctx, Command{Name: "rclone", Args: []string{"delete", root, "--files-from-raw", listFile}})
}

// Size returns the object count and total bytes below path; a missing directory counts as empty.
func (r Rclone) Size(ctx context.Context, path string) (int64, int64, error) {
	var out bytes.Buffer
	if err := r.runner.Run(ctx, Command{Name: "rclone", Args: []string{"size", path, "--json"}, Stdout: &out}); err != nil {
		if strings.Contains(err.Error(), "directory not found") {
			return 0, 0, nil
		}
		return 0, 0, err
	}
	var size struct {
		Count int64 `json:"count"`
		Bytes int64 `json:"bytes"`
	}
	if err := json.Unmarshal(out.Bytes(), &size); err != nil {
		return 0, 0, fmt.Errorf("decode rclone size of %s: %w", path, err)
	}
	return size.Count, size.Bytes, nil
}

// About returns the storage of the account behind a remote (`rclone about remote: --json`).
//
// Errors: rclone failures; Google's refusal of the token appears as `invalid_grant` in the message.
func (r Rclone) About(ctx context.Context, remote string) (archivewire.DriveQuota, error) {
	var out bytes.Buffer
	var quota archivewire.DriveQuota
	if err := r.runner.Run(ctx, Command{Name: "rclone", Args: []string{"about", remote, "--json"}, Stdout: &out}); err != nil {
		return quota, err
	}
	var about struct {
		Total   *int64 `json:"total"`
		Used    *int64 `json:"used"`
		Free    *int64 `json:"free"`
		Trashed *int64 `json:"trashed"`
	}
	if err := json.Unmarshal(out.Bytes(), &about); err != nil {
		return quota, fmt.Errorf("decode rclone about of %s: %w", remote, err)
	}
	return archivewire.DriveQuota{TotalBytes: about.Total, UsedBytes: about.Used, FreeBytes: about.Free, TrashedBytes: about.Trashed}, nil
}

// copyCounter counts the "Copied" lines of rclone's JSON log on stderr and forwards its stats lines.
type copyCounter struct {
	mu       sync.Mutex
	pending  []byte
	count    int
	progress ProgressFunc
}

// Write scans complete lines and keeps a partial last line for the next call.
func (c *copyCounter) Write(p []byte) (int, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.pending = append(c.pending, p...)
	scanner := bufio.NewScanner(bytes.NewReader(c.pending))
	consumed := 0
	for scanner.Scan() {
		line := scanner.Bytes()
		if consumed+len(line) >= len(c.pending) {
			break // no newline yet: keep the partial line
		}
		consumed += len(line) + 1
		if isCopiedLine(line) {
			c.count++
		} else if c.progress != nil {
			if fields, ok := rcloneProgressFields(line); ok {
				c.progress("progress", fields)
			}
		}
	}
	c.pending = append([]byte(nil), c.pending[consumed:]...)
	return len(p), nil
}

// Count returns the number of transferred files seen so far.
func (c *copyCounter) Count() int {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.count
}
