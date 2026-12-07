package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

func TestTranslateValue(t *testing.T) {
	tests := []struct {
		name string
		raw  string
		want any
	}{
		{"boolean true", `true`, true},
		{"boolean false is a value", `false`, false},
		{"string", `"hi"`, "hi"},
		{"empty string is a value", `""`, ""},
		{"integer", `10`, int64(10)},
		{"integer zero is a value", `0`, int64(0)},
		{"negative integer", `-7`, int64(-7)},
		{"max int32", `2147483647`, int64(2147483647)},
		{"max safe integer stays exact", `9007199254740991`, int64(9007199254740991)},
		{"float becomes its literal", `0.5`, "0.5"},
		{"integral float stays a float literal", `10.0`, "10.0"},
		{"exponent is a float", `1e3`, "1e3"},
		{"null", `null`, nil},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			got, err := translateValue(json.RawMessage(tt.raw))
			if err != nil {
				t.Fatalf("translateValue(%s): %v", tt.raw, err)
			}
			if !reflect.DeepEqual(got, tt.want) {
				t.Errorf("translateValue(%s) = %#v, want %#v", tt.raw, got, tt.want)
			}
		})
	}
}

func TestTranslateValueObjectBecomesJSONString(t *testing.T) {
	for _, raw := range []string{
		`{"showImages":true,"title":"Check out these pics!","imagesPerPage":100}`,
		`[1,"two",{"three":3.0}]`,
	} {
		got, err := translateValue(json.RawMessage(raw))
		if err != nil {
			t.Fatalf("translateValue(%s): %v", raw, err)
		}
		s, ok := got.(string)
		if !ok {
			t.Fatalf("translateValue(%s) = %T, want string", raw, got)
		}
		assertSameJSON(t, s, raw)
	}
}

func TestTranslateValueRejectsIntegerOverflow(t *testing.T) {
	if _, err := translateValue(json.RawMessage(`99999999999999999999`)); err == nil {
		t.Fatal("want an error for an integer that does not fit int64")
	}
}

// TestBuildDocumentCanonical pins the translation of every flag in the canonical set: the value
// Flagsmith stores for its defaultVariant, in Flagsmith's type, and whether it is enabled.
func TestBuildDocumentCanonical(t *testing.T) {
	doc, err := buildDocument(canonicalFixture, clientSideKey)
	if err != nil {
		t.Fatal(err)
	}

	want := map[string]struct {
		value   any
		enabled bool
	}{
		"boolean-flag":          {true, true},
		"string-flag":           {"hi", true},
		"integer-flag":          {int64(10), true},
		"float-flag":            {"0.5", true},
		"large-integer-flag":    {int64(2147483647), true},
		"huge-integer-flag":     {int64(9007199254740991), true},
		"integral-float-flag":   {"10.0", true},
		"boolean-zero-flag":     {false, true},
		"integer-zero-flag":     {int64(0), true},
		"string-zero-flag":      {"", true},
		"wrong-flag":            {"uno", true},
		"disabled-boolean-flag": {true, false},
		"disabled-string-flag":  {"hi", false},
		"disabled-integer-flag": {int64(10), false},
		"disabled-float-flag":   {"0.5", false},
		"targeting-key-flag":    {"miss", true},
		"changing-flag":         {"foo", true},
	}

	var canonical canonicalFile
	b, _ := os.ReadFile(canonicalFixture)
	if err := json.Unmarshal(b, &canonical); err != nil {
		t.Fatal(err)
	}
	// object-flag is checked separately; everything else must be in the table, so a flag added
	// to the canonical set fails here until its translation is pinned.
	if got, wantN := len(doc.FeatureStates), len(canonical.Flags); got != wantN {
		t.Errorf("document has %d feature states, canonical set has %d flags", got, wantN)
	}

	ids := map[int]string{}
	for _, fs := range doc.FeatureStates {
		name := fs.Feature.Name
		if _, ok := canonical.Flags[name]; !ok {
			t.Errorf("feature %q is not in the canonical set", name)
		}
		if other, dup := ids[fs.Feature.ID]; dup {
			t.Errorf("feature id %d used by %q and %q", fs.Feature.ID, other, name)
		}
		ids[fs.Feature.ID] = name
		if fs.Feature.Type != "STANDARD" {
			t.Errorf("%s: type %q, want STANDARD", name, fs.Feature.Type)
		}
		if fs.DjangoID != fs.Feature.ID {
			t.Errorf("%s: django_id %d != feature id %d", name, fs.DjangoID, fs.Feature.ID)
		}
		if fs.Multivariate == nil {
			t.Errorf("%s: multivariate_feature_state_values must be [], not null", name)
		}

		if name == "object-flag" {
			s, ok := fs.Value.(string)
			if !ok {
				t.Errorf("object-flag: value %T, want a JSON string", fs.Value)
				continue
			}
			assertSameJSON(t, s, `{"showImages":true,"title":"Check out these pics!","imagesPerPage":100}`)
			if !fs.Enabled {
				t.Error("object-flag: disabled, want enabled")
			}
			continue
		}
		w, ok := want[name]
		if !ok {
			t.Errorf("%s: translation not pinned by this test", name)
			continue
		}
		if !reflect.DeepEqual(fs.Value, w.value) {
			t.Errorf("%s: value %#v, want %#v", name, fs.Value, w.value)
		}
		if fs.Enabled != w.enabled {
			t.Errorf("%s: enabled %v, want %v", name, fs.Enabled, w.enabled)
		}
	}
	if _, ok := doc.value("missing-flag"); ok {
		t.Error("missing-flag must not exist: its absence is what FLAG_NOT_FOUND rests on")
	}

	if doc.APIKey != clientSideKey {
		t.Errorf("api_key %q, want %q", doc.APIKey, clientSideKey)
	}
	if doc.Project == nil || doc.Project.Organisation == nil || doc.Project.HideDisabledFlags {
		t.Errorf("project must be present, with an organisation, and must not hide disabled flags: %+v", doc.Project)
	}
	assertRFC3339(t, "updated_at", doc.UpdatedAt)
}

func TestBuildDocumentIsDeterministic(t *testing.T) {
	a, err := buildDocument(canonicalFixture, clientSideKey)
	if err != nil {
		t.Fatal(err)
	}
	b, err := buildDocument(canonicalFixture, clientSideKey)
	if err != nil {
		t.Fatal(err)
	}
	for i := range a.FeatureStates {
		if a.FeatureStates[i].Feature.Name != b.FeatureStates[i].Feature.Name ||
			a.FeatureStates[i].Feature.ID != b.FeatureStates[i].Feature.ID {
			t.Fatalf("feature %d differs between builds: %+v vs %+v", i, a.FeatureStates[i].Feature, b.FeatureStates[i].Feature)
		}
	}
}

// TestBuildDocumentTargetingOverride checks that targeting-key-flag's rule becomes an identity
// override serving the "hit" variant to exactly the targeted identifier.
func TestBuildDocumentTargetingOverride(t *testing.T) {
	doc, err := buildDocument(canonicalFixture, clientSideKey)
	if err != nil {
		t.Fatal(err)
	}
	const hitID = "5c3d8535-f81a-4478-a6d3-afaa4d51199e"
	if len(doc.IdentityOverrides) != 1 {
		t.Fatalf("got %d identity overrides, want 1", len(doc.IdentityOverrides))
	}
	o := doc.IdentityOverrides[0]
	if o.Identifier != hitID {
		t.Errorf("identifier %q, want %q", o.Identifier, hitID)
	}
	if o.CompositeKey != clientSideKey+"_"+hitID {
		t.Errorf("composite_key %q", o.CompositeKey)
	}
	if o.EnvironmentAPIKey != clientSideKey {
		t.Errorf("environment_api_key %q", o.EnvironmentAPIKey)
	}
	assertRFC3339(t, "created_date", o.CreatedDate)
	if len(o.IdentityFeatures) != 1 {
		t.Fatalf("got %d identity features, want 1", len(o.IdentityFeatures))
	}
	f := o.IdentityFeatures[0]
	if f.Feature.Name != "targeting-key-flag" || f.Value != "hit" || !f.Enabled {
		t.Errorf("override = %s enabled=%v value=%#v, want targeting-key-flag enabled=true value=hit", f.Feature.Name, f.Enabled, f.Value)
	}
	for _, fs := range doc.FeatureStates {
		if fs.Feature.Name == "targeting-key-flag" && fs.Feature.ID != f.Feature.ID {
			t.Errorf("override feature id %d, environment feature id %d", f.Feature.ID, fs.Feature.ID)
		}
	}
}

func TestBuildDocumentErrors(t *testing.T) {
	const rule = `{"if":[{"==":[{"var":"targetingKey"},"abc"]},"hit",null]}`
	tests := []struct {
		name    string
		content string
		wantErr string
	}{
		{"not JSON", `{`, "parsing"},
		{"default variant missing", `{"flags":{"f":{"state":"ENABLED","variants":{"a":1},"defaultVariant":"b"}}}`, `defaultVariant "b" not in variants`},
		{"unsupported targeting", `{"flags":{"f":{"state":"ENABLED","variants":{"a":1},"defaultVariant":"a","targeting":{"in":["x","y"]}}}}`, "targeting"},
		{"targeted variant missing", `{"flags":{"f":{"state":"ENABLED","variants":{"a":1},"defaultVariant":"a","targeting":` + rule + `}}}`, `targeted variant "hit" not in variants`},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			path := filepath.Join(t.TempDir(), "flags.json")
			if err := os.WriteFile(path, []byte(tt.content), 0o644); err != nil {
				t.Fatal(err)
			}
			_, err := buildDocument(path, clientSideKey)
			if err == nil || !strings.Contains(err.Error(), tt.wantErr) {
				t.Fatalf("err = %v, want it to mention %q", err, tt.wantErr)
			}
		})
	}
	if _, err := buildDocument(filepath.Join(t.TempDir(), "absent.json"), clientSideKey); err == nil {
		t.Error("want an error for a missing file")
	}
}

func TestTargetingKeyRule(t *testing.T) {
	id, variant, err := targetingKeyRule(json.RawMessage(`{"if":[{"==":[{"var":"targetingKey"},"abc"]},"hit",null]}`))
	if err != nil || id != "abc" || variant != "hit" {
		t.Fatalf("got (%q, %q, %v), want (abc, hit, nil)", id, variant, err)
	}
	for _, bad := range []string{
		`[]`,
		`{"if":[{"==":[{"var":"targetingKey"},"abc"]},"hit"]}`,
		`{"if":[{"!=":[{"var":"targetingKey"},"abc"]},"hit",null]}`,
		`{"if":[{"==":[{"var":"email"},"abc"]},"hit",null]}`,
		`{"if":[{"==":[{"var":"targetingKey"},42]},"hit",null]}`,
		`{"if":[{"==":[{"var":"targetingKey"},"abc"]},{"var":"x"},null]}`,
	} {
		if _, _, err := targetingKeyRule(json.RawMessage(bad)); err == nil {
			t.Errorf("targetingKeyRule(%s): want an error", bad)
		}
	}
}

func TestCloneIsDeepAndExact(t *testing.T) {
	doc, err := buildDocument(canonicalFixture, clientSideKey)
	if err != nil {
		t.Fatal(err)
	}
	orig, _ := json.Marshal(doc)

	c := doc.clone()
	copied, _ := json.Marshal(c)
	if string(orig) != string(copied) {
		t.Fatalf("clone does not encode identically:\n%s\n%s", orig, copied)
	}

	c.setValue(changingFlag, "bar")
	c.IdentityOverrides[0].IdentityFeatures[0].Value = "changed"
	after, _ := json.Marshal(doc)
	if string(orig) != string(after) {
		t.Fatal("mutating the clone changed the original")
	}
	if v, _ := c.value(changingFlag); v != "bar" {
		t.Errorf("clone changing-flag = %v, want bar", v)
	}
	if c.setValue("missing-flag", 1) {
		t.Error("setValue on an unknown flag reported success")
	}
}

func TestTimestampCarriesTimezone(t *testing.T) {
	assertRFC3339(t, "timestamp()", timestamp())
}

func assertRFC3339(t *testing.T, field, s string) {
	t.Helper()
	if _, err := time.Parse(time.RFC3339Nano, s); err != nil {
		t.Errorf("%s %q is not RFC 3339 with a timezone (the Go engine rejects it): %v", field, s, err)
	}
}

func assertSameJSON(t *testing.T, got, want string) {
	t.Helper()
	var g, w any
	if err := json.Unmarshal([]byte(got), &g); err != nil {
		t.Fatalf("%q is not JSON: %v", got, err)
	}
	if err := json.Unmarshal([]byte(want), &w); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(g, w) {
		t.Errorf("JSON %s, want %s", got, want)
	}
}

// TestDocumentTimestampsAreUTCWithZone walks each published document -- the canonical translation
// and the example raw configuration -- and checks every timestamp field (updated_at, created_date,
// and any *_at / *_date added later). The real Flagsmith API always sends a timezone; the Go engine
// rejects a naive one, so every flag then falls back to its code default with error GENERAL, which
// reads as a broken provider. A raw document is served verbatim, so for it this checks the file as
// written as well as the launchpad's stamp.
func TestDocumentTimestampsAreUTCWithZone(t *testing.T) {
	for _, config := range []string{defaultConfig, exampleConfig} {
		t.Run(config, func(t *testing.T) {
			lp := &launchpad{canonicalPath: canonicalFixture, configDir: "../configs"}
			doc, err := lp.loadConfig(config)
			if err != nil {
				t.Fatal(err)
			}
			lp.mu.Lock()
			snap, err := lp.publishLocked(doc)
			lp.mu.Unlock()
			if err != nil {
				t.Fatal(err)
			}

			var tree any
			if err := json.Unmarshal(snap.body, &tree); err != nil {
				t.Fatal(err)
			}
			seen := 0
			var walk func(path string, v any)
			walk = func(path string, v any) {
				switch x := v.(type) {
				case map[string]any:
					for k, child := range x {
						if s, ok := child.(string); ok && (strings.HasSuffix(k, "_at") || strings.HasSuffix(k, "_date")) {
							seen++
							ts, err := time.Parse(time.RFC3339Nano, s)
							if err != nil || !strings.HasSuffix(s, "Z") || ts.Location() != time.UTC {
								t.Errorf("%s.%s = %q, want RFC 3339 in UTC with an explicit Z", path, k, s)
							}
							continue
						}
						walk(path+"."+k, child)
					}
				case []any:
					for i, child := range x {
						walk(fmt.Sprintf("%s[%d]", path, i), child)
					}
				}
			}
			walk("$", tree)
			if seen < 2 { // updated_at plus an identity override's created_date
				t.Errorf("found %d timestamp fields, want at least 2", seen)
			}
		})
	}
}
