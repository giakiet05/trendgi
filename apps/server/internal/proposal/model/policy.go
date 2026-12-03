package model

import (
	"fmt"
	"time"

	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// ExpiryAction is what the sweep does to a keyword that meets an expiry rule.
type ExpiryAction string

const (
	// ActionNotify only flags the keyword; it keeps crawling.
	ActionNotify ExpiryAction = "NOTIFY"
	// ActionArchive stops crawling, moves the keyword to the archive, and deletes it after KeywordArchiveRetentionDays when > 0.
	ActionArchive ExpiryAction = "ARCHIVE"
)

// PolicyID is the only document of the `keyword_policy` collection.
const PolicyID = "current"

// Policy is the admin-editable expiry, archive and renewal policy of keyword proposals and scraper keywords (ADR-0033, plan v0.9 3.13).
type Policy struct {
	ID string `bson:"_id" json:"-"`
	// ProposalTTLHours expires a PENDING proposal this long after it was proposed or restored.
	ProposalTTLHours int `bson:"proposal_ttl_hours" json:"proposal_ttl_hours"`
	// ExpireProposalsWhenTopicInactive expires a PENDING proposal once its topic is no longer ACTIVE.
	ExpireProposalsWhenTopicInactive bool `bson:"expire_proposals_when_topic_inactive" json:"expire_proposals_when_topic_inactive"`
	// KeywordTTLHours stops a TOPIC keyword this long after it was turned on (plan v0.9 3.13).
	KeywordTTLHours int `bson:"keyword_ttl_hours" json:"keyword_ttl_hours"`
	// UserKeywordDefaultTTLHours is the optional default TTL in hours pre-filled when creating or restoring a USER keyword; nil means no expiry.
	UserKeywordDefaultTTLHours *int `bson:"user_keyword_default_ttl_hours,omitempty" json:"user_keyword_default_ttl_hours"`
	// KeywordAfterTopicInactiveHours stops a TOPIC keyword this long after its topic left ACTIVE.
	KeywordAfterTopicInactiveHours int `bson:"keyword_after_topic_inactive_hours" json:"keyword_after_topic_inactive_hours"`
	// KeywordMaxEmptyCrawls stops a TOPIC keyword after this many consecutive crawls pulled nothing into its topic.
	KeywordMaxEmptyCrawls int `bson:"keyword_max_empty_crawls" json:"keyword_max_empty_crawls"`
	// Action applies to every keyword expiry rule: NOTIFY flags without stopping; ARCHIVE stops and moves to Archive.
	Action ExpiryAction `bson:"action" json:"action"`
	// KeywordArchiveRetentionDays deletes archived keywords after this many days; 0 keeps them indefinitely.
	KeywordArchiveRetentionDays int `bson:"keyword_archive_retention_days" json:"keyword_archive_retention_days"`
	// ProposalArchiveRetentionDays deletes expired (archived) live proposals after this many days; 0 keeps them indefinitely.
	ProposalArchiveRetentionDays int `bson:"proposal_archive_retention_days" json:"proposal_archive_retention_days"`
	// RenewalMinNaturalItems is the minimum seed/RSS items a topic needs for the Processor to propose renewing an expired keyword.
	RenewalMinNaturalItems int `bson:"renewal_min_natural_items" json:"renewal_min_natural_items"`
	// MaxKeywordsPerTopic caps active TOPIC keywords of one topic; approving one more replaces the oldest.
	MaxKeywordsPerTopic int `bson:"max_keywords_per_topic" json:"max_keywords_per_topic"`
	// MaxTopicKeywords caps active TOPIC keywords system-wide; approvals beyond it are refused.
	MaxTopicKeywords int `bson:"max_topic_keywords" json:"max_topic_keywords"`
	// SweepEnabled turns the periodic sweep on or off.
	SweepEnabled bool `bson:"sweep_enabled" json:"sweep_enabled"`
	// AutoApprove lets the server automatically approve high-scoring live proposals after a completed run (plan v0.9 3.14, ADR-0041).
	AutoApprove bool `bson:"auto_approve" json:"auto_approve"`
	// AutoApproveMinScore is the minimum LLM review score (0-100) required for automatic approval.
	AutoApproveMinScore int `bson:"auto_approve_min_score" json:"auto_approve_min_score"`
	// AutoApproveSources lists the scraper sources enabled whenever a proposal is auto-approved.
	AutoApproveSources []scrapermodel.Source `bson:"auto_approve_sources" json:"auto_approve_sources"`
	Revision           int64                 `bson:"revision" json:"revision"`
	UpdatedAt          time.Time             `bson:"updated_at" json:"updated_at"`
}

// DefaultAutoApproveSources returns all four keyword-capable scraper sources in canonical UI order.
func DefaultAutoApproveSources() []scrapermodel.Source {
	return []scrapermodel.Source{
		scrapermodel.SourceThreads,
		scrapermodel.SourceTikTok,
		scrapermodel.SourceYouTube,
		scrapermodel.SourceFacebook,
	}
}

// DefaultPolicy returns the v0.9 defaults: 24 h proposals, 24 h topic keywords, no default user keyword expiry,
// 24 h after the topic leaves ACTIVE, 4 empty crawls, archive with 7-day retention before auto-delete,
// 3 organic items for renewal, 3 per topic, 30 in total, and LLM auto-approve off (min score 80, all 4 sources).
func DefaultPolicy() Policy {
	return Policy{
		ID: PolicyID, ProposalTTLHours: 24, ExpireProposalsWhenTopicInactive: true,
		KeywordTTLHours: 24, UserKeywordDefaultTTLHours: nil,
		KeywordAfterTopicInactiveHours: 24, KeywordMaxEmptyCrawls: 4,
		Action: ActionArchive, KeywordArchiveRetentionDays: 7, ProposalArchiveRetentionDays: 7,
		RenewalMinNaturalItems: 3, MaxKeywordsPerTopic: 3, MaxTopicKeywords: 30, SweepEnabled: true,
		AutoApprove: false, AutoApproveMinScore: 80, AutoApproveSources: DefaultAutoApproveSources(),
	}
}

// Validate checks every bound; it returns a ValidationError naming the first bad field.
func (p Policy) Validate() error {
	ranges := []struct {
		field    string
		value    int
		min, max int
	}{
		{"proposal_ttl_hours", p.ProposalTTLHours, 1, 24 * 30},
		{"keyword_ttl_hours", p.KeywordTTLHours, 1, 24 * 90},
		{"keyword_after_topic_inactive_hours", p.KeywordAfterTopicInactiveHours, 0, 24 * 30},
		{"keyword_max_empty_crawls", p.KeywordMaxEmptyCrawls, 1, 100},
		{"keyword_archive_retention_days", p.KeywordArchiveRetentionDays, 0, 365},
		{"proposal_archive_retention_days", p.ProposalArchiveRetentionDays, 0, 365},
		{"renewal_min_natural_items", p.RenewalMinNaturalItems, 0, 1000},
		{"max_keywords_per_topic", p.MaxKeywordsPerTopic, 1, 20},
		{"max_topic_keywords", p.MaxTopicKeywords, 1, 1000},
		{"auto_approve_min_score", p.AutoApproveMinScore, 0, 100},
	}
	for _, item := range ranges {
		if item.value < item.min || item.value > item.max {
			return NewValidationError(item.field, fmt.Sprintf("must be between %d and %d", item.min, item.max))
		}
	}
	if err := ValidateSources(p.AutoApproveSources); err != nil {
		return NewValidationError("auto_approve_sources", err.Error())
	}
	if p.UserKeywordDefaultTTLHours != nil {
		hours := *p.UserKeywordDefaultTTLHours
		if hours < 1 || hours > 24*365 {
			return NewValidationError("user_keyword_default_ttl_hours", fmt.Sprintf("must be between %d and %d", 1, 24*365))
		}
	}
	switch p.Action {
	case ActionNotify, ActionArchive:
	default:
		return NewValidationError("action", "must be NOTIFY or ARCHIVE")
	}
	if p.MaxKeywordsPerTopic > p.MaxTopicKeywords {
		return NewValidationError("max_keywords_per_topic", "must not exceed max_topic_keywords")
	}
	return nil
}

// ErrPolicyConflict identifies a policy update made against a stale revision.
var ErrPolicyConflict = fmt.Errorf("keyword policy revision conflicts")

// Crawl is one completed scraper run and the keyword queries it searched.
type Crawl struct {
	ID         string
	StartedAt  time.Time
	FinishedAt time.Time
	Queries    map[string]bool
}
