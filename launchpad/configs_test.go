package main

import (
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"reflect"
	"strconv"
	"strings"
	"testing"
	"time"
)

const exampleConfig = "multivariate-segments"

func readExample(t *testing.T) map[string]any {
	t.Helper()
	b, err := os.ReadFile(filepath.Join("..", "configs", exampleConfig+".json"))
	if err != nil {
		t.Fatal(err)
	}
	m, err := decodeJSON[map[string]any](b)
	if err != nil {
		t.Fatal(err)
	}
	return m
}

func writeConfigFile(t *testing.T, dir, name string, doc map[string]any) {
	t.Helper()
	b, err := json.Marshal(doc)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, name+".json"), b, 0o644); err != nil {
		t.Fatal(err)
	}
}

// installConfig makes doc available to the testbed as /start?config=<name>.
func (tb *testbed) installConfig(t *testing.T, name string, doc map[string]any) {
	t.Helper()
	writeConfigFile(t, tb.lp.configDir, name, doc)
}

// servedDocument is the environment document the (fake) proxy currently holds, numbers kept as
// literals.
func (tb *testbed) servedDocument(t *testing.T) map[string]any {
	t.Helper()
	body, err := tb.lp.proxy.get("/api/v1/environment-document")
	if err != nil {
		t.Fatal(err)
	}
	m, err := decodeJSON[map[string]any](body)
	if err != nil {
		t.Fatal(err)
	}
	return m
}

func fs(m map[string]any, i int) map[string]any {
	return m["feature_states"].([]any)[i].(map[string]any)
}

// envValue is a feature's environment-level feature_state_value in a raw document.
func envValue(t *testing.T, doc map[string]any, name string) any {
	t.Helper()
	for _, f := range doc["feature_states"].([]any) {
		fs := f.(map[string]any)
		if fs["feature_segment"] == nil && fs["feature"].(map[string]any)["name"] == name {
			return fs["feature_state_value"]
		}
	}
	t.Fatalf("no environment-level %s", name)
	return nil
}

func TestLoadConfigDefaultIsCanonicalTranslation(t *testing.T) {
	lp := &launchpad{canonicalPath: canonicalFixture, configDir: "../configs"}
	for _, name := range []string{"", defaultConfig} {
		doc, err := lp.loadConfig(name)
		if err != nil {
			t.Fatalf("loadConfig(%q): %v", name, err)
		}
		if doc.raw != nil {
			t.Fatalf("loadConfig(%q) produced a raw document", name)
		}
		if _, ok := doc.value(changingFlag); !ok {
			t.Fatalf("loadConfig(%q): no %s", name, changingFlag)
		}
	}
}

// The example must load, and must be published exactly as written apart from the two stamps every
// published document carries: updated_at and launchpad_revision.
func TestRawDocumentIsPublishedVerbatim(t *testing.T) {
	lp := &launchpad{configDir: "../configs"}
	doc, err := lp.loadConfig(exampleConfig)
	if err != nil {
		t.Fatal(err)
	}
	lp.mu.Lock()
	snap, err := lp.publishLocked(doc)
	lp.mu.Unlock()
	if err != nil {
		t.Fatal(err)
	}
	got, err := decodeJSON[map[string]any](snap.body)
	if err != nil {
		t.Fatal(err)
	}
	want := readExample(t)

	if got["updated_at"] == want["updated_at"] || got["updated_at"] != doc.UpdatedAt {
		t.Fatalf("updated_at %v was not stamped (file has %v, document %q)", got["updated_at"], want["updated_at"], doc.UpdatedAt)
	}
	assertRFC3339(t, "updated_at", doc.UpdatedAt)
	if got["launchpad_revision"] != json.Number("1") || doc.Revision != 1 {
		t.Fatalf("launchpad_revision %v, document revision %d, want 1", got["launchpad_revision"], doc.Revision)
	}
	delete(got, "updated_at")
	delete(got, "launchpad_revision")
	delete(want, "updated_at")
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("raw document was not served verbatim\n got: %s", snap.body)
	}
	// Number literals survive: 20 stays 20, not 20.0 or "20".
	if !strings.Contains(string(snap.body), `"percentage_allocation":20}`) {
		t.Fatalf("number literal not preserved: %s", snap.body)
	}
	// Publishing never writes the stamps into the loaded map itself.
	if _, ok := doc.raw["launchpad_revision"]; ok {
		t.Fatal("publishing wrote launchpad_revision into the raw map")
	}
}

func TestConfigPathRejectsTraversalAndUnknownNames(t *testing.T) {
	root := t.TempDir()
	dir := filepath.Join(root, "configs")
	if err := os.Mkdir(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	doc := readExample(t)
	writeConfigFile(t, root, "outside", doc) // a valid document one level up
	writeConfigFile(t, dir, "inside", doc)
	if err := os.Mkdir(filepath.Join(dir, "subdir.json"), 0o755); err != nil {
		t.Fatal(err)
	}

	for _, name := range []string{
		"../outside", "..", ".", "../configs/inside", "/etc/passwd", "a/b", `a\b`,
		".hidden", "inside.json", "inside%2f..", "inside\x00", "nope", "subdir",
		strings.Repeat("a", 200),
	} {
		_, err := configPath(dir, name)
		if !errors.Is(err, errUnknownConfig) {
			t.Errorf("configPath(%q) = %v, want errUnknownConfig", name, err)
		}
	}
	if _, err := configPath(dir, "inside"); err != nil {
		t.Fatalf("configPath(inside): %v", err)
	}
	_, err := configPath(dir, "nope")
	if err == nil || !strings.Contains(err.Error(), "available: default, inside") {
		t.Fatalf("unknown-name error should list available configs, got %v", err)
	}
}

func TestValidateRawDocument(t *testing.T) {
	cases := map[string]func(m map[string]any){
		"wrong api_key":          func(m map[string]any) { m["api_key"] = "someone-elses-key" },
		"no name":                func(m map[string]any) { delete(m, "name") },
		"no project":             func(m map[string]any) { delete(m, "project") },
		"no segments":            func(m map[string]any) { delete(m["project"].(map[string]any), "segments") },
		"no feature_states":      func(m map[string]any) { delete(m, "feature_states") },
		"feature without name":   func(m map[string]any) { delete(fs(m, 0)["feature"].(map[string]any), "name") },
		"enabled not bool":       func(m map[string]any) { fs(m, 0)["enabled"] = "yes" },
		"no feature_state_value": func(m map[string]any) { delete(fs(m, 0), "feature_state_value") },
		"duplicate env state": func(m map[string]any) {
			m["feature_states"] = append(m["feature_states"].([]any), fs(m, 0))
		},
		"bad segment override": func(m map[string]any) {
			seg := m["project"].(map[string]any)["segments"].([]any)[0].(map[string]any)
			seg["feature_states"] = "nope"
		},
		"bad identity override": func(m map[string]any) {
			m["identity_overrides"].([]any)[0].(map[string]any)["identity_features"] = nil
		},
	}
	if err := validateRawDocument(readExample(t)); err != nil {
		t.Fatalf("example config: %v", err)
	}
	for name, mutate := range cases {
		m := readExample(t)
		mutate(m)
		if err := validateRawDocument(m); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}

	dir := t.TempDir()
	for name, body := range map[string]string{
		"array":    `[]`,
		"trailing": `{"a":1} {"b":2}`,
		"garbage":  `{`,
	} {
		path := filepath.Join(dir, name+".json")
		if err := os.WriteFile(path, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
		if _, err := loadRawDocument(path); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}

// TestRawConfigStartChangeReset drives a raw configuration through the control API. The testbed's
// fake proxy lags the launchpad by a poll, so every assertion on what it serves also checks that
// the endpoint waited for the published revision.
func TestRawConfigStartChangeReset(t *testing.T) {
	tb := newTestbed(t)
	tb.installConfig(t, exampleConfig, readExample(t))
	second := readExample(t)
	fs(second, 1)["feature_state_value"] = "second-config"
	tb.installConfig(t, "second", second)

	mustPost(t, tb, "/start?config="+exampleConfig)
	served := tb.servedDocument(t)
	if got := envValue(t, served, "split-flag"); got != "outside-split" {
		t.Fatalf("after /start proxy serves split-flag=%v", got)
	}
	if served["identity_overrides"] == nil {
		t.Fatal("after /start the proxy is not serving the raw document")
	}

	// /change?flag= sets the environment-level value, typed by its JSON literal, and returns only
	// once the proxy serves it.
	for _, tc := range []struct {
		value string
		want  any
	}{
		{`"changed"`, "changed"},
		{`42`, json.Number("42")},
		{`true`, true},
	} {
		rev := tb.revision()
		mustPost(t, tb, "/change?flag=split-flag&value="+url.QueryEscape(tc.value))
		served := tb.servedDocument(t)
		if got := envValue(t, served, "split-flag"); !reflect.DeepEqual(got, tc.want) {
			t.Fatalf("after /change value=%s proxy serves %#v", tc.value, got)
		}
		if got := served["launchpad_revision"]; got != json.Number(strconv.FormatUint(rev+1, 10)) {
			t.Fatalf("after /change value=%s proxy serves revision %v, want %d", tc.value, got, rev+1)
		}
		// The segment override of the same feature is untouched.
		seg := served["project"].(map[string]any)["segments"].([]any)[0].(map[string]any)
		if got := seg["feature_states"].([]any)[0].(map[string]any)["feature_state_value"]; got != "inside-split" {
			t.Fatalf("segment override changed to %v", got)
		}
	}

	for target, want := range map[string]int{
		"/change?flag=no-such-flag&value=1":  http.StatusNotFound,
		"/change?flag=segment-flag&value=1x": http.StatusBadRequest, // not one JSON value
		"/change?flag=split-flag&value=bar":  http.StatusBadRequest, // unquoted string
		"/change?flag=split-flag":            http.StatusBadRequest,
		"/change?flag=&value=1":              http.StatusBadRequest,
		"/change":                            http.StatusConflict, // no changing-flag in this document
	} {
		code, body := tb.post(t, target)
		var e struct {
			Message string `json:"message"`
		}
		if code != want || json.Unmarshal([]byte(body), &e) != nil || e.Message == "" {
			t.Errorf("%s: %d %s, want %d with an Error message", target, code, body, want)
		}
	}

	// /reset goes back to the config last started, not to default.
	mustPost(t, tb, "/reset")
	if got := envValue(t, tb.servedDocument(t), "split-flag"); got != "outside-split" {
		t.Fatalf("after /reset proxy serves split-flag=%v", got)
	}

	// Start a different config; /reset now returns to that one.
	mustPost(t, tb, "/start?config=second")
	mustPost(t, tb, `/change?flag=split-flag&value=%22x%22`)
	mustPost(t, tb, "/reset")
	if got := envValue(t, tb.servedDocument(t), "split-flag"); got != "second-config" {
		t.Fatalf("after /reset proxy serves split-flag=%v, want second-config", got)
	}
}

// /change?flag= also works on the canonical document, and leaves the published original (and the
// baseline the next /reset restores) alone.
func TestChangeFlagOnCanonicalDocumentIsCopyOnWrite(t *testing.T) {
	tb := newTestbed(t)
	mustPost(t, tb, "/start")
	before := tb.lp.snapshot().doc

	mustPost(t, tb, `/change?flag=string-flag&value=%22changed%22`)
	if v := tb.served(t, "string-flag"); v != "changed" {
		t.Fatalf("proxy serves string-flag=%v", v)
	}
	if v, _ := before.value("string-flag"); v == "changed" {
		t.Fatal("/change mutated the previous document in place")
	}
	mustPost(t, tb, "/reset")
	if v := tb.served(t, "string-flag"); v == "changed" {
		t.Fatal("/reset did not restore string-flag")
	}
}

// TestRawStartWaitsForRevision checks that /start of a raw configuration fails, rather than
// returning 200, when the proxy never picks the document up.
func TestRawStartWaitsForRevision(t *testing.T) {
	tb := newTestbed(t)
	tb.installConfig(t, exampleConfig, readExample(t))
	mustPost(t, tb, "/start")
	tb.proxy.frozen.Store(true)
	tb.lp.probeTimeout = 300 * time.Millisecond
	if code, body := tb.post(t, "/start?config="+exampleConfig); code != http.StatusInternalServerError {
		t.Fatalf("/start with a stuck proxy: %d %s, want 500", code, body)
	}
}
