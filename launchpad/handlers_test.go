package main

import (
	"encoding/json"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func mustPost(t *testing.T, tb *testbed, path string) {
	t.Helper()
	if code, body := tb.post(t, path); code != http.StatusOK {
		t.Fatalf("POST %s: %d %s", path, code, body)
	}
}

func (tb *testbed) revision() uint64 {
	tb.lp.mu.RLock()
	defer tb.lp.mu.RUnlock()
	return tb.lp.revision
}

// TestStartServesBaseline checks that /start returns only once the proxy serves the canonical
// baseline: every flag evaluates, through the proxy, to the value the document seeds.
func TestStartServesBaseline(t *testing.T) {
	tb := newTestbed(t)
	mustPost(t, tb, "/start?config=default")

	got, err := tb.lp.proxy.servedRevision()
	if err != nil || got != tb.revision() {
		t.Fatalf("proxy serves revision %d (%v), launchpad published %d", got, err, tb.revision())
	}
	doc := tb.lp.snapshot().doc
	for _, fs := range doc.FeatureStates {
		want, _ := json.Marshal(fs.Value)
		gotV, _ := json.Marshal(tb.served(t, fs.Feature.Name))
		if string(gotV) != string(want) {
			t.Errorf("%s: served %s, want %s", fs.Feature.Name, gotV, want)
		}
	}
	if v := tb.served(t, "huge-integer-flag"); v != float64(9007199254740991) {
		t.Errorf("huge-integer-flag served %v", v)
	}
}

func TestStartWithoutConfigMeansDefault(t *testing.T) {
	tb := newTestbed(t)
	mustPost(t, tb, "/start")
	if v := tb.served(t, changingFlag); v != "foo" {
		t.Errorf("changing-flag = %v, want foo", v)
	}
}

func TestStartUnknownConfig(t *testing.T) {
	tb := newTestbed(t)
	// A real file outside configDir must not be reachable by name.
	outside := filepath.Join(filepath.Dir(tb.lp.configDir), "outside.json")
	_ = os.WriteFile(outside, []byte(`{"flags":{}}`), 0o644)
	for _, name := range []string{"nope", "../outside", ".hidden", "a%2Fb"} {
		code, body := tb.post(t, "/start?config="+name)
		var e struct {
			Message string `json:"message"`
		}
		_ = json.Unmarshal([]byte(body), &e)
		if code != http.StatusBadRequest || !strings.Contains(e.Message, "unknown configuration") {
			t.Errorf("config %q: got %d %s, want 400 with an Error message", name, code, body)
		}
	}
}

func TestControlAPIMethodsAndHealth(t *testing.T) {
	tb := newTestbed(t)
	for _, path := range []string{"/start", "/stop", "/restart", "/change", "/reset"} {
		resp, err := http.Get(tb.control.URL + path)
		if err != nil {
			t.Fatal(err)
		}
		resp.Body.Close()
		if resp.StatusCode != http.StatusMethodNotAllowed {
			t.Errorf("GET %s: %d, want 405", path, resp.StatusCode)
		}
	}
	resp, err := http.Get(tb.control.URL + "/healthz")
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	var h struct {
		Status string `json:"status"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&h); err != nil || resp.StatusCode != http.StatusOK || h.Status != "ok" {
		t.Errorf("/healthz: %d %+v %v, want 200 {\"status\":\"ok\"}", resp.StatusCode, h, err)
	}
}

// TestStartNamedConfigWithoutChangingFlag starts a raw configuration that does not define
// changing-flag. The readiness wait must not depend on any particular flag, and the no-argument
// /change has nothing to toggle.
func TestStartNamedConfigWithoutChangingFlag(t *testing.T) {
	tb := newTestbed(t)
	tb.installConfig(t, exampleConfig, readExample(t))
	mustPost(t, tb, "/start?config="+exampleConfig)
	if v := tb.served(t, "split-flag"); v != "outside-split" {
		t.Errorf("split-flag = %v, want outside-split", v)
	}
	if code, body := tb.post(t, "/change"); code != http.StatusConflict || !strings.Contains(body, changingFlag) {
		t.Errorf("/change on a configuration without %s: %d %s, want 409", changingFlag, code, body)
	}

	// Back to default: the probe must wait for the new document, not accept the old one.
	mustPost(t, tb, "/start?config=default")
	if v := tb.served(t, changingFlag); v != "foo" {
		t.Errorf("changing-flag = %v after /start?config=default, want foo", v)
	}
}

// TestChangeToggles checks that /change flips changing-flag between foo and bar, that the new
// value is served when it returns, and that nothing else changes.
func TestChangeToggles(t *testing.T) {
	tb := newTestbed(t)
	mustPost(t, tb, "/start")
	before := tb.lp.snapshot().doc

	for i, want := range []string{"bar", "foo", "bar"} {
		rev := tb.revision()
		mustPost(t, tb, "/change")
		if v := tb.served(t, changingFlag); v != want {
			t.Fatalf("change #%d: changing-flag served %v, want %v", i+1, v, want)
		}
		if tb.revision() != rev+1 {
			t.Errorf("change #%d: revision %d, want %d", i+1, tb.revision(), rev+1)
		}
	}

	after := tb.lp.snapshot().doc
	for i, fs := range after.FeatureStates {
		if fs.Feature.Name == changingFlag {
			continue
		}
		a, _ := json.Marshal(before.FeatureStates[i])
		b, _ := json.Marshal(fs)
		if string(a) != string(b) {
			t.Errorf("/change modified %s: %s -> %s", fs.Feature.Name, a, b)
		}
	}
	if v, _ := before.value(changingFlag); v != "foo" {
		t.Errorf("/change mutated an already published document: changing-flag = %v", v)
	}
}

func TestResetRestoresBaseline(t *testing.T) {
	tb := newTestbed(t)
	mustPost(t, tb, "/start")
	baseline, _ := json.Marshal(tb.lp.snapshot().doc.FeatureStates)

	mustPost(t, tb, "/change")
	mustPost(t, tb, "/reset")
	if v := tb.served(t, changingFlag); v != "foo" {
		t.Fatalf("changing-flag = %v after /reset, want foo", v)
	}
	restored, _ := json.Marshal(tb.lp.snapshot().doc.FeatureStates)
	if string(restored) != string(baseline) {
		t.Errorf("/reset did not restore the baseline feature states")
	}

	// /reset of an unchanged state still publishes, and still waits.
	rev := tb.revision()
	mustPost(t, tb, "/reset")
	if got, _ := tb.lp.proxy.servedRevision(); got != rev+1 {
		t.Errorf("proxy serves revision %d after /reset, want %d", got, rev+1)
	}

	// /change still toggles from the baseline after a reset.
	mustPost(t, tb, "/change")
	if v := tb.served(t, changingFlag); v != "bar" {
		t.Errorf("changing-flag = %v after /reset + /change, want bar", v)
	}
}

func TestStartDiscardsChange(t *testing.T) {
	tb := newTestbed(t)
	mustPost(t, tb, "/start")
	mustPost(t, tb, "/change")
	mustPost(t, tb, "/start")
	if v := tb.served(t, changingFlag); v != "foo" {
		t.Errorf("changing-flag = %v after /change + /start, want foo", v)
	}
}

func TestChangeAndResetBeforeStart(t *testing.T) {
	tb := newTestbed(t)
	for _, path := range []string{"/change", "/change?flag=x&value=1", "/reset", "/restart?seconds=0"} {
		if code, body := tb.post(t, path); code != http.StatusConflict {
			t.Errorf("POST %s before /start: %d %s, want 409", path, code, body)
		}
	}
}

// TestStateChangeTimesOut checks the bound: a proxy stuck on an old document makes the endpoint
// fail with an error naming the revision it waited for, rather than hang or return 200.
func TestStateChangeTimesOut(t *testing.T) {
	tb := newTestbed(t)
	mustPost(t, tb, "/start")
	tb.proxy.frozen.Store(true)
	tb.lp.probeTimeout = 300 * time.Millisecond

	for _, path := range []string{"/change", "/reset"} {
		start := time.Now()
		code, body := tb.post(t, path)
		if code != http.StatusInternalServerError {
			t.Errorf("POST %s with a stuck proxy: %d %s, want 500", path, code, body)
		}
		want := "did not serve document revision"
		if !strings.Contains(body, want) || !strings.Contains(body, "still serves revision") {
			t.Errorf("POST %s error %q, want it to explain the revision wait", path, body)
		}
		if elapsed := time.Since(start); elapsed > 3*time.Second {
			t.Errorf("POST %s took %s with a 300ms timeout", path, elapsed)
		}
	}
}

func TestStopAndStart(t *testing.T) {
	tb := newTestbed(t)
	mustPost(t, tb, "/start")
	mustPost(t, tb, "/stop")
	if _, err := tb.lp.proxy.servedRevision(); err == nil {
		t.Fatal("proxy still serves after /stop")
	}
	mustPost(t, tb, "/stop") // idempotent

	resp, err := http.Get(tb.control.URL + "/healthz")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("control API unhealthy after /stop: %v %v", resp, err)
	}
	resp.Body.Close()

	mustPost(t, tb, "/start")
	if v := tb.served(t, changingFlag); v != "foo" {
		t.Errorf("changing-flag = %v after /stop + /start, want foo", v)
	}
}

func TestRestartPreservesChange(t *testing.T) {
	tb := newTestbed(t)
	mustPost(t, tb, "/start")
	mustPost(t, tb, "/change")
	mustPost(t, tb, "/restart?seconds=0")
	if v := tb.served(t, changingFlag); v != "bar" {
		t.Errorf("changing-flag = %v after /restart, want bar (preserved)", v)
	}
	for _, q := range []string{"x", "-1"} {
		if code, _ := tb.post(t, "/restart?seconds="+q); code != http.StatusBadRequest {
			t.Errorf("/restart?seconds=%s: %d, want 400", q, code)
		}
	}
}

func TestEnvironmentDocumentEndpoint(t *testing.T) {
	tb := newTestbed(t)
	get := func(key string) (*http.Response, []byte) {
		t.Helper()
		req, _ := http.NewRequest(http.MethodGet, tb.control.URL+"/api/v1/environment-document/", nil)
		if key != "" {
			req.Header.Set("X-Environment-Key", key)
		}
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer resp.Body.Close()
		body, _ := io.ReadAll(resp.Body)
		return resp, body
	}

	if resp, _ := get(serverSideKey); resp.StatusCode != http.StatusServiceUnavailable {
		t.Errorf("before /start: %d, want 503", resp.StatusCode)
	}
	mustPost(t, tb, "/start")
	for _, key := range []string{"", clientSideKey, "ser.wrong"} {
		if resp, _ := get(key); resp.StatusCode != http.StatusUnauthorized {
			t.Errorf("key %q: %d, want 401", key, resp.StatusCode)
		}
	}
	resp, body := get(serverSideKey)
	if resp.StatusCode != http.StatusOK || resp.Header.Get("Content-Type") != "application/json" {
		t.Fatalf("server key: %d %s", resp.StatusCode, resp.Header.Get("Content-Type"))
	}
	var doc environmentDocument
	if err := json.Unmarshal(body, &doc); err != nil {
		t.Fatal(err)
	}
	if doc.Revision != tb.revision() || doc.Revision == 0 {
		t.Errorf("served revision %d, launchpad at %d", doc.Revision, tb.revision())
	}
	assertRFC3339(t, "updated_at", doc.UpdatedAt)
}

func TestWriteConfig(t *testing.T) {
	p := newEdgeProxy(serverSideKey, clientSideKey, "http://127.0.0.1:8080/api/v1", 1)
	p.configPath = filepath.Join(t.TempDir(), "config.json")
	if err := p.writeConfig(); err != nil {
		t.Fatal(err)
	}
	b, err := os.ReadFile(p.configPath)
	if err != nil {
		t.Fatal(err)
	}
	var cfg struct {
		Pairs []struct {
			Server string `json:"server_side_key"`
			Client string `json:"client_side_key"`
		} `json:"environment_key_pairs"`
		APIURL string `json:"api_url"`
		Poll   int    `json:"api_poll_frequency_seconds"`
		Caches map[string]struct {
			UseCache bool `json:"use_cache"`
		} `json:"endpoint_caches"`
	}
	if err := json.Unmarshal(b, &cfg); err != nil {
		t.Fatal(err)
	}
	if len(cfg.Pairs) != 1 || cfg.Pairs[0].Server != serverSideKey || cfg.Pairs[0].Client != clientSideKey {
		t.Errorf("key pairs %+v", cfg.Pairs)
	}
	if cfg.APIURL != "http://127.0.0.1:8080/api/v1" || cfg.Poll != 1 {
		t.Errorf("api_url %q poll %d", cfg.APIURL, cfg.Poll)
	}
	// The revision probe relies on evaluations reading the proxy's current document, which only
	// holds with endpoint caches off.
	for _, name := range []string{"flags", "identities"} {
		c, ok := cfg.Caches[name]
		if !ok || c.UseCache {
			t.Errorf("endpoint_caches.%s must be pinned to use_cache:false, got %+v (present=%v)", name, c, ok)
		}
	}
}
