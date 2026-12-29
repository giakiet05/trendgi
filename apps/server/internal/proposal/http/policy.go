package proposalhttp

import (
	"context"
	"errors"
	"net/http"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/gin-gonic/gin"
)

// PolicyService reads and updates the keyword expiry and review policy.
type PolicyService interface {
	// Policy returns the current policy.
	Policy(context.Context) (model.Policy, error)
	// UpdatePolicy validates and stores a policy at the expected revision.
	UpdatePolicy(context.Context, int64, model.Policy) (model.Policy, error)
	// ActiveTopicKeywords counts the topic keywords in use, compared with `max_topic_keywords`.
	ActiveTopicKeywords(context.Context) (int, error)
}

// PolicyResponse is the JSON shape of the keyword policy with the number of topic keywords in use.
type PolicyResponse struct {
	model.Policy
	ActiveTopicKeywords int `json:"active_topic_keywords"`
	UpdatedAt string `json:"updated_at"`
}

// policyRequest is the closed PUT body; every required policy field must be supplied.
type policyRequest struct {
	ProposalTTLHours                 *int                `json:"proposal_ttl_hours"`
	ExpireProposalsWhenTopicInactive *bool               `json:"expire_proposals_when_topic_inactive"`
	KeywordTTLHours                  *int                `json:"keyword_ttl_hours"`
	UserKeywordDefaultTTLHours       *int                `json:"user_keyword_default_ttl_hours"`
	KeywordAfterTopicInactiveHours   *int                `json:"keyword_after_topic_inactive_hours"`
	KeywordMaxEmptyCrawls            *int                `json:"keyword_max_empty_crawls"`
	Action                           *model.ExpiryAction `json:"action"`
	KeywordArchiveRetentionDays      *int                `json:"keyword_archive_retention_days"`
	ProposalArchiveRetentionDays     *int                `json:"proposal_archive_retention_days"`
	RenewalMinNaturalItems           *int                `json:"renewal_min_natural_items"`
	MaxKeywordsPerTopic              *int                `json:"max_keywords_per_topic"`
	MaxTopicKeywords                 *int                  `json:"max_topic_keywords"`
	SweepEnabled                     *bool                 `json:"sweep_enabled"`
	AutoApprove                      *bool                 `json:"auto_approve"`
	AutoApproveMinScore              *int                  `json:"auto_approve_min_score"`
	AutoApproveSources               []scrapermodel.Source `json:"auto_approve_sources"`
	Expected                         *int64                `json:"expected_revision"`
}

// policy converts a complete request into a policy, naming the first missing field.
func (r policyRequest) policy() (model.Policy, error) {
	missing := func(field string) error { return model.NewValidationError(field, "is required") }
	switch {
	case r.ProposalTTLHours == nil:
		return model.Policy{}, missing("proposal_ttl_hours")
	case r.ExpireProposalsWhenTopicInactive == nil:
		return model.Policy{}, missing("expire_proposals_when_topic_inactive")
	case r.KeywordTTLHours == nil:
		return model.Policy{}, missing("keyword_ttl_hours")
	case r.KeywordAfterTopicInactiveHours == nil:
		return model.Policy{}, missing("keyword_after_topic_inactive_hours")
	case r.KeywordMaxEmptyCrawls == nil:
		return model.Policy{}, missing("keyword_max_empty_crawls")
	case r.Action == nil:
		return model.Policy{}, missing("action")
	case r.KeywordArchiveRetentionDays == nil:
		return model.Policy{}, missing("keyword_archive_retention_days")
	case r.ProposalArchiveRetentionDays == nil:
		return model.Policy{}, missing("proposal_archive_retention_days")
	case r.RenewalMinNaturalItems == nil:
		return model.Policy{}, missing("renewal_min_natural_items")
	case r.MaxKeywordsPerTopic == nil:
		return model.Policy{}, missing("max_keywords_per_topic")
	case r.MaxTopicKeywords == nil:
		return model.Policy{}, missing("max_topic_keywords")
	case r.SweepEnabled == nil:
		return model.Policy{}, missing("sweep_enabled")
	}
	defaults := model.DefaultPolicy()
	autoApprove := defaults.AutoApprove
	if r.AutoApprove != nil {
		autoApprove = *r.AutoApprove
	}
	autoApproveMinScore := defaults.AutoApproveMinScore
	if r.AutoApproveMinScore != nil {
		autoApproveMinScore = *r.AutoApproveMinScore
	}
	autoApproveSources := defaults.AutoApproveSources
	if r.AutoApproveSources != nil {
		autoApproveSources = r.AutoApproveSources
	}
	return model.Policy{
		ProposalTTLHours:                 *r.ProposalTTLHours,
		ExpireProposalsWhenTopicInactive: *r.ExpireProposalsWhenTopicInactive,
		KeywordTTLHours:                  *r.KeywordTTLHours,
		UserKeywordDefaultTTLHours:       r.UserKeywordDefaultTTLHours,
		KeywordAfterTopicInactiveHours:   *r.KeywordAfterTopicInactiveHours,
		KeywordMaxEmptyCrawls:            *r.KeywordMaxEmptyCrawls,
		Action:                           *r.Action,
		KeywordArchiveRetentionDays:      *r.KeywordArchiveRetentionDays,
		ProposalArchiveRetentionDays:     *r.ProposalArchiveRetentionDays,
		RenewalMinNaturalItems:           *r.RenewalMinNaturalItems,
		MaxKeywordsPerTopic:              *r.MaxKeywordsPerTopic,
		MaxTopicKeywords:                 *r.MaxTopicKeywords,
		SweepEnabled:                     *r.SweepEnabled,
		AutoApprove:                      autoApprove,
		AutoApproveMinScore:              autoApproveMinScore,
		AutoApproveSources:               autoApproveSources,
	}, nil
}

// writePolicy answers with the policy, its formatted timestamp and the topic keywords in use.
func (h *Handler) writePolicy(c *gin.Context, policy model.Policy) {
	active, err := h.policies.ActiveTopicKeywords(c.Request.Context())
	if err != nil {
		h.writeError(c, "count active topic keywords failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, PolicyResponse{
		Policy: policy, ActiveTopicKeywords: active, UpdatedAt: policy.UpdatedAt.UTC().Format(time.RFC3339Nano),
	})
}

// GetPolicy returns the keyword policy.
func (h *Handler) GetPolicy(c *gin.Context) {
	policy, err := h.policies.Policy(c.Request.Context())
	if err != nil {
		h.writeError(c, "read keyword policy failed", err)
		return
	}
	h.writePolicy(c, policy)
}

// UpdatePolicy replaces the keyword policy with compare-and-set on `expected_revision`.
func (h *Handler) UpdatePolicy(c *gin.Context) {
	var input policyRequest
	if err := httpserver.DecodeJSONBody(c.Request, &input); err != nil {
		h.writeError(c, "decode keyword policy failed", err)
		return
	}
	if err := validateExpected(input.Expected); err != nil {
		h.writeError(c, "invalid keyword policy", err)
		return
	}
	policy, err := input.policy()
	if err != nil {
		h.writeError(c, "invalid keyword policy", err)
		return
	}
	stored, err := h.policies.UpdatePolicy(c.Request.Context(), *input.Expected, policy)
	if errors.Is(err, model.ErrPolicyConflict) {
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeKeywordProposalConflict, "The keyword policy changed; reload and try again.", nil)
		return
	}
	if err != nil {
		h.writeError(c, "update keyword policy failed", err)
		return
	}
	h.writePolicy(c, stored)
}
