package model

import (
	"fmt"
	"time"
)

// ExpiryAction is what the sweep does to a keyword that meets an expiry rule.
type ExpiryAction string

const (
	// ActionNotify only flags the keyword; it keeps crawling.
	ActionNotify ExpiryAction = "NOTIFY"
	// ActionDisable stops crawling and keeps the record.
	ActionDisable ExpiryAction = "DISABLE"
	// ActionDelete disables the keyword and deletes it DeleteAfterDays later.
	ActionDelete ExpiryAction = "DELETE"
)

// PolicyID is the only document of the `keyword_policy` collection.
const PolicyID = "current"

// Policy is the admin-editable expiry and review policy of keyword proposals and scraper keywords (ADR-0033).
type Policy struct {
	ID string `bson:"_id" json:"-"`
	// ProposalTTLHours expires a PENDING proposal this long after it was proposed.
	ProposalTTLHours int `bson:"proposal_ttl_hours" json:"proposal_ttl_hours"`
	// ExpireProposalsWhenTopicInactive expires a PENDING proposal once its topic is no longer ACTIVE.
	ExpireProposalsWhenTopicInactive bool `bson:"expire_proposals_when_topic_inactive" json:"expire_proposals_when_topic_inactive"`
	// KeywordTTLDays stops a TOPIC keyword this long after it was turned on.
	KeywordTTLDays int `bson:"keyword_ttl_days" json:"keyword_ttl_days"`
	// KeywordAfterTopicInactiveHours stops a TOPIC keyword this long after its topic left ACTIVE.
	KeywordAfterTopicInactiveHours int `bson:"keyword_after_topic_inactive_hours" json:"keyword_after_topic_inactive_hours"`
	// KeywordMaxEmptyCrawls stops a TOPIC keyword after this many consecutive crawls pulled nothing into its topic.
	KeywordMaxEmptyCrawls int `bson:"keyword_max_empty_crawls" json:"keyword_max_empty_crawls"`
	// Action applies to every keyword rule.
	Action ExpiryAction `bson:"action" json:"action"`
	// DeleteAfterDays is the wait between disabling and deleting when Action is DELETE.
	DeleteAfterDays int `bson:"delete_after_days" json:"delete_after_days"`
	// MaxKeywordsPerTopic caps active TOPIC keywords of one topic; approving one more replaces the oldest.
	MaxKeywordsPerTopic int `bson:"max_keywords_per_topic" json:"max_keywords_per_topic"`
	// MaxTopicKeywords caps active TOPIC keywords system-wide; approvals beyond it are refused.
	MaxTopicKeywords int `bson:"max_topic_keywords" json:"max_topic_keywords"`
	// SweepEnabled turns the periodic sweep on or off.
	SweepEnabled bool      `bson:"sweep_enabled" json:"sweep_enabled"`
	Revision     int64     `bson:"revision" json:"revision"`
	UpdatedAt    time.Time `bson:"updated_at" json:"updated_at"`
}

// DefaultPolicy returns the values chosen in plan v0.8 (Q5, Q12): 24 h proposals, 7 day keywords,
// 24 h after the topic leaves ACTIVE, 4 empty crawls, disable rather than delete, 3 per topic, 30 in total.
func DefaultPolicy() Policy {
	return Policy{ID: PolicyID, ProposalTTLHours: 24, ExpireProposalsWhenTopicInactive: true, KeywordTTLDays: 7,
		KeywordAfterTopicInactiveHours: 24, KeywordMaxEmptyCrawls: 4, Action: ActionDisable, DeleteAfterDays: 7,
		MaxKeywordsPerTopic: 3, MaxTopicKeywords: 30, SweepEnabled: true}
}

// Validate checks every bound; it returns a ValidationError naming the first bad field.
func (p Policy) Validate() error {
	ranges := []struct {
		field    string
		value    int
		min, max int
	}{
		{"proposal_ttl_hours", p.ProposalTTLHours, 1, 24 * 30},
		{"keyword_ttl_days", p.KeywordTTLDays, 1, 90},
		{"keyword_after_topic_inactive_hours", p.KeywordAfterTopicInactiveHours, 0, 24 * 30},
		{"keyword_max_empty_crawls", p.KeywordMaxEmptyCrawls, 1, 100},
		{"delete_after_days", p.DeleteAfterDays, 0, 365},
		{"max_keywords_per_topic", p.MaxKeywordsPerTopic, 1, 20},
		{"max_topic_keywords", p.MaxTopicKeywords, 1, 1000},
	}
	for _, item := range ranges {
		if item.value < item.min || item.value > item.max {
			return NewValidationError(item.field, fmt.Sprintf("must be between %d and %d", item.min, item.max))
		}
	}
	switch p.Action {
	case ActionNotify, ActionDisable, ActionDelete:
	default:
		return NewValidationError("action", "must be NOTIFY, DISABLE or DELETE")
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
