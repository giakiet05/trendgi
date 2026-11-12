package model

import "testing"

func TestComputeBacklog(t *testing.T) {
	marks := []Watermark{
		{Topic: "raw-news", Partition: 0, Low: 0, High: 120},  // continues from previous end 100
		{Topic: "raw-news", Partition: 1, Low: 50, High: 80},  // previous end 30 expired below low 50
		{Topic: "raw-tiktok", Partition: 0, Low: 0, High: 10}, // previous end 900 > high: topic recreated
		{Topic: "raw-youtube", Partition: 0, Low: 5, High: 9}, // never ingested: start at low
		{Topic: "raw-threads", Partition: 0, Low: 0, High: 0}, // empty topic
	}
	previous := []Offset{
		{Topic: "raw-news", Partition: 0, EndOffset: 100},
		{Topic: "raw-news", Partition: 1, EndOffset: 30},
		{Topic: "raw-tiktok", Partition: 0, EndOffset: 900},
	}
	backlog := ComputeBacklog(marks, previous)
	want := []PartitionBacklog{
		{Topic: "raw-news", Partition: 0, Low: 0, High: 120, Next: 100, Pending: 20},
		{Topic: "raw-news", Partition: 1, Low: 50, High: 80, Next: 50, Pending: 30, Expired: 20},
		{Topic: "raw-tiktok", Partition: 0, Low: 0, High: 10, Next: 0, Pending: 10},
		{Topic: "raw-youtube", Partition: 0, Low: 5, High: 9, Next: 5, Pending: 4},
		{Topic: "raw-threads", Partition: 0, Next: 0},
	}
	if !backlog.Available || backlog.Pending != 64 || backlog.Expired != 20 || len(backlog.Partitions) != len(want) {
		t.Fatalf("backlog = %+v", backlog)
	}
	for i, got := range backlog.Partitions {
		if got != want[i] {
			t.Errorf("partition %d = %+v, want %+v", i, got, want[i])
		}
	}
	if empty := ComputeBacklog(nil, nil); !empty.Available || empty.Pending != 0 || len(empty.Partitions) != 0 {
		t.Fatalf("empty = %+v", empty)
	}
}
