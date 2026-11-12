package model

import "fmt"

// Watermark is the low (oldest retained) and high (next to be written) offset of one partition.
type Watermark struct {
	Topic     string `json:"topic"`
	Partition int64  `json:"partition"`
	Low       int64  `json:"low"`
	High      int64  `json:"high"`
}

// PartitionBacklog is the ingest backlog of one partition.
type PartitionBacklog struct {
	Topic     string
	Partition int64
	Low       int64
	High      int64
	// Next is where the next ingest run starts reading (after clamping to Low).
	Next int64
	// Pending events wait in Kafka for the next ingest run.
	Pending int64
	// Expired events left Kafka retention before any run ingested them.
	Expired int64
}

// Backlog summarizes Kafka events not yet ingested; Available is false when the worker could not read Kafka.
type Backlog struct {
	Available  bool
	Partitions []PartitionBacklog
	Pending    int64
	Expired    int64
}

// ComputeBacklog applies the same planning rules as SEAL_INPUT: continue from the last
// completed ingest run's end offsets, else from the low watermark; offsets below the low
// watermark have expired; an end beyond the high watermark (topic recreated) restarts at low.
func ComputeBacklog(watermarks []Watermark, previous []Offset) Backlog {
	ends := make(map[string]int64, len(previous))
	for _, offset := range previous {
		ends[partitionKey(offset.Topic, offset.Partition)] = offset.EndOffset
	}
	backlog := Backlog{Available: true, Partitions: make([]PartitionBacklog, 0, len(watermarks))}
	for _, mark := range watermarks {
		next, known := ends[partitionKey(mark.Topic, mark.Partition)]
		expired := int64(0)
		switch {
		case !known || next > mark.High:
			next = mark.Low
		case next < mark.Low:
			expired, next = mark.Low-next, mark.Low
		}
		pending := max(mark.High-next, 0)
		backlog.Partitions = append(backlog.Partitions, PartitionBacklog{Topic: mark.Topic, Partition: mark.Partition, Low: mark.Low, High: mark.High, Next: next, Pending: pending, Expired: expired})
		backlog.Pending += pending
		backlog.Expired += expired
	}
	return backlog
}

// partitionKey identifies a topic partition in maps.
func partitionKey(topic string, partition int64) string {
	return fmt.Sprintf("%s/%d", topic, partition)
}
