package backupworker

import (
	"bytes"
	"encoding/json"
	"regexp"
	"strconv"
	"sync"
	"time"
)

// progressInterval is how often a long tool reports progress into the run log.
const progressInterval = 30 * time.Second

// ProgressFunc receives one progress report: a short message and its fields.
type ProgressFunc func(message string, fields map[string]any)

// mongoProgressLine matches a mongodump/mongorestore progress line, for example
// `2026-11-29T13:23:04.123+0000	[####....]  trend_detection.items  1.2GB/3.4GB  (35.3%)`.
var mongoProgressLine = regexp.MustCompile(`\[[#.]+\]\s+(\S+)\s+(\S+)\s+\(([\d.]+)%\)`)

// lineThrottle splits written bytes into lines and lets a handler report at most once per interval.
type lineThrottle struct {
	mu       sync.Mutex
	pending  []byte
	interval time.Duration
	now      func() time.Time
	last     time.Time
	// handle inspects one line and returns the report to emit (ok false when the line is not progress).
	handle func(line []byte) (string, map[string]any, bool)
	emit   ProgressFunc
}

// Write consumes complete lines; the first progress line is reported at once, then one per interval.
func (t *lineThrottle) Write(p []byte) (int, error) {
	t.mu.Lock()
	defer t.mu.Unlock()
	t.pending = append(t.pending, p...)
	for {
		index := bytes.IndexByte(t.pending, '\n')
		if index < 0 {
			break
		}
		line := bytes.TrimSpace(t.pending[:index])
		t.pending = t.pending[index+1:]
		message, fields, ok := t.handle(line)
		if !ok {
			continue
		}
		if now := t.now(); t.last.IsZero() || now.Sub(t.last) >= t.interval {
			t.last = now
			t.emit(message, fields)
		}
	}
	return len(p), nil
}

// newMongoProgress reports mongodump/mongorestore progress lines (namespace, amount, percent).
func newMongoProgress(emit ProgressFunc) *lineThrottle {
	return &lineThrottle{interval: progressInterval, now: time.Now, emit: emit, handle: func(line []byte) (string, map[string]any, bool) {
		match := mongoProgressLine.FindSubmatch(line)
		if match == nil {
			return "", nil, false
		}
		return "progress", map[string]any{"namespace": string(match[1]), "amount": string(match[2]), "percent": string(match[3])}, true
	}}
}

// rcloneStats is the `stats` object of rclone's JSON log.
type rcloneStats struct {
	Bytes          int64    `json:"bytes"`
	TotalBytes     int64    `json:"totalBytes"`
	Transfers      int64    `json:"transfers"`
	TotalTransfers int64    `json:"totalTransfers"`
	Checks         int64    `json:"checks"`
	TotalChecks    int64    `json:"totalChecks"`
	Speed          float64  `json:"speed"`
	ETA            *float64 `json:"eta"`
}

// rcloneProgressFields turns one rclone JSON log line with a `stats` object into progress fields.
func rcloneProgressFields(line []byte) (map[string]any, bool) {
	if !bytes.Contains(line, []byte(`"stats"`)) {
		return nil, false
	}
	var entry struct {
		Stats *rcloneStats `json:"stats"`
	}
	if err := json.Unmarshal(line, &entry); err != nil || entry.Stats == nil {
		return nil, false
	}
	stats := entry.Stats
	fields := map[string]any{"bytes": stats.Bytes, "total_bytes": stats.TotalBytes, "transfers": stats.Transfers,
		"total_transfers": stats.TotalTransfers, "checks": stats.Checks, "total_checks": stats.TotalChecks,
		"speed_bytes": int64(stats.Speed)}
	if stats.ETA != nil {
		fields["eta_seconds"] = int64(*stats.ETA)
	}
	return fields, true
}

// isCopiedLine reports an rclone JSON log line about one transferred file.
func isCopiedLine(line []byte) bool {
	return bytes.Contains(line, []byte(`"msg":"Copied (new)`)) || bytes.Contains(line, []byte(`"msg":"Copied (replaced`))
}

// rcloneLogArgs are the flags that make rclone print JSON lines with periodic stats on stderr.
func rcloneLogArgs() []string {
	return []string{"--use-json-log", "-v", "--stats", strconv.Itoa(int(progressInterval.Seconds())) + "s"}
}
