package archivewire

import (
	"testing"
	"time"
)

// validSettings passes Settings.Validate.
var validSettings = Settings{RetentionDaily: 7, RetentionWeekly: 4, MediaHotDays: 30, Timezone: "Asia/Ho_Chi_Minh"}

func TestCommandValidate(t *testing.T) {
	backup := "trend_detection-20261126T193000Z.archive.gz"
	from, to := time.Date(2026, 11, 2, 0, 0, 0, 0, time.UTC), time.Date(2026, 11, 1, 0, 0, 0, 0, time.UTC)
	cases := []struct {
		name    string
		command Command
		ok      bool
	}{
		{"backup steps", Command{CommandID: "a", Steps: BackupSteps, Settings: validSettings}, true},
		{"restore mongo", Command{CommandID: "a", Steps: []StepType{StepRestoreMongo}, Settings: validSettings, Restore: &RestoreParams{Backup: backup}}, true},
		{"no id", Command{Steps: BackupSteps, Settings: validSettings}, false},
		{"no steps", Command{CommandID: "a", Settings: validSettings}, false},
		{"unknown step", Command{CommandID: "a", Steps: []StepType{"DROP"}, Settings: validSettings}, false},
		{"out of order", Command{CommandID: "a", Steps: []StepType{StepBackupMongo, StepMeasure}, Settings: validSettings}, false},
		{"duplicate", Command{CommandID: "a", Steps: []StepType{StepMeasure, StepMeasure}, Settings: validSettings}, false},
		{"mixed", Command{CommandID: "a", Steps: []StepType{StepBackupMongo, StepRestoreMedia}, Settings: validSettings}, false},
		{"restore without backup", Command{CommandID: "a", Steps: []StepType{StepRestoreMongo}, Settings: validSettings}, false},
		{"path traversal", Command{CommandID: "a", Steps: []StepType{StepRestoreMongo}, Settings: validSettings, Restore: &RestoreParams{Backup: "../x-20261126T193000Z.archive.gz"}}, false},
		{"reversed range", Command{CommandID: "a", Steps: []StepType{StepRestoreMedia}, Settings: validSettings, Restore: &RestoreParams{From: &from, To: &to}}, false},
		{"bad settings", Command{CommandID: "a", Steps: BackupSteps, Settings: Settings{RetentionDaily: 7, MediaHotDays: 30}}, false},
	}
	for _, tc := range cases {
		if err := tc.command.Validate(); (err == nil) != tc.ok {
			t.Errorf("%s: err = %v, want ok=%v", tc.name, err, tc.ok)
		}
	}
}

func TestBackupNameRoundTrip(t *testing.T) {
	at := time.Date(2026, 11, 27, 2, 30, 5, 0, time.FixedZone("ICT", 7*3600))
	name := BackupName("trend_detection", at)
	if name != "trend_detection-20261126T193005Z.archive.gz" {
		t.Fatalf("name = %s", name)
	}
	database, parsed, ok := ParseBackupName(name)
	if !ok || database != "trend_detection" || !parsed.Equal(at) {
		t.Fatalf("parse = %s %v %v", database, parsed, ok)
	}
	for _, bad := range []string{"x.archive.gz", "a/b-20261126T193005Z.archive.gz", "db-20261126T193005Z.archive.gz.sha256"} {
		if _, _, ok := ParseBackupName(bad); ok {
			t.Errorf("accepted %q", bad)
		}
	}
}
