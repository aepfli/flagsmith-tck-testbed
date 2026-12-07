package main

// Test harness: a launchpad wired to a fake Edge Proxy.
//
// The fake behaves like the real proxy where it matters to the control API: it polls the
// launchpad's environment-document endpoint with the server-side key, keeps the last document it
// fetched, and serves evaluations and the document back from that copy -- so anything served lags
// the launchpad by up to one poll. It serves nothing while the supervised "process" is down, and
// forgets its document then, exactly as a restarted proxy starts empty.

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

const (
	canonicalFixture = "../flags/canonical-flags.json"
	// fakePollInterval is long enough that an endpoint returning before the proxy has polled
	// would be caught serving the old state, and short enough to keep the suite fast.
	fakePollInterval = 20 * time.Millisecond
)

type fakeProxy struct {
	srv *httptest.Server

	mu  sync.Mutex
	doc []byte

	// frozen stops the fake from picking up new documents, simulating a proxy that is up but
	// stuck on an old one.
	frozen atomic.Bool
	done   chan struct{}
	wg     sync.WaitGroup
}

func (f *fakeProxy) document() []byte {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.doc
}

type testbed struct {
	lp      *launchpad
	control *httptest.Server
	proxy   *fakeProxy
}

func newTestbed(t *testing.T) *testbed {
	t.Helper()
	dir := t.TempDir()
	// Named configurations get a directory of their own, so the proxy's config.json is not one.
	configDir := filepath.Join(dir, "configs")
	if err := os.Mkdir(configDir, 0o755); err != nil {
		t.Fatal(err)
	}
	lp := &launchpad{
		proxy:         newEdgeProxy(serverSideKey, clientSideKey, "", 1),
		canonicalPath: canonicalFixture,
		configDir:     configDir,
		probeTimeout:  5 * time.Second,
	}
	lp.proxy.configPath = filepath.Join(dir, "config.json")
	lp.proxy.newCmd = func() *exec.Cmd { return exec.Command("sleep", "3600") }

	control := httptest.NewServer(lp.routes())
	fp := &fakeProxy{done: make(chan struct{})}
	fp.srv = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		doc := fp.document()
		if !lp.proxy.running() || doc == nil {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		if r.Header.Get("X-Environment-Key") != serverSideKey {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		switch r.URL.Path {
		case "/api/v1/environment-document", "/api/v1/environment-document/":
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write(doc)
		case "/api/v1/flags/":
			serveFlags(w, doc, r.URL.Query().Get("feature"))
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	lp.proxy.baseURL = fp.srv.URL

	fp.wg.Add(1)
	go func() {
		defer fp.wg.Done()
		client := &http.Client{Timeout: time.Second}
		for {
			select {
			case <-fp.done:
				return
			case <-time.After(fakePollInterval):
			}
			if !lp.proxy.running() {
				fp.mu.Lock()
				fp.doc = nil
				fp.mu.Unlock()
				continue
			}
			if fp.frozen.Load() {
				continue
			}
			req, _ := http.NewRequest(http.MethodGet, control.URL+"/api/v1/environment-document/", nil)
			req.Header.Set("X-Environment-Key", serverSideKey)
			resp, err := client.Do(req)
			if err != nil {
				continue
			}
			body, _ := io.ReadAll(resp.Body)
			resp.Body.Close()
			if resp.StatusCode == http.StatusOK {
				fp.mu.Lock()
				fp.doc = body
				fp.mu.Unlock()
			}
		}
	}()

	t.Cleanup(func() {
		close(fp.done)
		fp.wg.Wait()
		_ = lp.proxy.stop()
		control.Close()
		fp.srv.Close()
	})
	return &testbed{lp: lp, control: control, proxy: fp}
}

// serveFlags answers GET /api/v1/flags/[?feature=<key>] from a raw environment document, in the
// response shape of the real proxy.
func serveFlags(w http.ResponseWriter, doc []byte, key string) {
	var env struct {
		FeatureStates []json.RawMessage `json:"feature_states"`
	}
	if err := json.Unmarshal(doc, &env); err != nil {
		w.WriteHeader(http.StatusInternalServerError)
		return
	}
	var all []map[string]any
	for _, raw := range env.FeatureStates {
		var fs struct {
			Feature json.RawMessage `json:"feature"`
			Enabled bool            `json:"enabled"`
			Value   json.RawMessage `json:"feature_state_value"`
		}
		_ = json.Unmarshal(raw, &fs)
		var f struct {
			Name string `json:"name"`
		}
		_ = json.Unmarshal(fs.Feature, &f)
		flag := map[string]any{"feature": fs.Feature, "enabled": fs.Enabled, "feature_state_value": fs.Value}
		if f.Name == key {
			w.Header().Set("Content-Type", "application/json")
			_ = json.NewEncoder(w).Encode(flag)
			return
		}
		all = append(all, flag)
	}
	if key != "" {
		w.WriteHeader(http.StatusNotFound)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(all)
}

// post calls a control API endpoint and returns the status code and body.
func (tb *testbed) post(t *testing.T, path string) (int, string) {
	t.Helper()
	resp, err := http.Post(tb.control.URL+path, "", nil)
	if err != nil {
		t.Fatalf("POST %s: %v", path, err)
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(resp.Body)
	return resp.StatusCode, string(body)
}

// served evaluates key through the fake proxy, as a provider would, and returns its value.
func (tb *testbed) served(t *testing.T, key string) any {
	t.Helper()
	body, err := tb.lp.proxy.get("/api/v1/flags/?feature=" + key)
	if err != nil {
		t.Fatalf("evaluate %s: %v", key, err)
	}
	var fr struct {
		Value any `json:"feature_state_value"`
	}
	if err := json.Unmarshal(body, &fr); err != nil {
		t.Fatalf("evaluate %s: %v", key, err)
	}
	return fr.Value
}
