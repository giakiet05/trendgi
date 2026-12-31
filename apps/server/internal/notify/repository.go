package notify

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

const (
	settingsDocID          = "current"
	pipelineRunsCollection = "pipeline_runs"
	topicsCollection       = "topics"
	trendsCollection       = "trends"
	keywordsCollection     = "scraper_keywords"
	proposalsCollection    = "keyword_proposals"
	scraperRunsCollection  = "scraper_runs"
	backupRunsCollection   = "backup_runs"
	digestTopTrendsLimit   = 5
)

// SettingsStore persists the single notification_settings document.
type SettingsStore interface {
	GetSettings(ctx context.Context) (Settings, error)
	UpdateSettings(ctx context.Context, expectedRevision int64, update SettingsUpdate, updatedAt time.Time) (Settings, error)
	RecordDelivery(ctx context.Context, sentAt *time.Time, errText *string, errAt *time.Time) error
	RecordDigestSlot(ctx context.Context, slot time.Time) error
	RecordNotifiedTrends(ctx context.Context, trends map[string]string) error
}

// SummaryReader performs read-only queries across operational collections for digests and alerts.
type SummaryReader interface {
	BuildDigest(ctx context.Context, now time.Time) (DigestSummary, error)
	GetPipelineFailure(ctx context.Context, runID string) (*FailureAlert, error)
	GetScraperFailure(ctx context.Context, runID string) (*FailureAlert, error)
	GetBackupFailure(ctx context.Context, runID string) (*FailureAlert, error)
	IsLivePipelineRun(ctx context.Context, runID string) (bool, error)
	GetPipelineRunSummary(ctx context.Context, runID string) (*PipelineRunReportSummary, error)
	ListOpenTrends(ctx context.Context) ([]TrendAlert, error)
	ListCooledTrends(ctx context.Context, ids []string) ([]TrendAlert, error)
}

// Repository implements SettingsStore and SummaryReader on MongoDB.
type Repository struct {
	database           *mongo.Database
	settings           *mongo.Collection
	memoryLimitMB      int64
	memoryThresholdPct int
}

// SetReportLimits configures the processor RAM ceiling and warning threshold used for run summaries.
func (r *Repository) SetReportLimits(memoryLimitMB int64, thresholdPct int) {
	if memoryLimitMB > 0 {
		r.memoryLimitMB = memoryLimitMB
	}
	if thresholdPct > 0 && thresholdPct <= 100 {
		r.memoryThresholdPct = thresholdPct
	}
}

var (
	_ SettingsStore = (*Repository)(nil)
	_ SummaryReader = (*Repository)(nil)
)

// NewRepository binds the notification repository to a MongoDB database without I/O.
func NewRepository(database *mongo.Database) (*Repository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &Repository{
		database: database,
		settings: database.Collection(SettingsCollection),
	}, nil
}

type storedSettings struct {
	ID                 string            `bson:"_id"`
	EmailEnabled       bool              `bson:"email_enabled"`
	EmailRecipients    []string          `bson:"email_recipients"`
	TelegramEnabled    bool              `bson:"telegram_enabled"`
	TelegramChatIDs    []string          `bson:"telegram_chat_ids"`
	OnAutoApprove      bool              `bson:"on_auto_approve"`
	OnAlerts           bool              `bson:"on_alerts"`
	OnNewTrend         bool              `bson:"on_new_trend"`
	OnRunSummary       *bool             `bson:"on_run_summary,omitempty"`
	OnHighMemory       *bool             `bson:"on_high_memory,omitempty"`
	Digest             DigestSchedule    `bson:"digest"`
	LastDigestSlot     *time.Time        `bson:"last_digest_slot,omitempty"`
	LastNotifiedTrends map[string]string `bson:"last_notified_trends,omitempty"`
	LastSentAt         *time.Time        `bson:"last_sent_at,omitempty"`
	LastError          *string           `bson:"last_error,omitempty"`
	LastErrorAt        *time.Time        `bson:"last_error_at,omitempty"`
	Revision           int64             `bson:"revision"`
	UpdatedAt          time.Time         `bson:"updated_at"`
}

// GetSettings loads the stored settings document or returns DefaultSettings when absent.
func (r *Repository) GetSettings(ctx context.Context) (Settings, error) {
	var doc storedSettings
	err := r.settings.FindOne(ctx, bson.M{"_id": settingsDocID}).Decode(&doc)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return DefaultSettings(), nil
	}
	if err != nil {
		return Settings{}, classifyMongoError(ctx, "read notification settings", err)
	}
	return doc.toModel(), nil
}

// UpdateSettings updates editable settings using compare-and-swap on revision.
func (r *Repository) UpdateSettings(ctx context.Context, expectedRevision int64, update SettingsUpdate, updatedAt time.Time) (Settings, error) {
	updatedAt = updatedAt.UTC()
	if expectedRevision == 0 {
		onRunSummary := update.OnRunSummary
		onHighMemory := update.OnHighMemory
		doc := storedSettings{
			ID:                 settingsDocID,
			EmailEnabled:       update.EmailEnabled,
			EmailRecipients:    nonNilStrings(update.EmailRecipients),
			TelegramEnabled:    update.TelegramEnabled,
			TelegramChatIDs:    nonNilStrings(update.TelegramChatIDs),
			OnAutoApprove:      update.OnAutoApprove,
			OnAlerts:           update.OnAlerts,
			OnNewTrend:         update.OnNewTrend,
			OnRunSummary:       &onRunSummary,
			OnHighMemory:       &onHighMemory,
			Digest:             update.Digest,
			LastNotifiedTrends: map[string]string{},
			Revision:           1,
			UpdatedAt:          updatedAt,
		}
		_, err := r.settings.InsertOne(ctx, doc)
		if err == nil {
			return doc.toModel(), nil
		}
		if mongo.IsDuplicateKeyError(err) {
			// A background delivery may have seeded the document at revision 0; fall through to CAS update on revision 0.
			return r.casUpdateSettings(ctx, 0, update, updatedAt)
		}
		return Settings{}, classifyMongoError(ctx, "insert notification settings", err)
	}
	return r.casUpdateSettings(ctx, expectedRevision, update, updatedAt)
}

// casUpdateSettings performs an atomic revision-checked update on notification_settings.
func (r *Repository) casUpdateSettings(ctx context.Context, expectedRevision int64, update SettingsUpdate, updatedAt time.Time) (Settings, error) {
	var updated storedSettings
	opts := options.FindOneAndUpdate().SetReturnDocument(options.After)
	err := r.settings.FindOneAndUpdate(ctx, bson.M{
		"_id":      settingsDocID,
		"revision": expectedRevision,
	}, bson.M{
		"$set": bson.M{
			"email_enabled":     update.EmailEnabled,
			"email_recipients":  nonNilStrings(update.EmailRecipients),
			"telegram_enabled":  update.TelegramEnabled,
			"telegram_chat_ids": nonNilStrings(update.TelegramChatIDs),
			"on_auto_approve":   update.OnAutoApprove,
			"on_alerts":         update.OnAlerts,
			"on_new_trend":      update.OnNewTrend,
			"on_run_summary":    update.OnRunSummary,
			"on_high_memory":    update.OnHighMemory,
			"digest":            update.Digest,
			"updated_at":        updatedAt,
		},
		"$inc": bson.M{"revision": int64(1)},
	}, opts).Decode(&updated)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return Settings{}, ErrRevisionConflict
	}
	if err != nil {
		return Settings{}, classifyMongoError(ctx, "update notification settings", err)
	}
	return updated.toModel(), nil
}

// RecordDelivery stores the latest delivery timestamp and clears or records the latest error.
func (r *Repository) RecordDelivery(ctx context.Context, sentAt *time.Time, errText *string, errAt *time.Time) error {
	setFields := bson.M{}
	unsetFields := bson.M{}
	if sentAt != nil {
		t := sentAt.UTC()
		setFields["last_sent_at"] = t
	}
	if errText != nil && strings.TrimSpace(*errText) != "" {
		msg := strings.TrimSpace(*errText)
		setFields["last_error"] = msg
		if errAt != nil {
			setFields["last_error_at"] = errAt.UTC()
		}
	} else if sentAt != nil {
		unsetFields["last_error"] = ""
		unsetFields["last_error_at"] = ""
	}
	if len(setFields) == 0 && len(unsetFields) == 0 {
		return nil
	}
	update := bson.M{"$setOnInsert": defaultInsertFields()}
	if len(setFields) > 0 {
		update["$set"] = setFields
	}
	if len(unsetFields) > 0 {
		update["$unset"] = unsetFields
	}
	_, err := r.settings.UpdateOne(ctx, bson.M{"_id": settingsDocID}, update, options.UpdateOne().SetUpsert(true))
	if err != nil {
		return classifyMongoError(ctx, "record notification delivery", err)
	}
	return nil
}

// RecordDigestSlot persists the last scheduled digest slot processed.
func (r *Repository) RecordDigestSlot(ctx context.Context, slot time.Time) error {
	_, err := r.settings.UpdateOne(ctx, bson.M{"_id": settingsDocID}, bson.M{
		"$set":         bson.M{"last_digest_slot": slot.UTC()},
		"$setOnInsert": defaultInsertFields("last_digest_slot"),
	}, options.UpdateOne().SetUpsert(true))
	if err != nil {
		return classifyMongoError(ctx, "record digest slot", err)
	}
	return nil
}

// RecordNotifiedTrends persists the map of live trend IDs already notified to prevent duplicates.
func (r *Repository) RecordNotifiedTrends(ctx context.Context, trends map[string]string) error {
	if trends == nil {
		trends = map[string]string{}
	}
	_, err := r.settings.UpdateOne(ctx, bson.M{"_id": settingsDocID}, bson.M{
		"$set":         bson.M{"last_notified_trends": trends},
		"$setOnInsert": defaultInsertFields("last_notified_trends"),
	}, options.UpdateOne().SetUpsert(true))
	if err != nil {
		return classifyMongoError(ctx, "record notified trends", err)
	}
	return nil
}

// BuildDigest aggregates operational status from MongoDB for the scheduled digest.
func (r *Repository) BuildDigest(ctx context.Context, now time.Time) (DigestSummary, error) {
	now = now.UTC()
	since24h := now.Add(-24 * time.Hour)
	summary := DigestSummary{
		GeneratedAt: now,
		Scrapers:    []DigestScraperActivity{},
		TopTrends:   []DigestTopicTrend{},
	}

	// 1. Scrapers: 24h vs previous 24h posts and per-source run/health summary.
	posts24h, postsPrev24h, scrapers, err := r.scraperDigest(ctx, now)
	if err != nil {
		return DigestSummary{}, err
	}
	summary.PostsLast24h = posts24h
	summary.PostsPrev24h = postsPrev24h
	summary.Scrapers = scrapers

	// 2. Latest live pipeline run.
	var latestRun struct {
		ID          string     `bson:"_id"`
		Status      string     `bson:"status"`
		RequestedAt time.Time  `bson:"requested_at"`
		StartedAt   *time.Time `bson:"started_at"`
		FinishedAt  *time.Time `bson:"finished_at"`
	}
	err = r.database.Collection(pipelineRunsCollection).FindOne(
		ctx,
		bson.M{"namespace": nil},
		options.FindOne().SetSort(bson.D{{Key: "requested_at", Value: -1}}),
	).Decode(&latestRun)
	if err != nil && !errors.Is(err, mongo.ErrNoDocuments) {
		return DigestSummary{}, classifyMongoError(ctx, "read latest pipeline run", err)
	}
	if err == nil {
		summary.LatestRunID = latestRun.ID
		summary.LatestRunStatus = latestRun.Status
		at := latestRun.RequestedAt.UTC()
		if latestRun.FinishedAt != nil {
			at = latestRun.FinishedAt.UTC()
		} else if latestRun.StartedAt != nil {
			at = latestRun.StartedAt.UTC()
		}
		summary.LatestRunAt = &at
	}

	// 3. Active live topics.
	activeTopics, err := r.database.Collection(topicsCollection).CountDocuments(ctx, bson.M{
		"namespace":        nil,
		"hidden":           nil,
		"lifecycle_status": bson.M{"$ne": "ARCHIVED"},
	})
	if err != nil {
		return DigestSummary{}, classifyMongoError(ctx, "count active topics", err)
	}
	summary.ActiveTopics = activeTopics

	// 4. Live open trends and top 5.
	open, err := r.ListOpenTrends(ctx)
	if err != nil {
		return DigestSummary{}, err
	}
	summary.OpenTrends = int64(len(open))
	for _, trend := range open {
		switch trend.Status {
		case "EMERGING":
			summary.EmergingTrends++
		case "RISING":
			summary.RisingTrends++
		default:
			summary.FallingTrends++
		}
		if len(summary.TopTrends) < digestTopTrendsLimit {
			summary.TopTrends = append(summary.TopTrends, DigestTopicTrend{ID: trend.ID, Title: trend.Title, Status: trend.Status, Posts24h: trend.Posts24h})
		}
	}

	// 5. Keywords & pending live proposals.
	kwColl := r.database.Collection(keywordsCollection)
	if summary.ActiveKeywords, err = kwColl.CountDocuments(ctx, bson.M{"is_active": true}); err != nil {
		return DigestSummary{}, classifyMongoError(ctx, "count active keywords", err)
	}
	if summary.ActivatedKeywords24h, err = kwColl.CountDocuments(ctx, bson.M{"activated_at": bson.M{"$gte": since24h}}); err != nil {
		return DigestSummary{}, classifyMongoError(ctx, "count activated keywords", err)
	}
	if summary.ArchivedKeywords24h, err = kwColl.CountDocuments(ctx, bson.M{"archived_at": bson.M{"$gte": since24h}}); err != nil {
		return DigestSummary{}, classifyMongoError(ctx, "count archived keywords", err)
	}
	if summary.PendingProposals, err = r.database.Collection(proposalsCollection).CountDocuments(ctx, bson.M{
		"namespace": nil,
		"status":    "PENDING",
	}); err != nil {
		return DigestSummary{}, classifyMongoError(ctx, "count pending proposals", err)
	}

	// 6. Latest backup run (optional).
	var latestBackup struct {
		Status     string     `bson:"status"`
		CreatedAt  time.Time  `bson:"created_at"`
		FinishedAt *time.Time `bson:"finished_at"`
		UpdatedAt  time.Time  `bson:"updated_at"`
	}
	err = r.database.Collection(backupRunsCollection).FindOne(
		ctx,
		bson.M{},
		options.FindOne().SetSort(bson.D{{Key: "created_at", Value: -1}, {Key: "updated_at", Value: -1}}),
	).Decode(&latestBackup)
	if err != nil && !errors.Is(err, mongo.ErrNoDocuments) {
		return DigestSummary{}, classifyMongoError(ctx, "read latest backup run", err)
	}
	if err == nil {
		summary.LatestBackupStatus = latestBackup.Status
		at := latestBackup.UpdatedAt.UTC()
		if latestBackup.FinishedAt != nil {
			at = latestBackup.FinishedAt.UTC()
		} else if !latestBackup.CreatedAt.IsZero() {
			at = latestBackup.CreatedAt.UTC()
		}
		summary.LatestBackupAt = &at
	}

	return summary, nil
}

// scraperDigest aggregates 48h scraper activity (posts 24h vs previous 24h) and latest health per known source.
func (r *Repository) scraperDigest(ctx context.Context, now time.Time) (int64, int64, []DigestScraperActivity, error) {
	since24h := now.Add(-24 * time.Hour)
	since48h := now.Add(-48 * time.Hour)

	bySource := map[string]*DigestScraperActivity{}
	ensure := func(src string) *DigestScraperActivity {
		key := strings.ToLower(strings.TrimSpace(src))
		if key == "" {
			return nil
		}
		if existing, ok := bySource[key]; ok {
			return existing
		}
		entry := &DigestScraperActivity{Source: key}
		bySource[key] = entry
		return entry
	}

	// Latest run per source across history (also populates the set of active sources).
	latestPipeline := mongo.Pipeline{
		{{Key: "$sort", Value: bson.D{{Key: "requested_at", Value: -1}}}},
		{{Key: "$group", Value: bson.M{
			"_id":           "$source",
			"status":        bson.M{"$first": "$status"},
			"health_status": bson.M{"$first": "$health_status"},
			"error":         bson.M{"$first": "$error"},
		}}},
	}
	latestCursor, err := r.database.Collection(scraperRunsCollection).Aggregate(ctx, latestPipeline)
	if err != nil {
		return 0, 0, nil, classifyMongoError(ctx, "aggregate scraper latest status", err)
	}
	var latestRows []struct {
		Source string  `bson:"_id"`
		Status string  `bson:"status"`
		Health *string `bson:"health_status"`
		Error  *struct {
			Code    string `bson:"code"`
			Message string `bson:"message"`
		} `bson:"error"`
	}
	if err := latestCursor.All(ctx, &latestRows); err != nil {
		return 0, 0, nil, classifyMongoError(ctx, "decode scraper latest status", err)
	}
	for _, row := range latestRows {
		entry := ensure(row.Source)
		if entry == nil {
			continue
		}
		entry.LatestStatus = row.Status
		if row.Health != nil {
			entry.LatestHealth = *row.Health
		}
		if row.Error != nil {
			msg := strings.TrimSpace(row.Error.Message)
			if msg == "" {
				msg = row.Error.Code
			}
			entry.Message = msg
		}
	}

	// Runs in the last 48h to count posts and runs per 24h window.
	recentCursor, err := r.database.Collection(scraperRunsCollection).Find(
		ctx,
		bson.M{"requested_at": bson.M{"$gte": since48h}},
	)
	if err != nil {
		return 0, 0, nil, classifyMongoError(ctx, "list recent scraper runs", err)
	}
	var recentRows []struct {
		Source      string     `bson:"source"`
		Status      string     `bson:"status"`
		RequestedAt time.Time  `bson:"requested_at"`
		StartedAt   *time.Time `bson:"started_at"`
		Counts      struct {
			ItemsPublished int64 `bson:"items_published"`
		} `bson:"counts"`
	}
	if err := recentCursor.All(ctx, &recentRows); err != nil {
		return 0, 0, nil, classifyMongoError(ctx, "decode recent scraper runs", err)
	}
	var posts24h, postsPrev24h int64
	for _, row := range recentRows {
		refTime := row.RequestedAt
		if row.StartedAt != nil {
			refTime = *row.StartedAt
		}
		if !refTime.Before(since24h) {
			posts24h += row.Counts.ItemsPublished
			if entry := ensure(row.Source); entry != nil {
				entry.Posts24h += row.Counts.ItemsPublished
				entry.Runs24h++
				if row.Status == "FAILED" || row.Status == "UNKNOWN" {
					entry.FailedRuns24h++
				}
			}
		} else if !refTime.Before(since48h) {
			postsPrev24h += row.Counts.ItemsPublished
		}
	}

	out := make([]DigestScraperActivity, 0, len(bySource))
	for _, entry := range bySource {
		out = append(out, *entry)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Source < out[j].Source })
	return posts24h, postsPrev24h, out, nil
}

// GetPipelineFailure returns alert details for a live failed/unknown pipeline run, or nil if ignored.
func (r *Repository) GetPipelineFailure(ctx context.Context, runID string) (*FailureAlert, error) {
	var doc struct {
		ID         string     `bson:"_id"`
		Namespace  *string    `bson:"namespace"`
		Status     string     `bson:"status"`
		FinishedAt *time.Time `bson:"finished_at"`
		UpdatedAt  time.Time  `bson:"updated_at"`
		Error      *struct {
			Code    string `bson:"code"`
			Message string `bson:"message"`
		} `bson:"error"`
		Steps []struct {
			Name   string `bson:"name"`
			Status string `bson:"status"`
		} `bson:"steps"`
	}
	err := r.database.Collection(pipelineRunsCollection).FindOne(ctx, bson.M{"_id": runID}).Decode(&doc)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return nil, nil
	}
	if err != nil {
		return nil, classifyMongoError(ctx, "read failed pipeline run", err)
	}
	// Backtest runs carry a non-nil namespace and must not page operators.
	if doc.Namespace != nil && *doc.Namespace != "" {
		return nil, nil
	}
	if doc.Status != "FAILED" && doc.Status != "UNKNOWN" {
		return nil, nil
	}
	alert := &FailureAlert{
		Kind:       "pipeline",
		RunID:      doc.ID,
		Status:     doc.Status,
		OccurredAt: doc.UpdatedAt.UTC(),
	}
	if doc.FinishedAt != nil {
		alert.OccurredAt = doc.FinishedAt.UTC()
	}
	for _, step := range doc.Steps {
		if step.Status == "FAILED" || step.Status == "UNKNOWN" {
			alert.FailedStep = step.Name
			break
		}
	}
	if doc.Error != nil {
		alert.ErrorCode = doc.Error.Code
		alert.Message = doc.Error.Message
	}
	return alert, nil
}

// GetPipelineRunSummary loads a pipeline run and computes its summary report for notifications.
func (r *Repository) GetPipelineRunSummary(ctx context.Context, runID string) (*PipelineRunReportSummary, error) {
	var run model.PipelineRun
	err := r.database.Collection(pipelineRunsCollection).FindOne(ctx, bson.M{"_id": runID}).Decode(&run)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return nil, nil
	}
	if err != nil {
		return nil, classifyMongoError(ctx, "read pipeline run summary", err)
	}
	report := model.BuildRunReport(run, r.memoryLimitMB, r.memoryThresholdPct)
	return &PipelineRunReportSummary{
		RunID:                       run.ID,
		Kind:                        string(run.Kind),
		Trigger:                     run.Trigger,
		Status:                      string(run.Status),
		StartedAt:                   utcPtr(run.StartedAt),
		FinishedAt:                  utcPtr(run.FinishedAt),
		Verdict:                     report.Verdict,
		Warnings:                    report.Warnings,
		DurationMs:                  report.DurationMs,
		PeakRSSMB:                   report.PeakRSSMB,
		PeakRSSStep:                 report.PeakRSSStep,
		MemoryLimitMB:               report.MemoryLimitMB,
		MemoryThresholdPercent:      report.MemoryThresholdPercent,
		RecordsSealed:               report.RecordsSealed,
		TopicsCreated:               report.TopicsCreated,
		TopicsAnalyzed:              report.TopicsAnalyzed,
		TopicsReused:                report.TopicsReused,
		TopicsIncomplete:            report.TopicsIncomplete,
		TopicsFailed:                report.TopicsFailed,
		PostPicksFailed:             report.PostPicksFailed,
		ReviewsFailed:               report.ReviewsFailed,
		FacetCallsFailed:            report.FacetCallsFailed,
		FacetsCreated:               report.FacetsCreated,
		FacetSummariesWritten:       report.FacetSummariesWritten,
		TrendsOpened:                report.TrendsOpened,
		TrendsUpdated:               report.TrendsUpdated,
		LLMInputTokens:              report.LLMInputTokens,
		LLMOutputTokens:             report.LLMOutputTokens,
		LLMCacheHits:                report.LLMCacheHits,
		LLMUnexpectedReasoningCalls: report.LLMUnexpectedReasoningCalls,
		TopicEffort:                 report.TopicEffort,
		ErrorCode:                   report.ErrorCode,
		ErrorMessage:                report.ErrorMessage,
	}, nil
}

// GetScraperFailure returns alert details for a failed/unhealthy/auth-required scraper run, or nil if healthy.
func (r *Repository) GetScraperFailure(ctx context.Context, runID string) (*FailureAlert, error) {
	var doc struct {
		ID         string     `bson:"_id"`
		Source     string     `bson:"source"`
		Status     string     `bson:"status"`
		Health     *string    `bson:"health_status"`
		FinishedAt *time.Time `bson:"finished_at"`
		UpdatedAt  time.Time  `bson:"updated_at"`
		Error      *struct {
			Code    string `bson:"code"`
			Message string `bson:"message"`
		} `bson:"error"`
	}
	err := r.database.Collection(scraperRunsCollection).FindOne(ctx, bson.M{"_id": runID}).Decode(&doc)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return nil, nil
	}
	if err != nil {
		return nil, classifyMongoError(ctx, "read scraper run", err)
	}
	health := ""
	if doc.Health != nil {
		health = *doc.Health
	}
	badStatus := doc.Status == "FAILED" || doc.Status == "UNKNOWN"
	badHealth := health == "AUTH_REQUIRED" || health == "UNHEALTHY"
	if !badStatus && !badHealth {
		return nil, nil
	}
	statusLabel := doc.Status
	if badHealth && !badStatus {
		statusLabel = health
	}
	alert := &FailureAlert{
		Kind:       "scraper",
		RunID:      doc.ID,
		Source:     doc.Source,
		Status:     statusLabel,
		OccurredAt: doc.UpdatedAt.UTC(),
	}
	if doc.FinishedAt != nil {
		alert.OccurredAt = doc.FinishedAt.UTC()
	}
	if doc.Error != nil {
		alert.ErrorCode = doc.Error.Code
		alert.Message = doc.Error.Message
	} else if badHealth {
		alert.Message = fmt.Sprintf("Scraper reported health status %s", health)
	}
	return alert, nil
}

// GetBackupFailure returns alert details for a failed backup or restore run, or nil otherwise.
func (r *Repository) GetBackupFailure(ctx context.Context, runID string) (*FailureAlert, error) {
	var doc struct {
		ID         string     `bson:"_id"`
		Status     string     `bson:"status"`
		Trigger    string     `bson:"trigger"`
		FinishedAt *time.Time `bson:"finished_at"`
		UpdatedAt  time.Time  `bson:"updated_at"`
		Error      *struct {
			Code    string `bson:"code"`
			Message string `bson:"message"`
		} `bson:"error"`
	}
	err := r.database.Collection(backupRunsCollection).FindOne(ctx, bson.M{"_id": runID}).Decode(&doc)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return nil, nil
	}
	if err != nil {
		return nil, classifyMongoError(ctx, "read backup run", err)
	}
	if doc.Status != "FAILED" {
		return nil, nil
	}
	alert := &FailureAlert{
		Kind:       "backup",
		RunID:      doc.ID,
		Status:     doc.Status,
		OccurredAt: doc.UpdatedAt.UTC(),
	}
	if doc.FinishedAt != nil {
		alert.OccurredAt = doc.FinishedAt.UTC()
	}
	if doc.Error != nil {
		alert.ErrorCode = doc.Error.Code
		alert.Message = doc.Error.Message
	}
	return alert, nil
}

// IsLivePipelineRun reports whether runID belongs to the live namespace (namespace == nil).
func (r *Repository) IsLivePipelineRun(ctx context.Context, runID string) (bool, error) {
	count, err := r.database.Collection(pipelineRunsCollection).CountDocuments(ctx, bson.M{
		"_id":       runID,
		"namespace": nil,
	})
	if err != nil {
		return false, classifyMongoError(ctx, "check live pipeline run", err)
	}
	return count > 0, nil
}

// ListOpenTrends returns every live trend that is still open, busiest in the last 24 hours first.
func (r *Repository) ListOpenTrends(ctx context.Context) ([]TrendAlert, error) {
	return r.trends(ctx, bson.M{"status": bson.M{"$in": bson.A{"EMERGING", "RISING", "FALLING"}}})
}

// ListCooledTrends returns those of the given live trends that ended because their topic cooled down. Trends
// closed by hand, by hiding the topic or by the data migration are left out: nobody needs a message for them.
func (r *Repository) ListCooledTrends(ctx context.Context, ids []string) ([]TrendAlert, error) {
	if len(ids) == 0 {
		return nil, nil
	}
	return r.trends(ctx, bson.M{"_id": bson.M{"$in": ids}, "status": "ENDED", "end_reason": "COOLED_DOWN"})
}

// trends reads live, undismissed trends with the name and summary of their topic.
func (r *Repository) trends(ctx context.Context, filter bson.M) ([]TrendAlert, error) {
	filter["namespace"], filter["dismissed_by"] = nil, nil
	cursor, err := r.database.Collection(trendsCollection).Aggregate(ctx, mongo.Pipeline{
		{{Key: "$match", Value: filter}},
		{{Key: "$sort", Value: bson.D{{Key: "posts_24h", Value: -1}, {Key: "_id", Value: 1}}}},
		{{Key: "$lookup", Value: bson.M{"from": topicsCollection, "localField": "topic_id", "foreignField": "_id",
			"pipeline": mongo.Pipeline{{{Key: "$project", Value: bson.M{"name": 1, "name_override": 1, "analysis.summary": 1}}}}, "as": "topic"}}},
		{{Key: "$project", Value: bson.M{"topic_id": 1, "status": 1, "posts_24h": 1, "peak_posts": 1, "topic": bson.M{"$arrayElemAt": bson.A{"$topic", 0}}}}},
	})
	if err != nil {
		return nil, classifyMongoError(ctx, "list trends", err)
	}
	var rows []struct {
		ID        string `bson:"_id"`
		TopicID   string `bson:"topic_id"`
		Status    string `bson:"status"`
		Posts24h  int64  `bson:"posts_24h"`
		PeakPosts int64  `bson:"peak_posts"`
		Topic     struct {
			Name         string  `bson:"name"`
			NameOverride *string `bson:"name_override"`
			Analysis     *struct {
				Summary *string `bson:"summary"`
			} `bson:"analysis"`
		} `bson:"topic"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, classifyMongoError(ctx, "decode trends", err)
	}
	alerts := make([]TrendAlert, 0, len(rows))
	for _, row := range rows {
		alert := TrendAlert{ID: row.ID, TopicID: row.TopicID, Title: row.Topic.Name, Status: row.Status, Posts24h: row.Posts24h, PeakPosts: row.PeakPosts}
		if row.Topic.NameOverride != nil && strings.TrimSpace(*row.Topic.NameOverride) != "" {
			alert.Title = *row.Topic.NameOverride
		}
		if row.Topic.Analysis != nil && row.Topic.Analysis.Summary != nil {
			alert.Summary = *row.Topic.Analysis.Summary
		}
		alerts = append(alerts, alert)
	}
	return alerts, nil
}

func (d storedSettings) toModel() Settings {
	defaults := DefaultSettings()
	digest := d.Digest
	if digest.AnchorTime == "" {
		digest = defaults.Digest
	}
	if digest.IntervalMinutes == 0 {
		digest.IntervalMinutes = defaults.Digest.IntervalMinutes
	}
	if digest.Timezone == "" {
		digest.Timezone = defaults.Digest.Timezone
	}
	notified := d.LastNotifiedTrends
	if notified == nil {
		notified = map[string]string{}
	}
	onRunSummary := defaults.OnRunSummary
	if d.OnRunSummary != nil {
		onRunSummary = *d.OnRunSummary
	}
	onHighMemory := defaults.OnHighMemory
	if d.OnHighMemory != nil {
		onHighMemory = *d.OnHighMemory
	}
	return Settings{
		EmailEnabled:       d.EmailEnabled,
		EmailRecipients:    nonNilStrings(d.EmailRecipients),
		TelegramEnabled:    d.TelegramEnabled,
		TelegramChatIDs:    nonNilStrings(d.TelegramChatIDs),
		OnAutoApprove:      d.OnAutoApprove,
		OnAlerts:           d.OnAlerts,
		OnNewTrend:         d.OnNewTrend,
		OnRunSummary:       onRunSummary,
		OnHighMemory:       onHighMemory,
		Digest:             digest,
		LastDigestSlot:     utcPtr(d.LastDigestSlot),
		LastNotifiedTrends: notified,
		LastSentAt:         utcPtr(d.LastSentAt),
		LastError:          d.LastError,
		LastErrorAt:        utcPtr(d.LastErrorAt),
		Revision:           d.Revision,
		UpdatedAt:          d.UpdatedAt.UTC(),
	}
}

func defaultInsertFields(exclude ...string) bson.M {
	defaults := DefaultSettings()
	fields := bson.M{
		"email_enabled":        defaults.EmailEnabled,
		"email_recipients":     defaults.EmailRecipients,
		"telegram_enabled":     defaults.TelegramEnabled,
		"telegram_chat_ids":    defaults.TelegramChatIDs,
		"on_auto_approve":      defaults.OnAutoApprove,
		"on_alerts":            defaults.OnAlerts,
		"on_new_trend":         defaults.OnNewTrend,
		"on_run_summary":       defaults.OnRunSummary,
		"on_high_memory":       defaults.OnHighMemory,
		"digest":               defaults.Digest,
		"last_notified_trends": defaults.LastNotifiedTrends,
		"revision":             int64(0),
		"updated_at":           time.Now().UTC(),
	}
	for _, key := range exclude {
		delete(fields, key)
	}
	return fields
}

func nonNilStrings(in []string) []string {
	if in == nil {
		return []string{}
	}
	out := make([]string, len(in))
	copy(out, in)
	return out
}

func utcPtr(t *time.Time) *time.Time {
	if t == nil {
		return nil
	}
	u := t.UTC()
	return &u
}

func classifyMongoError(ctx context.Context, op string, err error) error {
	if errors.Is(err, context.Canceled) && ctx.Err() != nil {
		return ctx.Err()
	}
	return fmt.Errorf("%w: %s: %v", ErrDatabaseUnavailable, op, err)
}
