package dto

import (
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// QueueSettingResponse is one setting in its unit, with what the admin web needs to draw and check its field.
type QueueSettingResponse struct {
	Key     string                  `json:"key"`
	Group   model.QueueSettingGroup `json:"group"`
	Unit    model.QueueUnit         `json:"unit"`
	Min     float64                 `json:"min"`
	Max     float64                 `json:"max"`
	Default float64                 `json:"default"`
	Value   float64                 `json:"value"`
}

// QueueSettingsResponse lists the queue settings of one source in display order.
type QueueSettingsResponse struct {
	Source model.Source `json:"source"`
	// Revision is zero until the first save and must be sent back when saving.
	Revision  int64                  `json:"revision"`
	UpdatedAt *time.Time             `json:"updated_at"`
	Settings  []QueueSettingResponse `json:"settings"`
}

// NewQueueSettingsResponse maps the settings of a source to the public wire shape.
func NewQueueSettingsResponse(view model.QueueSettingsView) QueueSettingsResponse {
	response := QueueSettingsResponse{Source: view.Source, Revision: view.Revision, UpdatedAt: view.UpdatedAt}
	for _, field := range model.QueueSettingFields(view.Source) {
		response.Settings = append(response.Settings, QueueSettingResponse{Key: field.Key, Group: field.Group, Unit: field.Unit,
			Min: field.Min, Max: field.Max, Default: field.Value(view.Defaults), Value: field.Value(view.Current)})
	}
	return response
}

// SaveQueueSettingsRequest replaces the values an admin changed, keyed by setting.
type SaveQueueSettingsRequest struct {
	ExpectedRevision *int64             `json:"expected_revision"`
	Values           map[string]float64 `json:"values"`
}

// Decode returns the expected revision and the values, or a ValidationError for a missing field.
func (r SaveQueueSettingsRequest) Decode() (int64, map[string]float64, error) {
	if r.ExpectedRevision == nil || *r.ExpectedRevision < 0 {
		return 0, nil, model.NewValidationError("expected_revision", "is required and must be non-negative")
	}
	if r.Values == nil {
		return 0, nil, model.NewValidationError("values", "is required")
	}
	return *r.ExpectedRevision, r.Values, nil
}
