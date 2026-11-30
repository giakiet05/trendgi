package backupworker

import (
	"fmt"
	"sort"
	"time"
)

// KeepBackups decides which backups survive pruning: the newest backup of each of the `daily` most
// recent days plus the newest backup of each of the `weekly` most recent ISO weeks (grandfather-father-son).
//
// Parameters:
//   - times: dump times of the existing backups, in any order.
//   - daily, weekly: retention counts (daily >= 1 keeps at least the newest backup).
//   - location: zone that defines day and week boundaries.
//
// Returns the set of kept times, keyed by Unix nanoseconds.
func KeepBackups(times []time.Time, daily, weekly int, location *time.Location) map[int64]bool {
	sorted := append([]time.Time(nil), times...)
	sort.Slice(sorted, func(i, j int) bool { return sorted[i].After(sorted[j]) })
	keep := map[int64]bool{}
	days, weeks := map[string]bool{}, map[string]bool{}
	for _, at := range sorted {
		local := at.In(location)
		day := local.Format("2006-01-02")
		if !days[day] && len(days) < daily {
			days[day] = true
			keep[at.UnixNano()] = true
		}
		year, week := local.ISOWeek()
		key := fmt.Sprintf("%d-%02d", year, week)
		if !weeks[key] && len(weeks) < weekly {
			weeks[key] = true
			keep[at.UnixNano()] = true
		}
	}
	return keep
}

// CleanupPlan is what CLEANUP_MEDIA would delete and why other old objects stay.
type CleanupPlan struct {
	Delete []Object
	// Bytes is the total size of Delete.
	Bytes int64
	// Protected counts old objects kept because they are evidence of an open trend.
	Protected int
	// NotOnRemote counts old objects kept because the remote lacks an equal-size copy.
	NotOnRemote int
}

// PlanCleanup selects local media objects that may be deleted.
//
// An object is deleted only when it is older than cutoff, the remote holds the same path with the same
// size, and its key is not protected (images of items that are evidence of open trends).
//
// Parameters:
//   - local: objects of the media bucket, paths relative to the bucket.
//   - remote: objects of the bucket's copy on the backup remote, paths relative to that copy.
//   - protected: object keys that must stay local.
//   - cutoff: objects modified at or after it are still hot.
func PlanCleanup(local, remote []Object, protected map[string]bool, cutoff time.Time) CleanupPlan {
	remoteSizes := make(map[string]int64, len(remote))
	for _, object := range remote {
		remoteSizes[object.Path] = object.Size
	}
	var plan CleanupPlan
	for _, object := range local {
		if !object.ModTime.Before(cutoff) {
			continue
		}
		if protected[object.Path] {
			plan.Protected++
			continue
		}
		if size, ok := remoteSizes[object.Path]; !ok || size != object.Size {
			plan.NotOnRemote++
			continue
		}
		plan.Delete = append(plan.Delete, object)
		plan.Bytes += object.Size
	}
	return plan
}
