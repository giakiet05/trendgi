package model

import (
	"errors"
	"testing"

	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

func TestTransition(t *testing.T) {
	cases := []struct {
		status Status
		action string
		want   Status
		ok     bool
	}{
		{StatusPending, ActionApprove, StatusApproved, true},
		{StatusPending, ActionReject, StatusRejected, true},
		{StatusPending, "pause", StatusPending, false},
		{StatusApproved, ActionApprove, StatusApproved, false},
		{StatusApproved, ActionReject, StatusApproved, false},
		{StatusRejected, ActionApprove, StatusRejected, false},
		{StatusRejected, ActionReject, StatusRejected, false},
	}
	for _, tc := range cases {
		got, err := Transition(tc.status, tc.action)
		if got != tc.want || (err == nil) != tc.ok || (err != nil && !errors.Is(err, ErrDecisionConflict)) {
			t.Errorf("Transition(%s, %s) = %s, %v", tc.status, tc.action, got, err)
		}
	}
}

func TestValidateListOptions(t *testing.T) {
	valid := ListOptions{Status: StatusPending, PageNumber: 1, PageSize: 20}
	if err := ValidateListOptions(valid); err != nil {
		t.Fatalf("valid options rejected: %v", err)
	}
	if err := ValidateListOptions(ListOptions{PageNumber: 1, PageSize: 20}); err != nil {
		t.Fatalf("empty status rejected: %v", err)
	}
	for field, options := range map[string]ListOptions{
		"filter[status]": {Status: "DONE", PageNumber: 1, PageSize: 20},
		"page[number]":   {PageNumber: 0, PageSize: 20},
		"page[size]":     {PageNumber: 1, PageSize: 101},
	} {
		var validation *ValidationError
		if err := ValidateListOptions(options); !errors.As(err, &validation) || validation.Field != field {
			t.Errorf("%s: got %v", field, err)
		}
	}
}

func TestValidateSources(t *testing.T) {
	if err := ValidateSources([]scrapermodel.Source{scrapermodel.SourceThreads, scrapermodel.SourceTikTok, scrapermodel.SourceYouTube}); err != nil {
		t.Fatalf("valid sources rejected: %v", err)
	}
	for _, sources := range [][]scrapermodel.Source{
		nil,
		{scrapermodel.SourceNews},
		{"instagram"},
		{scrapermodel.SourceThreads, scrapermodel.SourceThreads},
	} {
		var validation *ValidationError
		if err := ValidateSources(sources); !errors.As(err, &validation) || validation.Field != "sources" {
			t.Errorf("%v: got %v", sources, err)
		}
	}
}
