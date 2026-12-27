package handler_test

import (
	"context"
	"encoding/json"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/http/handler"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/http/router"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/gin-gonic/gin"
)

// queueControl answers settings requests from memory.
type queueControl struct {
	revision int64
	values   map[string]float64
}

func (q *queueControl) Resume(context.Context, model.Source) error { return nil }

func (q *queueControl) GetSettings(_ context.Context, source model.Source) (model.QueueSettingsView, error) {
	defaults := model.DefaultQueueSettings(source)
	current, err := defaults.With(source, q.values)
	return model.QueueSettingsView{Source: source, Defaults: defaults, Current: current, Revision: q.revision}, err
}

func (q *queueControl) SaveSettings(ctx context.Context, source model.Source, expected int64, values map[string]float64) (model.QueueSettingsView, error) {
	if expected != q.revision {
		return model.QueueSettingsView{}, model.ErrConfigRevisionConflict
	}
	if _, err := model.DefaultQueueSettings(source).With(source, values); err != nil {
		return model.QueueSettingsView{}, err
	}
	q.revision, q.values = q.revision+1, values
	return q.GetSettings(ctx, source)
}

// TestQueueSettingsHTTP reads and saves settings and maps refused requests to their status codes.
func TestQueueSettingsHTTP(t *testing.T) {
	h, err := handler.NewQueueHandler(&queueControl{}, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatal(err)
	}
	gin.SetMode(gin.ReleaseMode)
	engine := gin.New()
	if err := router.RegisterQueueRoutes(engine.Group("/:source"), h); err != nil {
		t.Fatal(err)
	}
	send := func(method, body string) *httptest.ResponseRecorder {
		request := httptest.NewRequest(method, "/facebook/queue/settings", strings.NewReader(body))
		request.Header.Set("Content-Type", "application/json")
		response := httptest.NewRecorder()
		engine.ServeHTTP(response, request)
		return response
	}
	value := func(response *httptest.ResponseRecorder) (int64, float64, float64) {
		var body struct {
			Data struct {
				Revision int64 `json:"revision"`
				Settings []struct {
					Key string  `json:"key"`
					D   float64 `json:"default"`
					V   float64 `json:"value"`
				} `json:"settings"`
			} `json:"data"`
		}
		if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil {
			t.Fatal(err)
		}
		for _, setting := range body.Data.Settings {
			if setting.Key == "targets_per_day" {
				return body.Data.Revision, setting.D, setting.V
			}
		}
		t.Fatalf("targets_per_day missing in %s", response.Body)
		return 0, 0, 0
	}
	if revision, standard, current := value(send(http.MethodGet, "")); revision != 0 || standard != 600 || current != 600 {
		t.Fatalf("fresh = %d, %v, %v", revision, standard, current)
	}
	if revision, standard, current := value(send(http.MethodPut, `{"expected_revision":0,"values":{"targets_per_day":900}}`)); revision != 1 || standard != 600 || current != 900 {
		t.Fatalf("saved = %d, %v, %v", revision, standard, current)
	}
	for body, status := range map[string]int{
		`{"expected_revision":0,"values":{}}`:                      http.StatusConflict,
		`{"expected_revision":1,"values":{"targets_per_day":-1}}`:  http.StatusUnprocessableEntity,
		`{"expected_revision":1}`:                                  http.StatusUnprocessableEntity,
		`{"values":{}}`:                                            http.StatusUnprocessableEntity,
		`{"expected_revision":1,"values":{"targets_per_day":"x"}}`: http.StatusUnprocessableEntity,
		`{"expected_revision":1,"values":{},"other":1}`:            http.StatusUnprocessableEntity,
	} {
		if response := send(http.MethodPut, body); response.Code != status {
			t.Errorf("%s = %d %s, want %d", body, response.Code, response.Body, status)
		}
	}
}
