package proposalhttp

import (
	"context"
	"errors"
	"net/http"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	"github.com/gin-gonic/gin"
)

// PolicyService reads and updates the keyword expiry and review policy.
type PolicyService interface {
	// Policy returns the current policy.
	Policy(context.Context) (model.Policy, error)
	// UpdatePolicy validates and stores a policy at the expected revision.
	UpdatePolicy(context.Context, int64, model.Policy) (model.Policy, error)
}

// PolicyResponse is the JSON shape of the keyword policy.
type PolicyResponse struct {
	model.Policy
	UpdatedAt string `json:"updated_at"`
}

// policyRequest is the closed PUT body; every policy field is required.
type policyRequest struct {
	ProposalTTLHours                 *int                `json:"proposal_ttl_hours"`
	ExpireProposalsWhenTopicInactive *bool               `json:"expire_proposals_when_topic_inactive"`
	KeywordTTLDays                   *int                `json:"keyword_ttl_days"`
	KeywordAfterTopicInactiveHours   *int                `json:"keyword_after_topic_inactive_hours"`
	KeywordMaxEmptyCrawls            *int                `json:"keyword_max_empty_crawls"`
	Action                           *model.ExpiryAction `json:"action"`
	DeleteAfterDays                  *int                `json:"delete_after_days"`
	MaxKeywordsPerTopic              *int                `json:"max_keywords_per_topic"`
	MaxTopicKeywords                 *int                `json:"max_topic_keywords"`
	SweepEnabled                     *bool               `json:"sweep_enabled"`
	Expected                         *int64              `json:"expected_revision"`
}

// policy converts a complete request into a policy, naming the first missing field.
func (r policyRequest) policy() (model.Policy, error) {
	missing := func(field string) error { return model.NewValidationError(field, "is required") }
	switch {
	case r.ProposalTTLHours == nil:
		return model.Policy{}, missing("proposal_ttl_hours")
	case r.ExpireProposalsWhenTopicInactive == nil:
		return model.Policy{}, missing("expire_proposals_when_topic_inactive")
	case r.KeywordTTLDays == nil:
		return model.Policy{}, missing("keyword_ttl_days")
	case r.KeywordAfterTopicInactiveHours == nil:
		return model.Policy{}, missing("keyword_after_topic_inactive_hours")
	case r.KeywordMaxEmptyCrawls == nil:
		return model.Policy{}, missing("keyword_max_empty_crawls")
	case r.Action == nil:
		return model.Policy{}, missing("action")
	case r.DeleteAfterDays == nil:
		return model.Policy{}, missing("delete_after_days")
	case r.MaxKeywordsPerTopic == nil:
		return model.Policy{}, missing("max_keywords_per_topic")
	case r.MaxTopicKeywords == nil:
		return model.Policy{}, missing("max_topic_keywords")
	case r.SweepEnabled == nil:
		return model.Policy{}, missing("sweep_enabled")
	}
	return model.Policy{ProposalTTLHours: *r.ProposalTTLHours, ExpireProposalsWhenTopicInactive: *r.ExpireProposalsWhenTopicInactive,
		KeywordTTLDays: *r.KeywordTTLDays, KeywordAfterTopicInactiveHours: *r.KeywordAfterTopicInactiveHours,
		KeywordMaxEmptyCrawls: *r.KeywordMaxEmptyCrawls, Action: *r.Action, DeleteAfterDays: *r.DeleteAfterDays,
		MaxKeywordsPerTopic: *r.MaxKeywordsPerTopic, MaxTopicKeywords: *r.MaxTopicKeywords, SweepEnabled: *r.SweepEnabled}, nil
}

// newPolicyResponse formats the policy timestamp like the other proposal responses.
func newPolicyResponse(policy model.Policy) PolicyResponse {
	return PolicyResponse{Policy: policy, UpdatedAt: policy.UpdatedAt.UTC().Format(time.RFC3339Nano)}
}

// GetPolicy returns the keyword policy.
func (h *Handler) GetPolicy(c *gin.Context) {
	policy, err := h.policies.Policy(c.Request.Context())
	if err != nil {
		h.writeError(c, "read keyword policy failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, newPolicyResponse(policy))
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
	httpserver.WriteSuccess(c, http.StatusOK, newPolicyResponse(stored))
}
