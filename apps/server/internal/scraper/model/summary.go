package model

import "time"

// ServiceStatus describes private readiness independently from collection health.
type ServiceStatus string

const (
	// ServiceReady means the private worker and its dependencies are ready.
	ServiceReady ServiceStatus = "READY"
	// ServiceNotReady means the service responded but cannot accept work.
	ServiceNotReady ServiceStatus = "NOT_READY"
	// ServiceUnreachable means no valid readiness response could be obtained.
	ServiceUnreachable ServiceStatus = "UNREACHABLE"
)

// ScraperSummary retains all four sources even when configuration is missing.
type ScraperSummary struct {
	Source        Source
	Config        *ScraperConfig
	ServiceStatus ServiceStatus
	LastRun       *ScraperRun
	// NextRunAt is the next scheduled slot while the source and its schedule are enabled; for a source in
	// the crawl queue it is when the next batch can start.
	NextRunAt *time.Time
	// Queue is the crawl queue's view of the source; nil when the source runs on its schedule.
	Queue *QueueStatus
}
