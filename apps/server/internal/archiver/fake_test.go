package archiver

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/archivewire"
)

// fakeTools simulates rclone (on an in-memory remote), mongodump and mongorestore.
type fakeTools struct {
	mu       sync.Mutex
	remote   map[string][]byte
	modTimes map[string]time.Time
	calls    []Command
	dump     []byte
	// corruptUploads changes uploaded content, to exercise checksum verification.
	corruptUploads bool
	restoreSummary string
	fail           map[string]error
	deletedList    string
}

// newFakeTools returns tools with an empty remote.
func newFakeTools() *fakeTools {
	return &fakeTools{remote: map[string][]byte{}, modTimes: map[string]time.Time{}, dump: []byte("mongodump archive bytes"), fail: map[string]error{}}
}

// subcommand returns the rclone verb or the tool name.
func subcommand(command Command) string {
	if command.Name == "rclone" {
		return command.Args[0]
	}
	return command.Name
}

// Run simulates one command.
func (f *fakeTools) Run(_ context.Context, command Command) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.calls = append(f.calls, command)
	if err := f.fail[subcommand(command)]; err != nil {
		return err
	}
	switch subcommand(command) {
	case "mongodump":
		_, err := command.Stdout.Write(f.dump)
		return err
	case "mongorestore":
		_, err := io.WriteString(command.Stderr, f.restoreSummary)
		return err
	case "copyto":
		source, destination := command.Args[1], command.Args[2]
		if data, ok := f.remote[source]; ok {
			return os.WriteFile(destination, data, 0o600)
		}
		data, err := os.ReadFile(source) // #nosec G304 -- test fixture path
		if err != nil {
			return err
		}
		if f.corruptUploads {
			data = append(data, 'x')
		}
		f.remote[destination] = data
		f.modTimes[destination] = time.Now()
		return nil
	case "cat":
		data, ok := f.remote[command.Args[1]]
		if !ok {
			return errors.New("rclone failed: object not found")
		}
		_, err := command.Stdout.Write(data)
		return err
	case "rcat":
		data, err := io.ReadAll(command.Stdin)
		f.remote[command.Args[1]] = data
		return err
	case "deletefile":
		delete(f.remote, command.Args[1])
		return nil
	case "lsjson":
		return f.lsjson(command)
	case "size":
		var count, total int64
		prefix := command.Args[1]
		for path, data := range f.remote {
			if strings.HasPrefix(path, prefix) {
				count++
				total += int64(len(data))
			}
		}
		return json.NewEncoder(command.Stdout).Encode(map[string]int64{"count": count, "bytes": total})
	case "copy":
		_, err := io.WriteString(command.Stderr, `{"level":"info","msg":"Copied (new)","object":"a"}`+"\n"+`{"level":"info","msg":"Copied (new)","object":"b"}`+"\n")
		return err
	case "check":
		return nil
	case "delete":
		data, err := os.ReadFile(command.Args[3]) // #nosec G304 -- test fixture path
		f.deletedList = string(data)
		return err
	}
	return fmt.Errorf("unexpected command %s", command)
}

// lsjson lists remote objects directly below (or recursively below) a folder.
func (f *fakeTools) lsjson(command Command) error {
	dir := strings.TrimSuffix(command.Args[1], "/") + "/"
	recursive := false
	for _, arg := range command.Args {
		recursive = recursive || arg == "--recursive"
	}
	objects := []Object{}
	for path, data := range f.remote {
		rest, ok := strings.CutPrefix(path, dir)
		if !ok || (!recursive && strings.Contains(rest, "/")) {
			continue
		}
		name := rest[strings.LastIndex(rest, "/")+1:]
		objects = append(objects, Object{Path: rest, Name: name, Size: int64(len(data)), ModTime: f.modTimes[path]})
	}
	sort.Slice(objects, func(i, j int) bool { return objects[i].Path < objects[j].Path })
	return json.NewEncoder(command.Stdout).Encode(objects)
}

// verbs returns the subcommands run so far.
func (f *fakeTools) verbs() []string {
	f.mu.Lock()
	defer f.mu.Unlock()
	verbs := make([]string, 0, len(f.calls))
	for _, call := range f.calls {
		verbs = append(verbs, subcommand(call))
	}
	return verbs
}

// fakeStore is an in-memory Store.
type fakeStore struct {
	protected map[string]bool
	saved     []archivewire.StorageStats
}

// MongoSize returns a fixed measurement.
func (s *fakeStore) MongoSize(context.Context) (archivewire.MongoSize, error) {
	return archivewire.MongoSize{StorageBytes: 100, DataBytes: 300, Collections: []archivewire.CollectionSize{{Name: "items", StorageBytes: 100}}}, nil
}

// ProtectedMediaKeys returns the configured keys.
func (s *fakeStore) ProtectedMediaKeys(context.Context) (map[string]bool, error) {
	return s.protected, nil
}

// SaveStorageStats records the measurement.
func (s *fakeStore) SaveStorageStats(_ context.Context, stats archivewire.StorageStats) error {
	s.saved = append(s.saved, stats)
	return nil
}

// memorySink keeps job lines.
type memorySink struct {
	mu    sync.Mutex
	lines []string
}

// Log records "<step> <level> <message>".
func (m *memorySink) Log(_ context.Context, _ string, step archivewire.StepType, level, message string, _ map[string]any) {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.lines = append(m.lines, strings.TrimSpace(string(step)+" "+level+" "+message))
}
