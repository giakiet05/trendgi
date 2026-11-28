package auth

import (
	"errors"
	"log/slog"
	"net/http"
	"net/url"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
)

// Handler serves sign-in, sign-out, the current principal and the Access tab.
type Handler struct {
	service       *Service
	logger        *slog.Logger
	secureCookies bool
	sessionTTL    time.Duration
}

// NewHandler wires the handler.
func NewHandler(service *Service, logger *slog.Logger, secureCookies bool, sessionTTL time.Duration) (*Handler, error) {
	if service == nil || logger == nil {
		return nil, errors.New("auth service and logger are required")
	}
	return &Handler{service: service, logger: logger, secureCookies: secureCookies, sessionTTL: sessionTTL}, nil
}

// RegisterPublicRoutes attaches `/login`, `/callback`, `/logout` and `/me` to the `/api/v1/auth` group.
func RegisterPublicRoutes(group *gin.RouterGroup, h *Handler) {
	group.GET("/login", h.Login)
	group.GET("/callback", h.Callback)
	group.POST("/logout", h.Logout)
	group.GET("/me", h.Me)
}

// RegisterAccessRoutes attaches the Access tab endpoints to the `/api/v1/admin/system/access` group.
func RegisterAccessRoutes(group *gin.RouterGroup, h *Handler) {
	group.GET("", h.ListUsers)
	group.PUT("/:email", h.SaveUser)
	group.DELETE("/:email", h.DeleteUser)
}

// setSessionCookie writes or clears the session cookie; HttpOnly keeps it from page scripts.
func (h *Handler) setSessionCookie(c *gin.Context, value string, maxAge int) {
	// Secure follows AUTH_PUBLIC_URL: true on the https deployment, false only for a local http stack.
	http.SetCookie(c.Writer, &http.Cookie{Name: SessionCookie, Value: value, Path: "/", MaxAge: maxAge, //nolint:gosec // see above
		HttpOnly: true, Secure: h.secureCookies, SameSite: http.SameSiteLaxMode})
}

// Login redirects to the provider; `?return_to=/admin/...` is where the browser lands after sign-in.
func (h *Handler) Login(c *gin.Context) {
	target, err := h.service.BeginLogin(c.Request.Context(), c.Query("return_to"))
	if err != nil {
		h.logger.ErrorContext(c.Request.Context(), "begin sign-in failed", "error", err)
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeInternalServerError, "Sign-in is unavailable right now.", nil)
		return
	}
	c.Redirect(http.StatusFound, target)
}

// Callback finishes sign-in and returns to the dashboard; refusals land on /login?error=<reason>.
func (h *Handler) Callback(c *gin.Context) {
	if reason := c.Query("error"); reason != "" {
		c.Redirect(http.StatusFound, "/login?error="+url.QueryEscape("provider_"+reason))
		return
	}
	token, returnTo, err := h.service.CompleteLogin(c.Request.Context(), c.Query("state"), c.Query("code"))
	if err != nil {
		reason := "failed"
		switch {
		case errors.Is(err, ErrNotAllowed):
			reason = "not_allowed"
		case errors.Is(err, ErrEmailNotVerified):
			reason = "email_not_verified"
		case errors.Is(err, ErrLoginStateNotFound):
			reason = "expired"
		default:
			h.logger.ErrorContext(c.Request.Context(), "complete sign-in failed", "error", err)
		}
		c.Redirect(http.StatusFound, "/login?error="+reason)
		return
	}
	h.setSessionCookie(c, token, int(h.sessionTTL/time.Second))
	c.Redirect(http.StatusFound, returnTo)
}

// Logout ends the session and clears the cookie.
func (h *Handler) Logout(c *gin.Context) {
	cookie, _ := c.Cookie(SessionCookie)
	if err := h.service.Logout(c.Request.Context(), cookie); err != nil {
		h.logger.ErrorContext(c.Request.Context(), "sign-out failed", "error", err)
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "Sign-out failed.", nil)
		return
	}
	h.setSessionCookie(c, "", -1)
	httpserver.WriteSuccess(c, http.StatusOK, meResponse{Principal: nil})
}

// meResponse tells the dashboard who is signed in; `principal` is null for a visitor.
type meResponse struct {
	Principal *Principal `json:"principal"`
}

// Me returns the current principal.
func (h *Handler) Me(c *gin.Context) {
	cookie, _ := c.Cookie(SessionCookie)
	principal, err := h.service.Authenticate(c.Request.Context(), "", cookie)
	if err != nil {
		h.logger.ErrorContext(c.Request.Context(), "read principal failed", "error", err)
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "Sign-in state could not be read.", nil)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, meResponse{Principal: principal})
}

// ListUsers returns the Access tab list.
func (h *Handler) ListUsers(c *gin.Context) {
	users, err := h.service.ListUsers(c.Request.Context())
	if err != nil {
		h.writeError(c, "list access failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, users)
}

// saveUserRequest is the body of `PUT /system/access/:email`.
type saveUserRequest struct {
	Role Role `json:"role"`
}

// SaveUser adds an email or changes its role.
func (h *Handler) SaveUser(c *gin.Context) {
	var request saveUserRequest
	if err := httpserver.DecodeJSONBody(c.Request, &request); err != nil {
		httpserver.WriteJSONDecodeError(c, err)
		return
	}
	user, err := h.service.SaveUser(c.Request.Context(), c.Param("email"), request.Role, PrincipalFrom(c).Email)
	if err != nil {
		h.writeError(c, "save access failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, user)
}

// DeleteUser removes an email.
func (h *Handler) DeleteUser(c *gin.Context) {
	if err := h.service.DeleteUser(c.Request.Context(), c.Param("email"), PrincipalFrom(c).Email); err != nil {
		h.writeError(c, "delete access failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, gin.H{"email": c.Param("email"), "removed": true})
}

// writeError maps service errors to HTTP responses.
func (h *Handler) writeError(c *gin.Context, message string, err error) {
	var validation *ValidationError
	switch {
	case errors.As(err, &validation):
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeValidationFailed, "Invalid request.",
			[]httpserver.ErrorDetail{{Field: validation.Field, Message: validation.Message}})
	case errors.Is(err, ErrBootstrapUser):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeValidationFailed, err.Error(), nil)
	case errors.Is(err, ErrUserNotFound):
		httpserver.WriteError(c, http.StatusNotFound, httpserver.ErrorCodeValidationFailed, "Email is not on the access list.", nil)
	default:
		h.logger.ErrorContext(c.Request.Context(), message, "error", err)
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "Access list is unavailable.", nil)
	}
}
