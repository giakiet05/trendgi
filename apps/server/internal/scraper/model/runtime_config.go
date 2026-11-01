package model

import "time"

// RuntimeConfig is a read-only projection of one scraper's startup defaults.
// Defaults exclude credentials, broker addresses, paths, and per-run overrides.
type RuntimeConfig struct {
	Source     Source
	Defaults   map[string]float64
	ObservedAt time.Time
}
