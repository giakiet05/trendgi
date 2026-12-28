package model

import (
	"fmt"
	"maps"
	"math"
	"slices"
	"time"
)

// QueueSettings are the numbers the crawl queue works with for one source (ADR-0057). Admins change them on
// the scraper page; DefaultQueueSettings holds the values used until then.
type QueueSettings struct {
	// BatchSize is the largest batch; that many due targets start at once.
	BatchSize int
	// BatchWait is how long a due target waits for the batch to fill up, so a browser is not started for one.
	BatchWait time.Duration
	// KeywordsPerBatch is how many of the targets in one batch may be keywords.
	KeywordsPerBatch int
	// TargetsPerDay caps how many seeds and keywords are crawled in a day, manual runs included; zero means no
	// cap. Batches are spaced to spread the cap over the day.
	TargetsPerDay int

	// BusyInterval to SlowestInterval are the steps between two crawls of a seed, and of a YouTube keyword.
	BusyInterval, ActiveInterval, NormalInterval, SlowInterval, SlowestInterval time.Duration
	// BusyPostsPerDay and ActivePostsPerDay are the posting rates from which a seed is crawled that often.
	BusyPostsPerDay, ActivePostsPerDay float64
	// QuietAfter without a new post makes a seed slow, SilentAfter makes it slowest. Every crawl reads back to
	// the previous one, so nothing is lost, only found later.
	QuietAfter, SilentAfter time.Duration
	// DormantAfter without a new post marks a seed as a candidate for an admin to turn off.
	DormantAfter time.Duration
	// RateWeight is the weight of the newest crawl in the moving average of posts per day.
	RateWeight float64
	// SeedSpread is the time over which the first crawls of new seeds are spread.
	SeedSpread time.Duration
	// VisibleShare, VisibleMinInterval and VisibleMaxInterval pace Facebook seeds. Logged out, a visit shows
	// only the 6 to 9 newest posts, so a seed is visited again after this share of the time in which its
	// visible posts are replaced, within the two bounds.
	VisibleShare                           float64
	VisibleMinInterval, VisibleMaxInterval time.Duration

	// KeywordInterval is the time between two searches of a keyword, except on YouTube.
	KeywordInterval time.Duration
	// A keyword is hot while it is newer than KeywordNewFor or fed its topic within KeywordHotFor.
	KeywordNewFor, KeywordHotFor time.Duration
	// SearchesPerDay is the YouTube search budget; YouTube allows 100 search.list calls a day by default.
	SearchesPerDay int
	// VideosPerSearch is how many new videos a YouTube search is planned to find. A search returns only the 50
	// newest and topics burst, so the plan leaves most of the page free (experiments/queue-budget).
	VideosPerSearch float64
	// SearchWindow is how far back a YouTube search looks (YOUTUBE_MAX_AGE_HOURS).
	SearchWindow time.Duration

	// CancelDelay keeps the targets of a cancelled batch from starting again at once.
	CancelDelay time.Duration
	// LostRetry and FailedRetry are how long a target without an outcome and a failed target wait for the next
	// try. The wait never grows; after SlowAfterFailures failures in a row the target returns to its usual
	// interval, so a deleted channel does not take turns from working ones.
	LostRetry, FailedRetry time.Duration
	SlowAfterFailures      int
	// ErrorPause and BlockedPause are how long a source rests after a failed and after a blocked run. They are
	// the same after every run: a growing rest turned a few unrelated errors into a day without crawling.
	ErrorPause, BlockedPause time.Duration
	// MaxBlockedRuns is how many blocked runs in a row stop a source until an admin looks at it; zero never
	// stops it.
	MaxBlockedRuns int
	// PaceBlockFactor stretches the gap between Facebook batches after each block, up to PaceMax; every clean
	// batch keeps the PaceRecovery share of the stretch.
	PaceBlockFactor, PaceMax, PaceRecovery float64

	// DelayStart, DelayMin and DelayMax bound the average pause between TikTok targets. The range is narrow
	// because TikTok asks for a challenge about every ten minutes whatever the pace, so longer pauses only add
	// challenges per target (experiments/tiktok-fewer-challenges).
	DelayStart, DelayMin, DelayMax time.Duration
	// DelayBlockFactor and DelayRecovery change that pause after a blocked and after a clean batch.
	DelayBlockFactor, DelayRecovery float64
	// DelaySpread is how far one pause may lie from the average, as a share of it.
	DelaySpread float64
}

// QueueUnit names the unit in which a setting is stored and shown.
type QueueUnit string

const (
	QueueUnitSeconds QueueUnit = "SECONDS"
	QueueUnitMinutes QueueUnit = "MINUTES"
	QueueUnitHours   QueueUnit = "HOURS"
	QueueUnitDays    QueueUnit = "DAYS"
	// QueueUnitCount is a whole number, QueueUnitNumber any number.
	QueueUnitCount  QueueUnit = "COUNT"
	QueueUnitNumber QueueUnit = "NUMBER"
)

// duration returns the length of one unit of time, or zero for plain numbers.
func (u QueueUnit) duration() time.Duration {
	switch u {
	case QueueUnitSeconds:
		return time.Second
	case QueueUnitMinutes:
		return time.Minute
	case QueueUnitHours:
		return time.Hour
	case QueueUnitDays:
		return 24 * time.Hour
	default:
		return 0
	}
}

// QueueSettingGroup sorts settings by what they control.
type QueueSettingGroup string

const (
	QueueGroupBatch    QueueSettingGroup = "BATCH"
	QueueGroupSeeds    QueueSettingGroup = "SEEDS"
	QueueGroupKeywords QueueSettingGroup = "KEYWORDS"
	QueueGroupFailures QueueSettingGroup = "FAILURES"
	QueueGroupPace     QueueSettingGroup = "PACE"
)

// QueueSettingField describes one setting an admin can change.
type QueueSettingField struct {
	Key      string
	Group    QueueSettingGroup
	Unit     QueueUnit
	Min, Max float64
	// sources lists where the setting has an effect; empty means every source the queue crawls.
	sources []Source
	// target returns a pointer to the field: *int, *float64 or *time.Duration.
	target func(*QueueSettings) any
}

// appliesTo reports whether the setting has an effect on a source.
func (f QueueSettingField) appliesTo(source Source) bool {
	return len(f.sources) == 0 || slices.Contains(f.sources, source)
}

// Value reads the setting in its unit.
func (f QueueSettingField) Value(settings QueueSettings) float64 {
	switch target := f.target(&settings).(type) {
	case *int:
		return float64(*target)
	case *float64:
		return *target
	case *time.Duration:
		return float64(*target) / float64(f.Unit.duration())
	default:
		panic(fmt.Sprintf("queue setting %s has unsupported type %T", f.Key, target))
	}
}

// set checks and writes the setting in its unit; a refused value leaves the settings unchanged.
func (f QueueSettingField) set(settings *QueueSettings, value float64) error {
	if math.IsNaN(value) || value < f.Min || value > f.Max {
		return NewValidationError("values."+f.Key, fmt.Sprintf("must be between %g and %g", f.Min, f.Max))
	}
	if f.Unit == QueueUnitCount && value != math.Trunc(value) {
		return NewValidationError("values."+f.Key, "must be a whole number")
	}
	switch target := f.target(settings).(type) {
	case *int:
		*target = int(value)
	case *float64:
		*target = value
	case *time.Duration:
		*target = time.Duration(value * float64(f.Unit.duration())).Round(time.Millisecond)
	default:
		panic(fmt.Sprintf("queue setting %s has unsupported type %T", f.Key, target))
	}
	return nil
}

// queueSettingFields lists every setting in display order.
var queueSettingFields = func() []QueueSettingField {
	facebook, tiktok, youtube := []Source{SourceFacebook}, []Source{SourceTikTok}, []Source{SourceYouTube}
	others := []Source{SourceFacebook, SourceThreads, SourceTikTok}
	return []QueueSettingField{
		{"batch_size", QueueGroupBatch, QueueUnitCount, 1, 100, nil, func(s *QueueSettings) any { return &s.BatchSize }},
		{"batch_wait_minutes", QueueGroupBatch, QueueUnitMinutes, 1, 1440, nil, func(s *QueueSettings) any { return &s.BatchWait }},
		{"keywords_per_batch", QueueGroupBatch, QueueUnitCount, 0, 100, nil, func(s *QueueSettings) any { return &s.KeywordsPerBatch }},
		{"targets_per_day", QueueGroupBatch, QueueUnitCount, 0, 20000, nil, func(s *QueueSettings) any { return &s.TargetsPerDay }},

		{"visible_share", QueueGroupSeeds, QueueUnitNumber, 0.1, 1, facebook, func(s *QueueSettings) any { return &s.VisibleShare }},
		{"visible_min_interval_hours", QueueGroupSeeds, QueueUnitHours, 1, 720, facebook, func(s *QueueSettings) any { return &s.VisibleMinInterval }},
		{"visible_max_interval_hours", QueueGroupSeeds, QueueUnitHours, 1, 720, facebook, func(s *QueueSettings) any { return &s.VisibleMaxInterval }},
		{"busy_interval_hours", QueueGroupSeeds, QueueUnitHours, 1, 720, nil, func(s *QueueSettings) any { return &s.BusyInterval }},
		{"active_interval_hours", QueueGroupSeeds, QueueUnitHours, 1, 720, nil, func(s *QueueSettings) any { return &s.ActiveInterval }},
		{"normal_interval_hours", QueueGroupSeeds, QueueUnitHours, 1, 720, nil, func(s *QueueSettings) any { return &s.NormalInterval }},
		{"slow_interval_hours", QueueGroupSeeds, QueueUnitHours, 1, 720, nil, func(s *QueueSettings) any { return &s.SlowInterval }},
		{"slowest_interval_hours", QueueGroupSeeds, QueueUnitHours, 1, 720, nil, func(s *QueueSettings) any { return &s.SlowestInterval }},
		{"busy_posts_per_day", QueueGroupSeeds, QueueUnitNumber, 0.1, 10000, nil, func(s *QueueSettings) any { return &s.BusyPostsPerDay }},
		{"active_posts_per_day", QueueGroupSeeds, QueueUnitNumber, 0.1, 10000, nil, func(s *QueueSettings) any { return &s.ActivePostsPerDay }},
		{"quiet_after_days", QueueGroupSeeds, QueueUnitDays, 1, 365, nil, func(s *QueueSettings) any { return &s.QuietAfter }},
		{"silent_after_days", QueueGroupSeeds, QueueUnitDays, 1, 365, nil, func(s *QueueSettings) any { return &s.SilentAfter }},
		{"dormant_after_days", QueueGroupSeeds, QueueUnitDays, 1, 365, nil, func(s *QueueSettings) any { return &s.DormantAfter }},
		{"rate_weight", QueueGroupSeeds, QueueUnitNumber, 0.01, 1, nil, func(s *QueueSettings) any { return &s.RateWeight }},
		{"seed_spread_hours", QueueGroupSeeds, QueueUnitHours, 1, 720, nil, func(s *QueueSettings) any { return &s.SeedSpread }},

		{"keyword_interval_hours", QueueGroupKeywords, QueueUnitHours, 1, 720, others, func(s *QueueSettings) any { return &s.KeywordInterval }},
		{"searches_per_day", QueueGroupKeywords, QueueUnitCount, 0, 100000, youtube, func(s *QueueSettings) any { return &s.SearchesPerDay }},
		{"videos_per_search", QueueGroupKeywords, QueueUnitNumber, 1, 50, youtube, func(s *QueueSettings) any { return &s.VideosPerSearch }},
		{"search_window_days", QueueGroupKeywords, QueueUnitDays, 1, 365, youtube, func(s *QueueSettings) any { return &s.SearchWindow }},
		{"keyword_new_hours", QueueGroupKeywords, QueueUnitHours, 0, 8760, nil, func(s *QueueSettings) any { return &s.KeywordNewFor }},
		{"keyword_hot_hours", QueueGroupKeywords, QueueUnitHours, 0, 8760, nil, func(s *QueueSettings) any { return &s.KeywordHotFor }},

		{"error_pause_minutes", QueueGroupFailures, QueueUnitMinutes, 1, 10080, nil, func(s *QueueSettings) any { return &s.ErrorPause }},
		{"blocked_pause_minutes", QueueGroupFailures, QueueUnitMinutes, 1, 10080, nil, func(s *QueueSettings) any { return &s.BlockedPause }},
		{"max_blocked_runs", QueueGroupFailures, QueueUnitCount, 0, 100, nil, func(s *QueueSettings) any { return &s.MaxBlockedRuns }},
		{"failed_retry_minutes", QueueGroupFailures, QueueUnitMinutes, 1, 10080, nil, func(s *QueueSettings) any { return &s.FailedRetry }},
		{"lost_retry_minutes", QueueGroupFailures, QueueUnitMinutes, 1, 10080, nil, func(s *QueueSettings) any { return &s.LostRetry }},
		{"slow_after_failures", QueueGroupFailures, QueueUnitCount, 1, 100, nil, func(s *QueueSettings) any { return &s.SlowAfterFailures }},
		{"cancel_delay_minutes", QueueGroupFailures, QueueUnitMinutes, 1, 10080, nil, func(s *QueueSettings) any { return &s.CancelDelay }},

		{"pace_block_factor", QueueGroupPace, QueueUnitNumber, 1, 10, facebook, func(s *QueueSettings) any { return &s.PaceBlockFactor }},
		{"pace_max", QueueGroupPace, QueueUnitNumber, 1, 50, facebook, func(s *QueueSettings) any { return &s.PaceMax }},
		{"pace_recovery", QueueGroupPace, QueueUnitNumber, 0.1, 1, facebook, func(s *QueueSettings) any { return &s.PaceRecovery }},
		{"delay_start_seconds", QueueGroupPace, QueueUnitSeconds, 1, 600, tiktok, func(s *QueueSettings) any { return &s.DelayStart }},
		{"delay_min_seconds", QueueGroupPace, QueueUnitSeconds, 1, 600, tiktok, func(s *QueueSettings) any { return &s.DelayMin }},
		{"delay_max_seconds", QueueGroupPace, QueueUnitSeconds, 1, 600, tiktok, func(s *QueueSettings) any { return &s.DelayMax }},
		{"delay_block_factor", QueueGroupPace, QueueUnitNumber, 1, 10, tiktok, func(s *QueueSettings) any { return &s.DelayBlockFactor }},
		{"delay_recovery", QueueGroupPace, QueueUnitNumber, 0.1, 1, tiktok, func(s *QueueSettings) any { return &s.DelayRecovery }},
		{"delay_spread", QueueGroupPace, QueueUnitNumber, 0, 0.9, tiktok, func(s *QueueSettings) any { return &s.DelaySpread }},
	}
}()

// QueueSettingFields returns the settings that have an effect on a source, in display order.
func QueueSettingFields(source Source) []QueueSettingField {
	return slices.DeleteFunc(slices.Clone(queueSettingFields), func(field QueueSettingField) bool { return !field.appliesTo(source) })
}

// DefaultQueueSettings returns the settings a source uses until an admin changes them.
func DefaultQueueSettings(source Source) QueueSettings {
	const day = 24 * time.Hour
	settings := QueueSettings{
		BatchSize: 25, BatchWait: 15 * time.Minute, KeywordsPerBatch: 5,
		BusyInterval: 6 * time.Hour, ActiveInterval: 12 * time.Hour, NormalInterval: day, SlowInterval: 2 * day, SlowestInterval: 3 * day,
		BusyPostsPerDay: 40, ActivePostsPerDay: 20, QuietAfter: 3 * day, SilentAfter: 7 * day, DormantAfter: 14 * day,
		RateWeight: 0.3, SeedSpread: day, VisibleShare: 0.6, VisibleMinInterval: 2 * time.Hour, VisibleMaxInterval: 2 * day,
		KeywordInterval: 6 * time.Hour, KeywordNewFor: 3 * day, KeywordHotFor: 2 * day,
		SearchesPerDay: 90, VideosPerSearch: 15, SearchWindow: 7 * day,
		CancelDelay: 15 * time.Minute, LostRetry: 15 * time.Minute, FailedRetry: 15 * time.Minute, SlowAfterFailures: 3,
		ErrorPause: 5 * time.Minute, BlockedPause: 5 * time.Minute, MaxBlockedRuns: 0,
		PaceBlockFactor: 1, PaceMax: 1, PaceRecovery: 0.9,
		DelayStart: 20 * time.Second, DelayMin: 20 * time.Second, DelayMax: 30 * time.Second,
		DelayBlockFactor: 1.5, DelayRecovery: 0.95, DelaySpread: 0.3,
	}
	if source == SourceFacebook || source == SourceYouTube {
		// Facebook judges one IP and YouTube one daily quota, so both get a little longer to recover.
		settings.BlockedPause = 15 * time.Minute
	}
	return settings
}

// With returns the settings of a source with the given values, keyed by setting and in its unit.
//
// Returns a ValidationError naming the first unknown, out-of-range or contradicting value.
func (s QueueSettings) With(source Source, values map[string]float64) (QueueSettings, error) {
	fields := QueueSettingFields(source)
	for _, key := range slices.Sorted(maps.Keys(values)) {
		index := slices.IndexFunc(fields, func(field QueueSettingField) bool { return field.Key == key })
		if index < 0 {
			return s, NewValidationError("values."+key, "is not a queue setting of this source")
		}
		changed := s
		if err := fields[index].set(&changed, values[key]); err != nil {
			return s, err
		}
		s = changed
	}
	return s, s.check()
}

// Known returns the stored values without the settings this version does not have. A release that retires a
// setting must not make the values saved next to it unusable.
func (s StoredQueueSettings) Known() map[string]float64 {
	fields := QueueSettingFields(s.Source)
	known := maps.Clone(s.Values)
	maps.DeleteFunc(known, func(key string, _ float64) bool {
		return !slices.ContainsFunc(fields, func(field QueueSettingField) bool { return field.Key == key })
	})
	return known
}

// check rejects settings that are valid alone but contradict each other.
func (s QueueSettings) check() error {
	for _, rule := range []struct {
		broken       bool
		key, message string
	}{
		{s.KeywordsPerBatch > s.BatchSize, "keywords_per_batch", "must not exceed batch_size"},
		{s.BusyInterval > s.ActiveInterval, "busy_interval_hours", "must not exceed active_interval_hours"},
		{s.ActiveInterval > s.NormalInterval, "active_interval_hours", "must not exceed normal_interval_hours"},
		{s.NormalInterval > s.SlowInterval, "normal_interval_hours", "must not exceed slow_interval_hours"},
		{s.SlowInterval > s.SlowestInterval, "slow_interval_hours", "must not exceed slowest_interval_hours"},
		{s.VisibleMinInterval > s.VisibleMaxInterval, "visible_min_interval_hours", "must not exceed visible_max_interval_hours"},
		{s.ActivePostsPerDay > s.BusyPostsPerDay, "active_posts_per_day", "must not exceed busy_posts_per_day"},
		{s.QuietAfter > s.SilentAfter, "quiet_after_days", "must not exceed silent_after_days"},
		{s.DelayMin > s.DelayMax, "delay_min_seconds", "must not exceed delay_max_seconds"},
		{s.DelayStart < s.DelayMin || s.DelayStart > s.DelayMax, "delay_start_seconds", "must lie between delay_min_seconds and delay_max_seconds"},
	} {
		if rule.broken {
			return NewValidationError("values."+rule.key, rule.message)
		}
	}
	return nil
}

// StoredQueueSettings holds only the values an admin changed; everything else follows the defaults.
type StoredQueueSettings struct {
	Source Source             `bson:"_id"`
	Values map[string]float64 `bson:"values"`
	// Revision is zero until the first save.
	Revision  int64      `bson:"revision"`
	UpdatedAt *time.Time `bson:"updated_at,omitempty"`
}

// QueueSettingsView is what an admin sees: the defaults, the values in use and the stored revision.
type QueueSettingsView struct {
	Source            Source
	Defaults, Current QueueSettings
	Revision          int64
	UpdatedAt         *time.Time
}
