// Package backup worker executes backup and restore jobs with mongodump, mongorestore and rclone
// (plan v0.8 section 3.14, ADR-0031). The server dispatches jobs over the private API in api.go.
package backupworker

import (
	"bytes"
	"context"
	"fmt"
	"io"
	"os/exec"
	"strings"
)

// Command is one external tool invocation.
type Command struct {
	// Name is the executable (rclone, mongodump, mongorestore).
	Name string
	// Args never contain secrets: credentials come from the environment or a 0600 config file.
	Args []string
	// Stdin, Stdout and Stderr are optional; a nil Stderr is kept as a bounded tail for error messages.
	Stdin  io.Reader
	Stdout io.Writer
	Stderr io.Writer
}

// String renders the command for logs.
func (c Command) String() string {
	return c.Name + " " + strings.Join(c.Args, " ")
}

// Runner executes external commands; tests replace it with a fake.
type Runner interface {
	// Run blocks until the command exits and returns an error for a non-zero exit.
	Run(ctx context.Context, command Command) error
}

// ExecRunner runs commands as child processes; cancelling ctx kills the process.
type ExecRunner struct{}

// stderrTail is how much of a failed command's stderr is kept in its error.
const stderrTail = 2048

// Run starts the process and waits for it.
//
// Errors: the exit error wrapped with the command name and the tail of stderr.
func (ExecRunner) Run(ctx context.Context, command Command) error {
	// #nosec G204 -- the executable and arguments are built by this package, never taken from requests.
	cmd := exec.CommandContext(ctx, command.Name, command.Args...)
	cmd.Stdin, cmd.Stdout = command.Stdin, command.Stdout
	tail := &tailBuffer{limit: stderrTail}
	if command.Stderr != nil {
		cmd.Stderr = io.MultiWriter(command.Stderr, tail)
	} else {
		cmd.Stderr = tail
	}
	if err := cmd.Run(); err != nil {
		if ctx.Err() != nil {
			return fmt.Errorf("%s interrupted: %w", command.Name, ctx.Err())
		}
		return fmt.Errorf("%s failed: %w: %s", command.Name, err, strings.TrimSpace(tail.String()))
	}
	return nil
}

// tailBuffer keeps only the last limit bytes written to it.
type tailBuffer struct {
	limit int
	buf   bytes.Buffer
}

// Write appends p and drops the oldest bytes beyond the limit.
func (t *tailBuffer) Write(p []byte) (int, error) {
	t.buf.Write(p)
	if extra := t.buf.Len() - t.limit; extra > 0 {
		t.buf.Next(extra)
	}
	return len(p), nil
}

// String returns the kept bytes.
func (t *tailBuffer) String() string { return t.buf.String() }
