package archive

import (
	"net/http"
	"testing"

	"github.com/giakiet05/thesis/apps/server/internal/auth"
)

// TestRoutesFollowRoles pins the plan 3.15 split for archive routes: reads for viewers, every change for admins.
func TestRoutesFollowRoles(t *testing.T) {
	cases := []struct {
		method, path string
		want         auth.Access
	}{
		{http.MethodGet, "/api/v1/admin/archive/runs", auth.AccessViewer},
		{http.MethodGet, "/api/v1/admin/archive/runs/r1/logs", auth.AccessViewer},
		{http.MethodGet, "/api/v1/admin/archive/backups", auth.AccessViewer},
		{http.MethodGet, "/api/v1/admin/archive/storage", auth.AccessViewer},
		{http.MethodPost, "/api/v1/admin/archive/runs", auth.AccessAdmin},
		{http.MethodPost, "/api/v1/admin/archive/runs/r1/cancel", auth.AccessAdmin},
		{http.MethodPost, "/api/v1/admin/archive/schedule/pause", auth.AccessAdmin},
		{http.MethodPut, "/api/v1/admin/archive/settings", auth.AccessAdmin},
		{http.MethodPost, "/api/v1/admin/archive/restore", auth.AccessAdmin},
		{http.MethodGet, "/api/v1/admin/archive/drive", auth.AccessViewer},
		{http.MethodPost, "/api/v1/admin/archive/drive/connect", auth.AccessAdmin},
		{http.MethodDelete, "/api/v1/admin/archive/drive", auth.AccessAdmin},
	}
	for _, tc := range cases {
		if got := auth.RequiredAccess(tc.method, tc.path); got != tc.want {
			t.Errorf("%s %s: access %d, want %d", tc.method, tc.path, got, tc.want)
		}
	}
}
