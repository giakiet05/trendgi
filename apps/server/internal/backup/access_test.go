package backup

import (
	"net/http"
	"testing"

	"github.com/giakiet05/thesis/apps/server/internal/auth"
)

// TestRoutesFollowRoles pins the plan 3.15 split for backup routes: reads for viewers, every change for admins.
func TestRoutesFollowRoles(t *testing.T) {
	cases := []struct {
		method, path string
		want         auth.Access
	}{
		{http.MethodGet, "/api/v1/admin/backup/runs", auth.AccessViewer},
		{http.MethodGet, "/api/v1/admin/backup/runs/r1/logs", auth.AccessViewer},
		{http.MethodGet, "/api/v1/admin/backup/backups", auth.AccessViewer},
		{http.MethodGet, "/api/v1/admin/backup/storage", auth.AccessViewer},
		{http.MethodPost, "/api/v1/admin/backup/runs", auth.AccessAdmin},
		{http.MethodPost, "/api/v1/admin/backup/runs/r1/cancel", auth.AccessAdmin},
		{http.MethodPost, "/api/v1/admin/backup/schedule/pause", auth.AccessAdmin},
		{http.MethodPut, "/api/v1/admin/backup/settings", auth.AccessAdmin},
		{http.MethodPost, "/api/v1/admin/backup/restore", auth.AccessAdmin},
		{http.MethodGet, "/api/v1/admin/backup/drive", auth.AccessViewer},
		{http.MethodPost, "/api/v1/admin/backup/drive/connect", auth.AccessAdmin},
		{http.MethodDelete, "/api/v1/admin/backup/drive", auth.AccessAdmin},
	}
	for _, tc := range cases {
		if got := auth.RequiredAccess(tc.method, tc.path); got != tc.want {
			t.Errorf("%s %s: access %d, want %d", tc.method, tc.path, got, tc.want)
		}
	}
}
