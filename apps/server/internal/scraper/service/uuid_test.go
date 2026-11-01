package service

import (
	"encoding/hex"
	"strings"
	"testing"
	"time"
)

// TestUUIDv7Layout verifies the timestamp, version, variant, and uniqueness.
func TestUUIDv7Layout(t *testing.T) {
	now := time.UnixMilli(1793520000123)
	seen := make(map[string]bool)
	for index := 0; index < 100; index++ {
		id, err := newUUIDv7(now)
		if err != nil {
			t.Fatal(err)
		}
		if !isCanonicalUUIDv7(id) || seen[id] {
			t.Fatalf("invalid or repeated UUID: %s", id)
		}
		seen[id] = true
		bytes, err := hex.DecodeString(strings.ReplaceAll(id, "-", ""))
		if err != nil {
			t.Fatal(err)
		}
		var timestamp int64
		for _, value := range bytes[:6] {
			timestamp = timestamp<<8 | int64(value)
		}
		if timestamp != now.UnixMilli() {
			t.Fatalf("UUID timestamp %d != %d", timestamp, now.UnixMilli())
		}
	}
}

// TestUUIDv7RejectsOtherFormats verifies canonical ID and timestamp boundaries.
func TestUUIDv7RejectsOtherFormats(t *testing.T) {
	for _, id := range []string{"", "bad", "019A0000-0000-7000-8000-000000000001", "019a0000-0000-4000-8000-000000000001", "019a0000-0000-7000-c000-000000000001", "019a0000-0000-7000-8000-00000000000g"} {
		if isCanonicalUUIDv7(id) {
			t.Fatalf("accepted invalid UUIDv7: %s", id)
		}
	}
	for _, now := range []time.Time{time.UnixMilli(-1), time.UnixMilli(1 << 48)} {
		if _, err := newUUIDv7(now); err == nil {
			t.Fatalf("accepted out-of-range timestamp: %s", now)
		}
	}
}
