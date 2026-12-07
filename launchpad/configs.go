package main

// Named raw configurations: hand-written Flagsmith environment documents served verbatim.
//
// /start?config=default keeps translating the OpenFeature canonical flag set (document.go).
// /start?config=<name> instead loads <configs>/<name>.json, which IS an environment document --
// the exact payload the real Flagsmith API serves from GET /api/v1/environment-document/. It is
// there for Flagsmith-specific behaviour the canonical set cannot express: multivariate weights,
// percentage-split segments, segment override priority, identity overrides.
//
// "Verbatim" is meant literally. The document is decoded into a generic map (numbers kept as their
// JSON literals), never into the launchpad's own structs, so no field the launchpad does not know
// about is dropped or reshaped on its way to the Edge Proxy. The launchpad changes exactly two
// top-level fields, the same two it stamps on a translated document when it publishes one
// (publishLocked in main.go):
//
//   - `launchpad_revision`, which the readiness wait compares against the document the Edge Proxy
//     serves back from GET /api/v1/environment-document. A raw document has no changing-flag to
//     probe, and it does not need one: the revision proves which document the proxy evaluates.
//   - `updated_at`, which the Edge Proxy derives If-Modified-Since from, and which the Go engine
//     (local evaluation) refuses unless it is RFC 3339. See timestamp() in document.go.
//
// The one thing a raw document must already agree with is `api_key`: it has to be the testbed's
// client-side key. It is not rewritten, because it is evaluation input -- the engine hashes
// "<api_key>_<identifier>" for multivariate and percentage-split bucketing -- so a document that
// silently changed bucketing on load would defeat the purpose of hand-writing it.

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
)

const defaultConfig = "default"

// configNamePattern is the whole of what a config name may be. It is the path-traversal guard:
// no separators, no leading dot, so "..", "../x", "/etc/passwd" and "a/b" never reach the
// filesystem. The containment check in configPath is a second, independent guard.
var configNamePattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$`)

// loadConfig builds the document for a named configuration.
func (lp *launchpad) loadConfig(name string) (*environmentDocument, error) {
	if name == "" || name == defaultConfig {
		return buildDocument(lp.canonicalPath, clientSideKey)
	}
	path, err := configPath(lp.configDir, name)
	if err != nil {
		return nil, err
	}
	doc, err := loadRawDocument(path)
	if err != nil {
		return nil, fmt.Errorf("configuration %q: %w", name, err)
	}
	return doc, nil
}

// configPath resolves a config name to <dir>/<name>.json, refusing anything that is not a plain
// name or that does not exist.
func configPath(dir, name string) (string, error) {
	if !configNamePattern.MatchString(name) {
		return "", fmt.Errorf("%w %q: names are [A-Za-z0-9_-] only", errUnknownConfig, name)
	}
	base, err := filepath.Abs(dir)
	if err != nil {
		return "", err
	}
	path := filepath.Join(base, name+".json")
	if filepath.Dir(path) != base {
		return "", fmt.Errorf("%w %q", errUnknownConfig, name)
	}
	if fi, err := os.Stat(path); err != nil || !fi.Mode().IsRegular() {
		return "", fmt.Errorf("%w %q (available: %s)", errUnknownConfig, name,
			strings.Join(availableConfigs(base), ", "))
	}
	return path, nil
}

func availableConfigs(dir string) []string {
	names := []string{defaultConfig}
	matches, _ := filepath.Glob(filepath.Join(dir, "*.json"))
	for _, m := range matches {
		n := strings.TrimSuffix(filepath.Base(m), ".json")
		if configNamePattern.MatchString(n) && n != defaultConfig {
			names = append(names, n)
		}
	}
	sort.Strings(names[1:])
	return names
}

// loadRawDocument reads and validates a hand-written environment document. It is stamped when it
// is published, like every other document.
func loadRawDocument(path string) (*environmentDocument, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	raw, err := decodeJSON[map[string]any](b)
	if err != nil {
		return nil, fmt.Errorf("not a JSON object: %w", err)
	}
	if err := validateRawDocument(raw); err != nil {
		return nil, err
	}
	return &environmentDocument{raw: raw}, nil
}

// validateRawDocument checks only what the Edge Proxy and the SDK engines need to read the
// document at all. It is deliberately not a schema: everything else passes through untouched.
func validateRawDocument(raw map[string]any) error {
	if key, _ := raw["api_key"].(string); key != clientSideKey {
		return fmt.Errorf("api_key is %q, want the testbed's client-side key %q", raw["api_key"], clientSideKey)
	}
	if _, ok := raw["name"].(string); !ok {
		return errors.New("name: want a string")
	}
	project, ok := raw["project"].(map[string]any)
	if !ok {
		return errors.New("project: want an object")
	}
	segments, ok := project["segments"].([]any)
	if !ok {
		return errors.New("project.segments: want an array")
	}
	for i, s := range segments {
		seg, ok := s.(map[string]any)
		if !ok {
			return fmt.Errorf("project.segments[%d]: want an object", i)
		}
		if _, ok := seg["id"].(json.Number); !ok {
			return fmt.Errorf("project.segments[%d].id: want a number", i)
		}
		if _, ok := seg["rules"].([]any); !ok {
			return fmt.Errorf("project.segments[%d].rules: want an array", i)
		}
		if fs, present := seg["feature_states"]; present {
			if err := validateFeatureStates(fmt.Sprintf("project.segments[%d].feature_states", i), fs, false); err != nil {
				return err
			}
		}
	}
	if err := validateFeatureStates("feature_states", raw["feature_states"], true); err != nil {
		return err
	}
	if ov, present := raw["identity_overrides"]; present && ov != nil {
		list, ok := ov.([]any)
		if !ok {
			return errors.New("identity_overrides: want an array")
		}
		for i, o := range list {
			ovr, ok := o.(map[string]any)
			if !ok {
				return fmt.Errorf("identity_overrides[%d]: want an object", i)
			}
			if _, ok := ovr["identifier"].(string); !ok {
				return fmt.Errorf("identity_overrides[%d].identifier: want a string", i)
			}
			if err := validateFeatureStates(fmt.Sprintf("identity_overrides[%d].identity_features", i), ovr["identity_features"], false); err != nil {
				return err
			}
		}
	}
	return nil
}

func validateFeatureStates(where string, v any, environmentLevel bool) error {
	list, ok := v.([]any)
	if !ok {
		return fmt.Errorf("%s: want an array", where)
	}
	seen := map[string]bool{}
	for i, f := range list {
		fs, ok := f.(map[string]any)
		if !ok {
			return fmt.Errorf("%s[%d]: want an object", where, i)
		}
		feat, ok := fs["feature"].(map[string]any)
		if !ok {
			return fmt.Errorf("%s[%d].feature: want an object", where, i)
		}
		name, ok := feat["name"].(string)
		if !ok || name == "" {
			return fmt.Errorf("%s[%d].feature.name: want a non-empty string", where, i)
		}
		if _, ok := feat["id"].(json.Number); !ok {
			return fmt.Errorf("%s[%d].feature.id: want a number", where, i)
		}
		if _, ok := fs["enabled"].(bool); !ok {
			return fmt.Errorf("%s[%d].enabled: want a boolean", where, i)
		}
		if _, ok := fs["feature_state_value"]; !ok {
			return fmt.Errorf("%s[%d].feature_state_value: missing (use null for no value)", where, i)
		}
		if environmentLevel && isEnvironmentLevel(fs) {
			if seen[name] {
				return fmt.Errorf("%s: feature %q has two environment-level states", where, name)
			}
			seen[name] = true
		}
	}
	return nil
}

// isEnvironmentLevel reports whether a feature state is the environment default rather than a
// segment override (which carries a feature_segment).
func isEnvironmentLevel(fs map[string]any) bool {
	return fs["feature_segment"] == nil
}

// environmentFeatureState finds the environment-level state of a feature in a raw document.
func (d *environmentDocument) environmentFeatureState(name string) map[string]any {
	list, _ := d.raw["feature_states"].([]any)
	for _, f := range list {
		fs, _ := f.(map[string]any)
		if fs == nil || !isEnvironmentLevel(fs) {
			continue
		}
		if feat, _ := fs["feature"].(map[string]any); feat != nil && feat["name"] == name {
			return fs
		}
	}
	return nil
}

func (d *environmentDocument) rawValue(name string) (any, bool) {
	fs := d.environmentFeatureState(name)
	if fs == nil {
		return nil, false
	}
	return fs["feature_state_value"], true
}

func (d *environmentDocument) rawSetValue(name string, value any) bool {
	fs := d.environmentFeatureState(name)
	if fs == nil {
		return false
	}
	fs["feature_state_value"] = value
	return true
}

func (d *environmentDocument) rawClone() *environmentDocument {
	b, err := json.Marshal(d.raw)
	if err != nil {
		panic(fmt.Sprintf("re-encoding a decoded document: %v", err))
	}
	raw, err := decodeJSON[map[string]any](b)
	if err != nil {
		panic(fmt.Sprintf("re-decoding an encoded document: %v", err))
	}
	return &environmentDocument{raw: raw, UpdatedAt: d.UpdatedAt, Revision: d.Revision}
}

// MarshalJSON serves a raw document as the map it was loaded into, with the publish stamps
// (updated_at, launchpad_revision) laid over its top level, and a translated (canonical) document
// exactly as its struct describes it.
//
// The stamps go into a shallow copy, so the raw map itself is never written to here.
func (d *environmentDocument) MarshalJSON() ([]byte, error) {
	if d.raw != nil {
		out := make(map[string]any, len(d.raw)+2)
		for k, v := range d.raw {
			out[k] = v
		}
		out["updated_at"] = d.UpdatedAt
		out["launchpad_revision"] = d.Revision
		return json.Marshal(out)
	}
	type plain environmentDocument // drops this method, so no recursion
	return json.Marshal((*plain)(d))
}

// handleChangeFlag is POST /change?flag=<name>&value=<json>: set one feature's environment-level
// feature_state_value in the current document, then return only once the proxy serves it.
//
// value is a JSON literal, so the type is explicit: value=%22on%22 is the string "on", value=42 the
// integer 42, value=true the boolean. Segment and identity overrides of the feature are untouched.
//
// It publishes through lp.update like every other state change, so the new document is a copy and
// a concurrent read of the old one never sees a half-applied change.
func (lp *launchpad) handleChangeFlag(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	name := q.Get("flag")
	if name == "" {
		writeError(w, http.StatusBadRequest, errors.New("flag: want a feature name"))
		return
	}
	if !q.Has("value") {
		writeError(w, http.StatusBadRequest, errors.New(`value: required, as a JSON literal (e.g. value=%22on%22, value=42, value=true)`))
		return
	}
	value, err := decodeJSON[any]([]byte(q.Get("value")))
	if err != nil {
		writeError(w, http.StatusBadRequest, fmt.Errorf("value: not a JSON literal (strings need quotes): %w", err))
		return
	}

	snap, err := lp.update(func(cur *environmentDocument) (*environmentDocument, error) {
		if err := lp.mutable(cur); err != nil {
			return nil, err
		}
		doc := cur.clone()
		if !doc.setValue(name, value) {
			return nil, fmt.Errorf("%w: %q has no environment-level feature state in the current document", errUnknownFlag, name)
		}
		return doc, nil
	})
	if err != nil {
		writeError(w, statusFor(err), err)
		return
	}
	if err := lp.awaitServed(snap); err != nil {
		writeError(w, http.StatusInternalServerError, err)
		return
	}
	w.WriteHeader(http.StatusOK)
}

// decodeJSON decodes exactly one JSON value, keeping numbers as their literals so 1, 1.0 and 1e0
// survive a round trip unchanged.
func decodeJSON[T any](b []byte) (T, error) {
	var v T
	dec := json.NewDecoder(bytes.NewReader(b))
	dec.UseNumber()
	if err := dec.Decode(&v); err != nil {
		return v, err
	}
	if _, err := dec.Token(); err != io.EOF {
		return v, errors.New("trailing data after JSON value")
	}
	return v, nil
}
