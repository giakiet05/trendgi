// Package model defines keyword proposals that the Processor derives from topics and admins decide.
package model

import (
	"errors"
	"fmt"
	"math"
	"time"

	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// Status is the decision state of a keyword proposal.
type Status string

const (
	// StatusPending marks a proposal waiting for an admin decision.
	StatusPending Status = "PENDING"
	// StatusApproved marks a proposal turned into active scraper keywords.
	StatusApproved Status = "APPROVED"
	// StatusRejected marks a proposal whose query must never be proposed again.
	StatusRejected Status = "REJECTED"
	// StatusExpired marks a pending proposal the expiry sweep closed; it never becomes a keyword.
	StatusExpired Status = "EXPIRED"
)

// IsValid reports whether the status is known.
func (s Status) IsValid() bool {
	return s == StatusPending || s == StatusApproved || s == StatusRejected || s == StatusExpired
}

// ExpiredReason explains why the sweep expired a pending proposal.
type ExpiredReason string

const (
	// ExpiredTTL marks a proposal left undecided longer than the policy allows.
	ExpiredTTL ExpiredReason = "TTL"
	// ExpiredTopicInactive marks a proposal whose topic is no longer ACTIVE.
	ExpiredTopicInactive ExpiredReason = "TOPIC_INACTIVE"
	// ExpiredSuperseded marks a proposal replaced by proposals from a newer analysis of its topic.
	ExpiredSuperseded ExpiredReason = "SUPERSEDED"
)

const (
	// ActionApprove approves a pending proposal.
	ActionApprove = "approve"
	// ActionReject rejects a pending proposal.
	ActionReject = "reject"
	// ActionRestore moves an expired (archived) proposal back to PENDING with a fresh TTL.
	ActionRestore = "restore"
)

// DecidedBy identifies whether a human administrator or LLM auto-approve made the decision (plan v0.9 3.14).
const (
	DecidedByAdmin = "ADMIN"
	DecidedByLLM   = "LLM"
)

// Domain errors mapped to HTTP responses by the transport adapter.
var (
	// ErrProposalNotFound identifies a missing proposal.
	ErrProposalNotFound = errors.New("keyword proposal not found")
	// ErrInvalidID identifies a proposal ID that is not a canonical UUID.
	ErrInvalidID = errors.New("identifier must be a canonical UUID")
	// ErrDecisionConflict identifies a stale revision or a proposal that is no longer pending.
	ErrDecisionConflict = errors.New("keyword proposal state or revision conflicts")
	// ErrNotLive identifies a decision on a backtest proposal; only live proposals can be decided (ADR-0038).
	ErrNotLive = errors.New("keyword proposal belongs to a backtest series")
	// ErrKeywordCapReached identifies an approval that would exceed the system-wide topic keyword cap.
	ErrKeywordCapReached = errors.New("active topic keyword cap reached")
	// ErrDatabaseUnavailable identifies transient MongoDB failures.
	ErrDatabaseUnavailable = errors.New("database unavailable")
)

// ValidationError identifies one invalid request or query value.
type ValidationError struct {
	Field   string
	Message string
}

// Error renders the field and reason.
func (e *ValidationError) Error() string { return fmt.Sprintf("%s %s", e.Field, e.Message) }

// NewValidationError builds a ValidationError.
func NewValidationError(field, message string) error {
	return &ValidationError{Field: field, Message: message}
}

// LinkedKeyword records the scraper keyword an approval created or found for one source.
type LinkedKeyword struct {
	Source    scrapermodel.Source `bson:"source"`
	KeywordID string              `bson:"keyword_id"`
	// Created is false when the source already had a keyword with the same query.
	Created bool `bson:"created"`
	// Reactivated is true when an existing inactive or archived keyword was turned back on.
	Reactivated bool `bson:"reactivated,omitempty"`
}

// KeywordProposal is one search query the Processor proposes from a coherent event topic.
//
// The Processor inserts PENDING proposals into `keyword_proposals`; only the server changes them.
type KeywordProposal struct {
	ID             string `bson:"_id"`
	TopicID        string `bson:"topic_id"`
	Query          string `bson:"query"`
	Status         Status `bson:"status"`
	TopicName      string `bson:"topic_name"`
	Coherence      string `bson:"coherence"`
	CreatedByRunID string `bson:"created_by_run_id"`
	// Namespace is the topic namespace of the creating run: nil for live data, the series name for a backtest.
	Namespace *string         `bson:"namespace"`
	CreatedAt time.Time       `bson:"created_at"`
	Revision  int64           `bson:"revision"`
	DecidedAt *time.Time      `bson:"decided_at,omitempty"`
	// DecidedBy records ADMIN or LLM when decided; empty on legacy or expired proposals.
	DecidedBy string          `bson:"decided_by,omitempty"`
	Keywords  []LinkedKeyword `bson:"keywords,omitempty"`
	// ExpiredReason is set with StatusExpired.
	ExpiredReason ExpiredReason `bson:"expired_reason,omitempty"`
	// RestoredAt marks the last time an admin restored an expired proposal to PENDING; TTL restarts from here.
	RestoredAt *time.Time `bson:"restored_at,omitempty"`
	// IsRenewal marks a proposal re-opened to renew a previously expired keyword (plan v0.9 3.13).
	IsRenewal bool `bson:"is_renewal,omitempty"`
	// NaturalItemsCount counts seed/RSS items in the topic when proposed so reviewers see organic signal.
	NaturalItemsCount *int `bson:"natural_items_count,omitempty"`
	// Review is the LLM score the Processor writes in LLM_ASSISTED mode (ADR-0034); nil when not reviewed.
	Review *Review `bson:"review,omitempty"`
}

// PendingSince returns when the proposal's current PENDING TTL window started.
func (p KeywordProposal) PendingSince() time.Time {
	if p.RestoredAt != nil {
		return *p.RestoredAt
	}
	return p.CreatedAt
}

// Review is the Processor's LLM assessment of a pending proposal; it never decides the proposal.
type Review struct {
	Status   string          `bson:"status"`
	Decision string          `bson:"decision"`
	Score    *int            `bson:"score"`
	Reason   string          `bson:"reason"`
	Flags    map[string]bool `bson:"flags"`
	Model    string          `bson:"model"`
}

// Decision is the change one approve, reject or expiry applies to a pending proposal.
type Decision struct {
	Status        Status
	DecidedAt     time.Time
	DecidedBy     string
	Keywords      []LinkedKeyword
	ExpiredReason ExpiredReason
}

// Transition validates an admin action and returns the resulting status.
//
// PENDING proposals can be approved or rejected; EXPIRED proposals can be restored to PENDING;
// APPROVED and REJECTED are final. Returns ErrDecisionConflict for any other combination.
func Transition(status Status, action string) (Status, error) {
	switch status {
	case StatusPending:
		switch action {
		case ActionApprove:
			return StatusApproved, nil
		case ActionReject:
			return StatusRejected, nil
		}
	case StatusExpired:
		if action == ActionRestore {
			return StatusPending, nil
		}
	}
	return status, ErrDecisionConflict
}

// IsLive reports whether the proposal comes from live data; only live proposals can be decided (ADR-0038).
func (p KeywordProposal) IsLive() bool { return p.Namespace == nil }

// ListOptions is the closed proposal list filter.
type ListOptions struct {
	Status Status
	// Namespace selects a backtest series; empty lists live proposals only.
	Namespace string
	// ByScore sorts by the LLM review score (highest first, unreviewed last) instead of newest first.
	ByScore    bool
	PageNumber int64
	PageSize   int64
}

// Page is one page of proposals with the matching total before pagination.
type Page struct {
	Items      []KeywordProposal
	TotalItems int64
}

// ValidateListOptions rejects unknown statuses and invalid paging.
func ValidateListOptions(options ListOptions) error {
	if options.Status != "" && !options.Status.IsValid() {
		return NewValidationError("filter[status]", "must be PENDING, APPROVED, REJECTED or EXPIRED")
	}
	if options.PageNumber < 1 {
		return NewValidationError("page[number]", "must be greater than zero")
	}
	if options.PageSize < 1 || options.PageSize > 100 {
		return NewValidationError("page[size]", "must be between 1 and 100")
	}
	if options.PageNumber-1 > math.MaxInt64/options.PageSize {
		return NewValidationError("page[number]", "is too large")
	}
	return nil
}

// ValidateSources requires at least one distinct keyword-capable source.
func ValidateSources(sources []scrapermodel.Source) error {
	if len(sources) == 0 {
		return NewValidationError("sources", "must contain at least one source")
	}
	seen := make(map[scrapermodel.Source]bool, len(sources))
	for _, source := range sources {
		if err := scrapermodel.ValidateKeywordSource(source); err != nil {
			return NewValidationError("sources", fmt.Sprintf("%q does not support keywords", source))
		}
		if seen[source] {
			return NewValidationError("sources", fmt.Sprintf("%q appears more than once", source))
		}
		seen[source] = true
	}
	return nil
}
