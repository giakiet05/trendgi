package httpserver

// ErrorCode identifies a stable public API error.
type ErrorCode string

const (
	// ErrorCodeMalformedRequest identifies invalid request syntax or structure.
	ErrorCodeMalformedRequest ErrorCode = "MALFORMED_REQUEST"
	// ErrorCodeInvalidQueryParameter identifies an unsupported or invalid query parameter.
	ErrorCodeInvalidQueryParameter ErrorCode = "INVALID_QUERY_PARAMETER"
	// ErrorCodeAuthenticationRequired identifies a missing or invalid access token.
	ErrorCodeAuthenticationRequired ErrorCode = "AUTHENTICATION_REQUIRED"
	// ErrorCodePermissionDenied identifies an authenticated caller without permission.
	ErrorCodePermissionDenied ErrorCode = "PERMISSION_DENIED"
	// ErrorCodeScraperNotFound identifies an unsupported scraper source.
	ErrorCodeScraperNotFound ErrorCode = "SCRAPER_NOT_FOUND"
	// ErrorCodeSeedChannelNotFound identifies a missing seed channel.
	ErrorCodeSeedChannelNotFound ErrorCode = "SEED_CHANNEL_NOT_FOUND"
	// ErrorCodeKeywordNotFound identifies a missing scraper keyword.
	ErrorCodeKeywordNotFound ErrorCode = "KEYWORD_NOT_FOUND"
	// ErrorCodeScraperRunNotFound identifies a missing scraper run.
	ErrorCodeScraperRunNotFound ErrorCode = "SCRAPER_RUN_NOT_FOUND"
	// ErrorCodeDuplicateSeedChannel identifies an existing source and target-key pair.
	ErrorCodeDuplicateSeedChannel ErrorCode = "DUPLICATE_SEED_CHANNEL"
	// ErrorCodeDuplicateKeyword identifies an existing source and normalized-query pair.
	ErrorCodeDuplicateKeyword ErrorCode = "DUPLICATE_KEYWORD"
	// ErrorCodeConfigRevisionConflict identifies a stale expected config revision.
	ErrorCodeConfigRevisionConflict ErrorCode = "CONFIG_REVISION_CONFLICT"
	// ErrorCodeScraperDisabled identifies a run request for a disabled scraper.
	ErrorCodeScraperDisabled ErrorCode = "SCRAPER_DISABLED"
	// ErrorCodeNoActiveTargets identifies a run request without dispatchable targets.
	ErrorCodeNoActiveTargets ErrorCode = "NO_ACTIVE_TARGETS"
	// ErrorCodeScraperRunAlreadyActive identifies a source with an active run.
	ErrorCodeScraperRunAlreadyActive ErrorCode = "SCRAPER_RUN_ALREADY_ACTIVE"
	// ErrorCodeIdempotencyKeyReused identifies a key reused for different intent.
	ErrorCodeIdempotencyKeyReused ErrorCode = "IDEMPOTENCY_KEY_REUSED"
	// ErrorCodeSourceCapabilityUnsupported identifies an operation unsupported by a source.
	ErrorCodeSourceCapabilityUnsupported ErrorCode = "SOURCE_CAPABILITY_UNSUPPORTED"
	// ErrorCodeValidationFailed identifies a well-formed request with invalid values.
	ErrorCodeValidationFailed ErrorCode = "VALIDATION_FAILED"
	// ErrorCodeDatabaseUnavailable identifies unavailable MongoDB persistence.
	ErrorCodeDatabaseUnavailable ErrorCode = "DATABASE_UNAVAILABLE"
	// ErrorCodeScraperUnavailable identifies an unavailable scraper service.
	ErrorCodeScraperUnavailable ErrorCode = "SCRAPER_UNAVAILABLE"
	// ErrorCodeInternalServerError identifies an unexpected Backend failure.
	ErrorCodeInternalServerError ErrorCode = "INTERNAL_SERVER_ERROR"
)

// ErrorCodeControlConflict identifies stale or invalid run control transitions.
const ErrorCodeControlConflict ErrorCode = "SCRAPER_CONTROL_CONFLICT"

const (
	// ErrorCodePipelineRunNotFound identifies a missing pipeline run.
	ErrorCodePipelineRunNotFound ErrorCode = "PIPELINE_RUN_NOT_FOUND"
	// ErrorCodePipelineRunAlreadyActive identifies a create or retry while another run is unfinished.
	ErrorCodePipelineRunAlreadyActive ErrorCode = "PIPELINE_RUN_ALREADY_ACTIVE"
	// ErrorCodePipelineControlConflict identifies a stale revision or an invalid run transition.
	ErrorCodePipelineControlConflict ErrorCode = "PIPELINE_CONTROL_CONFLICT"
	// ErrorCodePipelineRunDetailsExpired rejects pinning a run whose documents and clusters were already deleted.
	ErrorCodePipelineRunDetailsExpired ErrorCode = "PIPELINE_RUN_DETAILS_EXPIRED"
	// ErrorCodePipelineStepRetired rejects retrying a run stopped at a step removed from the pipeline definition.
	ErrorCodePipelineStepRetired ErrorCode = "PIPELINE_STEP_RETIRED"
	// ErrorCodePipelineProcessingNotConfigured rejects EVALUATE runs while Processing is disabled.
	ErrorCodePipelineProcessingNotConfigured ErrorCode = "PIPELINE_PROCESSING_NOT_CONFIGURED"
	// ErrorCodePipelineEvaluationOutOfOrder rejects an evaluation time earlier than the last completed one.
	ErrorCodePipelineEvaluationOutOfOrder ErrorCode = "PIPELINE_EVALUATION_OUT_OF_ORDER"
	// ErrorCodePipelineIngestActive rejects a Kafka read-point reset while an INGEST run is unfinished.
	ErrorCodePipelineIngestActive ErrorCode = "PIPELINE_INGEST_ACTIVE"
	// ErrorCodeProcessorUnavailable identifies a Processor worker or Kafka that could not answer.
	ErrorCodeProcessorUnavailable ErrorCode = "PROCESSOR_UNAVAILABLE"
	// ErrorCodeBacktestNotFound identifies a missing backtest series.
	ErrorCodeBacktestNotFound ErrorCode = "BACKTEST_NOT_FOUND"
	// ErrorCodeBacktestNameTaken rejects a backtest series name already used.
	ErrorCodeBacktestNameTaken ErrorCode = "BACKTEST_NAME_TAKEN"
	// ErrorCodeBacktestControlConflict rejects a series control that does not apply to its status.
	ErrorCodeBacktestControlConflict ErrorCode = "BACKTEST_CONTROL_CONFLICT"
	// ErrorCodeItemDocumentNotFound identifies a missing preprocessed item document.
	ErrorCodeItemDocumentNotFound ErrorCode = "ITEM_DOCUMENT_NOT_FOUND"
)

const (
	// ErrorCodeKeywordProposalNotFound identifies a missing keyword proposal.
	ErrorCodeKeywordProposalNotFound ErrorCode = "KEYWORD_PROPOSAL_NOT_FOUND"
	// ErrorCodeKeywordProposalConflict identifies a proposal already decided or a stale expected revision.
	ErrorCodeKeywordProposalConflict ErrorCode = "KEYWORD_PROPOSAL_CONFLICT"
	// ErrorCodeKeywordProposalNotLive identifies a decision on a backtest proposal, which is read-only (ADR-0038).
	ErrorCodeKeywordProposalNotLive ErrorCode = "KEYWORD_PROPOSAL_NOT_LIVE"
	// ErrorCodeKeywordCapReached identifies an approval refused by the system-wide topic keyword cap.
	ErrorCodeKeywordCapReached ErrorCode = "KEYWORD_CAP_REACHED"
	// ErrorCodeTopicNotFound identifies a missing analytical topic.
	ErrorCodeTopicNotFound ErrorCode = "TOPIC_NOT_FOUND"
	// ErrorCodeTopicEventNotFound identifies a development its topic does not have (any more).
	ErrorCodeTopicEventNotFound ErrorCode = "TOPIC_EVENT_NOT_FOUND"
	// ErrorCodeTrendNotFound identifies a missing analytical trend.
	ErrorCodeTrendNotFound ErrorCode = "TREND_NOT_FOUND"
	// ErrorCodeAnalyticsActionConflict rejects a manual topic or trend action that does not apply to the current state.
	ErrorCodeAnalyticsActionConflict ErrorCode = "ANALYTICS_ACTION_CONFLICT"
	// ErrorCodeBackupRunNotFound identifies a missing backup run.
	ErrorCodeBackupRunNotFound ErrorCode = "BACKUP_RUN_NOT_FOUND"
	// ErrorCodeBackupRunActive rejects a run while another backup or restore run is active.
	ErrorCodeBackupRunActive ErrorCode = "BACKUP_RUN_ACTIVE"
	// ErrorCodeBackupUnavailable identifies an unreachable backup service or backup remote.
	ErrorCodeBackupUnavailable ErrorCode = "BACKUP_UNAVAILABLE"
	// ErrorCodeDriveConnectDisabled rejects "Connect Google Drive" without an OAuth client or a Drive remote.
	ErrorCodeDriveConnectDisabled ErrorCode = "DRIVE_CONNECT_DISABLED"
	// ErrorCodeConfirmationRequired rejects a destructive request without its confirmation text.
	ErrorCodeConfirmationRequired ErrorCode = "CONFIRMATION_REQUIRED"
	// ErrorCodeNotificationConflict identifies a stale expected revision when updating notification settings.
	ErrorCodeNotificationConflict ErrorCode = "NOTIFICATION_SETTINGS_CONFLICT"
)
