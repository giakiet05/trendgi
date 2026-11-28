package auth

import (
	"log/slog"
	"net/http"
	"net/url"
	"strings"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
)

// SessionCookie is the cookie holding the opaque session token.
const SessionCookie = "trend_session"

// principalKey stores the resolved principal on the Gin context.
const principalKey = "auth.principal"

// Access is the least role a request needs.
type Access int

const (
	// AccessPublic needs no sign-in: read-only trend pages shown to anyone (demo).
	AccessPublic Access = iota
	// AccessViewer needs any signed-in role.
	AccessViewer
	// AccessAdmin needs the ADMIN role.
	AccessAdmin
)

// adminRoot is the prefix every dashboard API route lives under.
const adminRoot = "/api/v1/admin"

// publicReads are the read-only routes a visitor may call without signing in (plan v0.8 Q9).
var publicReads = []string{
	adminRoot + "/overview",
	adminRoot + "/analytics/snapshot",
	adminRoot + "/analytics/topics/",
	adminRoot + "/system/info",
}

// RequiredAccess classifies a request under /api/v1/admin.
//
// Reads (GET, HEAD) of the public trend pages are public, the Access tab is admin-only, any other read
// needs a viewer, and every write needs an admin.
func RequiredAccess(method, path string) Access {
	if strings.HasPrefix(path, adminRoot+"/system/access") {
		return AccessAdmin
	}
	if method != http.MethodGet && method != http.MethodHead {
		return AccessAdmin
	}
	for _, prefix := range publicReads {
		if path == prefix || (strings.HasSuffix(prefix, "/") && strings.HasPrefix(path, prefix)) {
			return AccessPublic
		}
	}
	return AccessViewer
}

// PrincipalFrom returns the principal resolved by Middleware, or nil for an anonymous request.
func PrincipalFrom(c *gin.Context) *Principal {
	value, ok := c.Get(principalKey)
	if !ok {
		return nil
	}
	principal, _ := value.(*Principal)
	return principal
}

// sameOrigin reports whether a browser write comes from the dashboard origin.
//
// Browsers send Origin on cross-site and on most same-site writes; Referer is the fallback. A write with
// neither is refused, because SameSite=Lax alone does not stop every cross-site form.
func sameOrigin(request *http.Request, publicURL string) bool {
	allowed, err := url.Parse(publicURL)
	if err != nil {
		return false
	}
	for _, header := range []string{request.Header.Get("Origin"), request.Header.Get("Referer")} {
		if header == "" {
			continue
		}
		sent, err := url.Parse(header)
		return err == nil && sent.Scheme == allowed.Scheme && sent.Host == allowed.Host
	}
	return false
}

// Middleware resolves the principal and enforces RequiredAccess on the `/api/v1/admin` group.
//
// Session-cookie writes must come from publicURL (CSRF); bearer and dev principals skip that check.
// Every allowed write is logged with the principal, so control actions have an author.
func Middleware(service *Service, publicURL string, logger *slog.Logger) gin.HandlerFunc {
	return func(c *gin.Context) {
		bearer := ""
		if header := c.GetHeader("Authorization"); strings.HasPrefix(header, "Bearer ") {
			bearer = strings.TrimSpace(strings.TrimPrefix(header, "Bearer "))
		}
		cookie, _ := c.Cookie(SessionCookie)
		principal, err := service.Authenticate(c.Request.Context(), bearer, cookie)
		if err != nil {
			logger.ErrorContext(c.Request.Context(), "authenticate request failed", "error", err, "request_id", httpserver.RequestIDFromContext(c))
			httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "Sign-in state could not be read.", nil)
			c.Abort()
			return
		}
		if principal != nil {
			c.Set(principalKey, principal)
		}
		access := RequiredAccess(c.Request.Method, c.Request.URL.Path)
		switch {
		case access == AccessPublic:
		case principal == nil:
			httpserver.WriteError(c, http.StatusUnauthorized, httpserver.ErrorCodeAuthenticationRequired, "Sign in to use this page.", nil)
			c.Abort()
			return
		case access == AccessAdmin && !principal.IsAdmin():
			httpserver.WriteError(c, http.StatusForbidden, httpserver.ErrorCodePermissionDenied, "This action needs the ADMIN role.", nil)
			c.Abort()
			return
		}
		write := c.Request.Method != http.MethodGet && c.Request.Method != http.MethodHead
		if write && principal != nil && principal.Kind == KindUser && !sameOrigin(c.Request, publicURL) {
			httpserver.WriteError(c, http.StatusForbidden, httpserver.ErrorCodePermissionDenied, "Request origin does not match the dashboard.", nil)
			c.Abort()
			return
		}
		c.Next()
		if write && principal != nil {
			logger.InfoContext(c.Request.Context(), "admin action", "email", principal.Email, "kind", principal.Kind,
				"method", c.Request.Method, "path", c.Request.URL.Path, "status", c.Writer.Status(),
				"request_id", httpserver.RequestIDFromContext(c))
		}
	}
}
