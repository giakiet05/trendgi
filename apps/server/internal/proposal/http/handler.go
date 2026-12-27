// Package proposalhttp serves `/api/v1/admin/keyword-proposals`.
package proposalhttp

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/gin-gonic/gin"
)

// Service declares the proposal operations consumed by HTTP.
type Service interface {
	List(context.Context, model.ListOptions) (model.Page, error)
	ApproveReplacing(context.Context, string, []scrapermodel.Source, int64, []string) (model.KeywordProposal, error)
	Reject(context.Context, string, int64) (model.KeywordProposal, error)
	Restore(context.Context, string, int64) (model.KeywordProposal, error)
}

// Handler maps HTTP requests to the proposal service.
type Handler struct {
	service  Service
	policies PolicyService
	logger   *slog.Logger
}

// NewHandler rejects missing dependencies without performing I/O.
func NewHandler(service Service, logger *slog.Logger) (*Handler, error) {
	if service == nil || logger == nil {
		return nil, errors.New("proposal service and logger are required")
	}
	return &Handler{service: service, logger: logger}, nil
}

// WithPolicy enables the `/policy` routes backed by the keyword policy service.
func (h *Handler) WithPolicy(policies PolicyService) *Handler {
	h.policies = policies
	return h
}

// RegisterRoutes attaches the endpoints to the `/keyword-proposals` group.
func RegisterRoutes(group *gin.RouterGroup, h *Handler) error {
	if group == nil || h == nil {
		return errors.New("keyword proposal route group and handler are required")
	}
	group.GET("", h.List)
	group.POST("/:proposal_id/approve", h.Approve)
	group.POST("/:proposal_id/reject", h.Reject)
	group.POST("/:proposal_id/restore", h.Restore)
	if h.policies != nil {
		group.GET("/policy", h.GetPolicy)
		group.PUT("/policy", h.UpdatePolicy)
	}
	return nil
}

// LinkedKeywordResponse is one scraper keyword an approval created, reactivated or linked.
type LinkedKeywordResponse struct {
	Source      string `json:"source"`
	KeywordID   string `json:"keyword_id"`
	Created     bool   `json:"created"`
	Reactivated bool   `json:"reactivated"`
}

// ProposalResponse is the public representation of a keyword proposal.
type ProposalResponse struct {
	ID                string                  `json:"id"`
	TopicID           string                  `json:"topic_id"`
	TopicName         string                  `json:"topic_name"`
	Query             string                  `json:"query"`
	Status            string                  `json:"status"`
	CreatedByRunID    string                  `json:"created_by_run_id"`
	Namespace         *string                 `json:"namespace"`
	CreatedAt         string                  `json:"created_at"`
	RestoredAt        *string                 `json:"restored_at"`
	IsRenewal         bool                    `json:"is_renewal"`
	NaturalItemsCount *int                    `json:"natural_items_count"`
	Revision          int64                   `json:"revision"`
	DecidedAt         *string                 `json:"decided_at"`
	DecidedBy         *string                 `json:"decided_by"`
	Keywords          []LinkedKeywordResponse `json:"keywords"`
	ExpiredReason     *string                 `json:"expired_reason"`
	Review            *ReviewResponse         `json:"review"`
}

// ReviewResponse is the LLM review of a proposal (ADR-0034).
type ReviewResponse struct {
	Decision string          `json:"decision"`
	Score    *int            `json:"score"`
	Reason   string          `json:"reason"`
	Flags    map[string]bool `json:"flags"`
	Model    string          `json:"model"`
}

// NewProposalResponse renders UTC timestamps and a non-null keyword list.
func NewProposalResponse(proposal model.KeywordProposal) ProposalResponse {
	keywords := make([]LinkedKeywordResponse, 0, len(proposal.Keywords))
	for _, keyword := range proposal.Keywords {
		keywords = append(keywords, LinkedKeywordResponse{Source: string(keyword.Source), KeywordID: keyword.KeywordID, Created: keyword.Created, Reactivated: keyword.Reactivated})
	}
	var expiredReason *string
	if proposal.ExpiredReason != "" {
		reason := string(proposal.ExpiredReason)
		expiredReason = &reason
	}
	var decidedAt *string
	if proposal.DecidedAt != nil {
		formatted := proposal.DecidedAt.UTC().Format(time.RFC3339Nano)
		decidedAt = &formatted
	}
	var restoredAt *string
	if proposal.RestoredAt != nil {
		formatted := proposal.RestoredAt.UTC().Format(time.RFC3339Nano)
		restoredAt = &formatted
	}
	var decidedBy *string
	if proposal.DecidedBy != "" {
		actor := proposal.DecidedBy
		decidedBy = &actor
	}
	return ProposalResponse{
		ID: proposal.ID, TopicID: proposal.TopicID, TopicName: proposal.TopicName, Query: proposal.Query, Status: string(proposal.Status),
		CreatedByRunID: proposal.CreatedByRunID, Namespace: proposal.Namespace, CreatedAt: proposal.CreatedAt.UTC().Format(time.RFC3339Nano),
		RestoredAt: restoredAt, IsRenewal: proposal.IsRenewal, NaturalItemsCount: proposal.NaturalItemsCount,
		Revision: proposal.Revision, DecidedAt: decidedAt, DecidedBy: decidedBy, Keywords: keywords, ExpiredReason: expiredReason,
		Review: reviewResponse(proposal.Review),
	}
}

// reviewResponse maps a stored review; nil stays nil.
func reviewResponse(review *model.Review) *ReviewResponse {
	if review == nil {
		return nil
	}
	// Reviews made since v0.9.24 carry no flags; clients still expect an object.
	flags := review.Flags
	if flags == nil {
		flags = map[string]bool{}
	}
	return &ReviewResponse{Decision: review.Decision, Score: review.Score, Reason: review.Reason, Flags: flags, Model: review.Model}
}

// List returns proposals newest first, optionally filtered by status.
func (h *Handler) List(c *gin.Context) {
	query, err := ParseListQuery(c.Request.URL.RawQuery)
	if err != nil {
		writeQueryError(c, err)
		return
	}
	page, err := h.service.List(c.Request.Context(), query)
	if err != nil {
		h.writeError(c, "list keyword proposals failed", err)
		return
	}
	items := make([]ProposalResponse, 0, len(page.Items))
	for _, proposal := range page.Items {
		items = append(items, NewProposalResponse(proposal))
	}
	pages := page.TotalItems / query.PageSize
	if page.TotalItems%query.PageSize != 0 {
		pages++
	}
	httpserver.WritePage(c, http.StatusOK, items, httpserver.PageMeta{Number: query.PageNumber, Size: query.PageSize, TotalItems: page.TotalItems, TotalPages: pages})
}

// Approve accepts `{sources, expected_revision, replace_queries?}` and creates active TOPIC keywords;
// replace_queries names the topic's active queries the admin chose to turn off when the topic is at its cap.
func (h *Handler) Approve(c *gin.Context) {
	var input struct {
		Sources  []scrapermodel.Source `json:"sources"`
		Expected *int64                `json:"expected_revision"`
		Replace  []string              `json:"replace_queries"`
	}
	if err := httpserver.DecodeJSONBody(c.Request, &input); err != nil {
		h.writeError(c, "decode keyword proposal approval failed", err)
		return
	}
	if err := validateExpected(input.Expected); err != nil {
		h.writeError(c, "invalid keyword proposal approval", err)
		return
	}
	proposal, err := h.service.ApproveReplacing(c.Request.Context(), c.Param("proposal_id"), input.Sources, *input.Expected, input.Replace)
	if err != nil {
		h.writeError(c, "approve keyword proposal failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, NewProposalResponse(proposal))
}

// Reject accepts `{expected_revision}` and marks the proposal REJECTED.
func (h *Handler) Reject(c *gin.Context) {
	var input struct {
		Expected *int64 `json:"expected_revision"`
	}
	if err := httpserver.DecodeJSONBody(c.Request, &input); err != nil {
		h.writeError(c, "decode keyword proposal rejection failed", err)
		return
	}
	if err := validateExpected(input.Expected); err != nil {
		h.writeError(c, "invalid keyword proposal rejection", err)
		return
	}
	proposal, err := h.service.Reject(c.Request.Context(), c.Param("proposal_id"), *input.Expected)
	if err != nil {
		h.writeError(c, "reject keyword proposal failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, NewProposalResponse(proposal))
}

// Restore accepts `{expected_revision}` and moves an expired (archived) proposal back to PENDING.
func (h *Handler) Restore(c *gin.Context) {
	var input struct {
		Expected *int64 `json:"expected_revision"`
	}
	if err := httpserver.DecodeJSONBody(c.Request, &input); err != nil {
		h.writeError(c, "decode keyword proposal restore failed", err)
		return
	}
	if err := validateExpected(input.Expected); err != nil {
		h.writeError(c, "invalid keyword proposal restore", err)
		return
	}
	proposal, err := h.service.Restore(c.Request.Context(), c.Param("proposal_id"), *input.Expected)
	if err != nil {
		h.writeError(c, "restore keyword proposal failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, NewProposalResponse(proposal))
}

// ParseListQuery parses `filter[status]`, `filter[namespace]`, `sort`, `page[number]` and `page[size]`,
// rejecting unknown or repeated keys. Without `filter[namespace]` only live proposals are listed.
func ParseListQuery(raw string) (model.ListOptions, error) {
	query := model.ListOptions{PageNumber: 1, PageSize: 20}
	values, err := url.ParseQuery(raw)
	if err != nil {
		return query, model.NewValidationError("query", "must use valid query encoding")
	}
	for key, entries := range values {
		if len(entries) != 1 {
			return query, model.NewValidationError(key, "must appear only once")
		}
		switch key {
		case "filter[status]":
			query.Status = model.Status(entries[0])
		case "filter[namespace]":
			query.Namespace = strings.TrimSpace(entries[0])
		case "sort":
			switch entries[0] {
			case "-review_score":
				query.ByScore = true
			case "-created_at":
			default:
				return query, model.NewValidationError(key, "must be -created_at or -review_score")
			}
		case "page[number]", "page[size]":
			number, err := strconv.ParseInt(entries[0], 10, 64)
			if err != nil {
				return query, model.NewValidationError(key, "must be a positive integer")
			}
			if key == "page[number]" {
				query.PageNumber = number
			} else {
				query.PageSize = number
			}
		default:
			return query, model.NewValidationError(key, "is not allowed")
		}
	}
	return query, model.ValidateListOptions(query)
}

// validateExpected requires a non-negative expected revision.
func validateExpected(expected *int64) error {
	if expected == nil || *expected < 0 {
		return model.NewValidationError("expected_revision", "is required and must be non-negative")
	}
	return nil
}

// writeError maps domain errors to the public envelope and logs unexpected ones.
func (h *Handler) writeError(c *gin.Context, operation string, err error) {
	var unknownField *httpserver.UnknownJSONFieldError
	var typeError *httpserver.JSONTypeError
	var validation *model.ValidationError
	switch {
	case errors.Is(err, httpserver.ErrUnsupportedMediaType):
		httpserver.WriteError(c, http.StatusUnsupportedMediaType, httpserver.ErrorCodeMalformedRequest, "The request body must be JSON.", nil)
	case errors.As(err, &unknownField), errors.As(err, &typeError), errors.Is(err, httpserver.ErrMalformedJSON):
		httpserver.WriteJSONDecodeError(c, err)
	case errors.As(err, &validation):
		httpserver.WriteError(c, http.StatusUnprocessableEntity, httpserver.ErrorCodeValidationFailed, "The request contains invalid values.",
			[]httpserver.ErrorDetail{{Field: validation.Field, Message: validation.Message}})
	case errors.Is(err, model.ErrInvalidID):
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeMalformedRequest, "The identifier must be a canonical UUID.", nil)
	case errors.Is(err, model.ErrProposalNotFound):
		httpserver.WriteError(c, http.StatusNotFound, httpserver.ErrorCodeKeywordProposalNotFound, "The keyword proposal was not found.", nil)
	case errors.Is(err, model.ErrKeywordCapReached):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeKeywordCapReached, "The limit of active topic keywords is reached; disable one or raise the limit in the expiry policy.", nil)
	case errors.Is(err, model.ErrNotLive):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeKeywordProposalNotLive, "This proposal comes from a backtest series and can only be viewed.", nil)
	case errors.Is(err, model.ErrDecisionConflict):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeKeywordProposalConflict, "The keyword proposal was already decided or its revision has changed.", nil)
	case errors.Is(err, model.ErrDatabaseUnavailable):
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "The database is temporarily unavailable.", nil)
	default:
		h.logger.ErrorContext(c.Request.Context(), operation, "request_id", httpserver.RequestIDFromContext(c), "error", err)
		httpserver.WriteError(c, http.StatusInternalServerError, httpserver.ErrorCodeInternalServerError, "The server could not complete the request.", nil)
	}
}

// writeQueryError reports an invalid query field with the shared query error code.
func writeQueryError(c *gin.Context, err error) {
	field, message := "query", "contains invalid parameters"
	var validation *model.ValidationError
	if errors.As(err, &validation) {
		field, message = validation.Field, validation.Message
	}
	httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeInvalidQueryParameter,
		"The query parameters are invalid.", []httpserver.ErrorDetail{{Field: field, Message: message}})
}
