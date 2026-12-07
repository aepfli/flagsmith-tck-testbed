package main

// launchpad -- the provider-TCK control API for a Flagsmith Edge Proxy.
//
// It runs as PID 1 and does two jobs:
//
//  1. Serves the TCK control API (Appendix F, specification/assets/provider-tck/openapi).
//  2. Acts as the Edge Proxy's *upstream*, serving GET /api/v1/environment-document/ in place of
//     the real Flagsmith API.
//
// Point (2) is the whole design. The evaluation engine under test is real: the Edge Proxy runs
// Flagsmith's own flag_engine over a real environment document. Only the *delivery* of that
// document is synthetic -- which is exactly what flagd-testbed already does with a JSON file on
// disk, and what goff-testbed does with a file retriever. Fake the config source, never the
// evaluation.

import (
	"bytes"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"sync"
	"syscall"
	"time"
)

const (
	// Fixed keys. The control API has no way to communicate connection parameters -- /start
	// returns a bare 200 with no body -- so the adoption hardcodes these exactly as a flagd
	// adoption hardcodes a port. That works only because the launchpad controls both the proxy
	// config and the document; a real Flagsmith stack generates its keys.
	serverSideKey = "ser.provider-tck-server-key"
	clientSideKey = "provider-tck-client-key"

	changingFlag = "changing-flag"
)

// launchpad holds flag state copy-on-write: a published document is never mutated. Writers build
// a new document and swap the pointer under mu; readers take the pointer under mu and may then use
// it without holding the lock.
type launchpad struct {
	mu       sync.RWMutex
	baseline *environmentDocument // the started configuration's seed; never served directly
	current  *published

	revision uint64 // last revision published; guarded by mu

	proxy         *edgeProxy
	canonicalPath string
	configDir     string
	// probeTimeout bounds how long a state-changing endpoint waits for the proxy to serve the new
	// document. Zero means defaultProbeTimeout.
	probeTimeout time.Duration
}

func main() {
	var (
		controlPort   = flag.Int("port", 8080, "control API port")
		canonicalPath = flag.String("flags", "/flags/canonical-flags.json", "canonical flag set")
		configDir     = flag.String("configs", "/configs", "named configuration directory")
		pollSeconds   = flag.Int("poll", 1, "edge proxy api_poll_frequency_seconds")
	)
	flag.Parse()

	upstream := fmt.Sprintf("http://127.0.0.1:%d/api/v1", *controlPort)
	lp := &launchpad{
		proxy:         newEdgeProxy(serverSideKey, clientSideKey, upstream, *pollSeconds),
		canonicalPath: *canonicalPath,
		configDir:     *configDir,
	}

	if err := lp.proxy.writeConfig(); err != nil {
		log.Fatalf("writing edge proxy config: %v", err)
	}

	srv := &http.Server{Addr: fmt.Sprintf(":%d", *controlPort), Handler: logRequests(lp.routes())}

	go func() {
		log.Printf("launchpad listening on :%d (upstream %s)", *controlPort, upstream)
		if err := srv.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatalf("control API: %v", err)
		}
	}()

	// Boot into the default configuration so the container is usable without an explicit /start.
	if err := lp.start("default"); err != nil {
		log.Printf("initial start failed: %v", err)
	}

	sig := make(chan os.Signal, 1)
	signal.Notify(sig, syscall.SIGINT, syscall.SIGTERM)
	<-sig
	_ = lp.proxy.stop()
}

// routes wires the upstream endpoint the Edge Proxy polls and the control API onto one mux.
func (lp *launchpad) routes() http.Handler {
	mux := http.NewServeMux()
	// Upstream: what the Edge Proxy polls.
	mux.HandleFunc("GET /api/v1/environment-document/", lp.handleEnvironmentDocument)
	mux.HandleFunc("GET /api/v1/environment-document", lp.handleEnvironmentDocument)
	// Control API. Every operation is a POST; anything else gets 405 from the mux.
	mux.HandleFunc("POST /start", lp.handleStart)
	mux.HandleFunc("POST /stop", lp.handleStop)
	mux.HandleFunc("POST /restart", lp.handleRestart)
	mux.HandleFunc("POST /change", lp.handleChange)
	mux.HandleFunc("POST /reset", lp.handleReset)
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"status":"ok"}` + "\n"))
	})

	return mux
}

func logRequests(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// The Edge Proxy polls the document once a second; logging that would drown everything
		// else. Log only the control API.
		if r.URL.Path != "/api/v1/environment-document/" && r.URL.Path != "/api/v1/environment-document" {
			log.Printf("%s %s%s", r.Method, r.URL.Path, queryString(r))
		}
		next.ServeHTTP(w, r)
	})
}

func queryString(r *http.Request) string {
	if r.URL.RawQuery == "" {
		return ""
	}
	return "?" + r.URL.RawQuery
}

// handleEnvironmentDocument is the Edge Proxy's upstream.
//
// The proxy sends If-Modified-Since derived from the cached document's updated_at and tolerates a
// 304. We always answer 200 with the current document: it is correct, it is one fewer thing to get
// wrong, and the proxy's own cache.put_environment compares before clearing its endpoint caches.
// published is an immutable snapshot of the served document, encoded once when it is published.
type published struct {
	doc  *environmentDocument
	body []byte
}

// snapshot returns the currently published document, or nil before the first /start. The result
// is immutable and safe to use without holding lp.mu.
func (lp *launchpad) snapshot() *published {
	lp.mu.RLock()
	defer lp.mu.RUnlock()
	return lp.current
}

// update publishes the document returned by next, which is handed the current document (nil
// before the first /start) and MUST NOT modify it: it returns a new document instead. The whole
// read-modify-write happens under the lock, so concurrent updates cannot lose each other.
func (lp *launchpad) update(next func(cur *environmentDocument) (*environmentDocument, error)) (*published, error) {
	lp.mu.Lock()
	defer lp.mu.Unlock()
	var cur *environmentDocument
	if lp.current != nil {
		cur = lp.current.doc
	}
	doc, err := next(cur)
	if err != nil {
		return nil, err
	}
	return lp.publishLocked(doc)
}

// publishLocked stamps doc and makes it current. lp.mu must be held for writing, and doc must not
// be referenced anywhere else.
func (lp *launchpad) publishLocked(doc *environmentDocument) (*published, error) {
	lp.revision++
	doc.Revision = lp.revision
	doc.UpdatedAt = timestamp()
	body, err := json.Marshal(doc)
	if err != nil {
		return nil, fmt.Errorf("encoding environment document: %w", err)
	}
	lp.current = &published{doc: doc, body: body}
	return lp.current, nil
}

func (lp *launchpad) handleEnvironmentDocument(w http.ResponseWriter, r *http.Request) {
	if key := r.Header.Get("X-Environment-Key"); key != serverSideKey {
		w.WriteHeader(http.StatusUnauthorized)
		_ = json.NewEncoder(w).Encode(map[string]string{"detail": "unknown key"})
		return
	}
	snap := lp.snapshot()
	if snap == nil {
		w.WriteHeader(http.StatusServiceUnavailable)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_, _ = w.Write(snap.body)
}

// start seeds flag state to the named configuration's baseline and ensures the proxy is running,
// returning only once the seeded state is actually being served.
func (lp *launchpad) start(config string) error {
	// "default" is the canonical translation; any other name is a raw document (configs.go).
	doc, err := lp.loadConfig(config)
	if err != nil {
		return err
	}

	lp.mu.Lock()
	lp.baseline = doc
	snap, err := lp.publishLocked(doc.clone())
	lp.mu.Unlock()
	if err != nil {
		return err
	}

	if err := lp.proxy.start(); err != nil {
		return err
	}
	return lp.awaitServed(snap)
}

// awaitServed blocks until the Edge Proxy serves snap (or a later document), within the probe
// timeout. Every state-changing endpoint calls it before returning: the control API promises that
// the very next evaluation after a 200 resolves against the new state.
func (lp *launchpad) awaitServed(snap *published) error {
	timeout := lp.probeTimeout
	if timeout == 0 {
		timeout = defaultProbeTimeout
	}
	return lp.proxy.awaitRevision(snap.doc.Revision, timeout)
}

func (lp *launchpad) handleStart(w http.ResponseWriter, r *http.Request) {
	config := r.URL.Query().Get("config")
	if config == "" {
		config = "default"
	}
	if err := lp.start(config); err != nil {
		writeError(w, statusFor(err), err)
		return
	}
	w.WriteHeader(http.StatusOK)
}

func (lp *launchpad) handleStop(w http.ResponseWriter, r *http.Request) {
	if err := lp.proxy.stop(); err != nil {
		writeError(w, http.StatusInternalServerError, err)
		return
	}
	w.WriteHeader(http.StatusOK)
}

func (lp *launchpad) handleRestart(w http.ResponseWriter, r *http.Request) {
	seconds := 5 // the control API's default
	if s := r.URL.Query().Get("seconds"); s != "" {
		n, err := strconv.Atoi(s)
		if err != nil {
			writeError(w, http.StatusBadRequest, fmt.Errorf("seconds: %w", err))
			return
		}
		if n < 0 {
			writeError(w, http.StatusBadRequest, fmt.Errorf("seconds must not be negative"))
			return
		}
		seconds = n
	}
	// /restart restarts "with the configuration currently in effect"; before the first /start
	// there is none, so refuse before causing an outage.
	if lp.snapshot() == nil {
		writeError(w, http.StatusConflict, errNotStarted)
		return
	}
	if err := lp.proxy.stop(); err != nil {
		writeError(w, http.StatusInternalServerError, err)
		return
	}
	time.Sleep(time.Duration(seconds) * time.Second)
	if err := lp.proxy.start(); err != nil {
		writeError(w, http.StatusInternalServerError, err)
		return
	}
	// /restart preserves flag state, so wait for the current document -- not for the baseline.
	// Read it after the outage: a /change cannot land during it (the proxy is stopped), but the
	// current document is the one to wait for whatever happened.
	snap := lp.snapshot()
	if err := lp.awaitServed(snap); err != nil {
		writeError(w, http.StatusInternalServerError, err)
		return
	}
	w.WriteHeader(http.StatusOK)
}

// handleChange toggles changing-flag between foo and bar and returns only once the new value is
// served. A configuration without changing-flag gets 409; /change?flag=<name>&value=<json> sets
// any flag instead (handleChangeFlag).
//
// It does not rewrite an input file: /start rebuilds the document from its source (the canonical
// set or the named config file), so a toggle cannot survive the next /start.
//
// While the proxy is stopped it answers 409 and changes nothing (see mutable).
func (lp *launchpad) handleChange(w http.ResponseWriter, r *http.Request) {
	if r.URL.Query().Has("flag") { // POST /change?flag=<name>&value=<json> (configs.go)
		lp.handleChangeFlag(w, r)
		return
	}
	snap, err := lp.update(func(cur *environmentDocument) (*environmentDocument, error) {
		if err := lp.mutable(cur); err != nil {
			return nil, err
		}
		v, ok := cur.value(changingFlag)
		if !ok {
			return nil, fmt.Errorf("%w: the current configuration has no %s; use /change?flag=<name>&value=<json>", errNoChangingFlag, changingFlag)
		}
		next := "bar"
		if fmt.Sprint(v) == "bar" {
			next = "foo"
		}
		doc := cur.clone()
		doc.setValue(changingFlag, next)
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

// handleReset restores the baseline without restarting the proxy.
//
// OPTIONAL in the control API, but it matters here for the same reason it matters for GO Feature
// Flag: this is a polling architecture on two hops, so a /start blip is expensive and hard for a
// provider to tell apart from a real event.
//
// A reset with nothing to reset publishes nothing: if the served document already equals the
// baseline, apart from its publish stamps, the revision and updated_at stay as they are. A fresh
// updated_at is exactly what a polling or local-evaluation SDK reads as an environment change, and
// /reset runs before every scenario, so republishing would hand each scenario a spurious change.
//
// Like /change, it answers 409 and changes nothing while the proxy is stopped: the control API
// says /reset is not expected to start a backend, and restoring a baseline nobody can see would
// only wait out the probe timeout.
func (lp *launchpad) handleReset(w http.ResponseWriter, r *http.Request) {
	lp.mu.Lock()
	var cur *environmentDocument
	if lp.current != nil {
		cur = lp.current.doc
	}
	snap, err := lp.current, lp.mutable(cur)
	if err == nil {
		// Read under the same lock; /start replaces baseline under it too.
		var same bool
		same, err = sameContent(lp.current.doc, lp.baseline)
		if err == nil && !same {
			snap, err = lp.publishLocked(lp.baseline.clone())
		}
	}
	lp.mu.Unlock()
	if err != nil {
		writeError(w, statusFor(err), err)
		return
	}
	// Also on a no-op: the 200 still promises the baseline is what the proxy serves.
	if err := lp.awaitServed(snap); err != nil {
		writeError(w, http.StatusInternalServerError, err)
		return
	}
	w.WriteHeader(http.StatusOK)
}

// mutable reports whether flag state may change now, given the current document (nil before the
// first /start). It must be called with lp.mu held, before anything is published, so a refused
// call leaves the state exactly as it was.
//
// A stopped proxy refuses: publishing would change the state, then wait out the probe timeout
// for a proxy that cannot serve it, and answer 500 with the change already made.
func (lp *launchpad) mutable(cur *environmentDocument) error {
	if cur == nil {
		return errNotStarted
	}
	if !lp.proxy.running() {
		return lp.proxy.stoppedError()
	}
	return nil
}

// sameContent reports whether two documents would be served identically apart from their publish
// stamps (updated_at and launchpad_revision). It compares the encoded bytes, which is what the
// proxy fetches: JSON objects encode with sorted keys, and raw documents keep their number
// literals, so equal content encodes equally.
func sameContent(a, b *environmentDocument) (bool, error) {
	ea, err := unstamped(a)
	if err != nil {
		return false, err
	}
	eb, err := unstamped(b)
	if err != nil {
		return false, err
	}
	return bytes.Equal(ea, eb), nil
}

// unstamped encodes doc with its publish stamps zeroed. The copy is shallow, which is safe:
// MarshalJSON does not write to a raw document's map.
func unstamped(doc *environmentDocument) ([]byte, error) {
	c := *doc
	c.UpdatedAt, c.Revision = "", 0
	return json.Marshal(&c)
}

var (
	errNotStarted     = errors.New("not started: call /start first")
	errUnknownConfig  = errors.New("unknown configuration")
	errUnknownFlag    = errors.New("unknown flag")
	errNoChangingFlag = errors.New("nothing to toggle")
)

func statusFor(err error) int {
	switch {
	case errors.Is(err, errNotStarted), errors.Is(err, errNoChangingFlag), errors.Is(err, errProxyStopped):
		return http.StatusConflict
	case errors.Is(err, errUnknownConfig):
		return http.StatusBadRequest
	case errors.Is(err, errUnknownFlag):
		return http.StatusNotFound
	}
	return http.StatusInternalServerError
}

func writeError(w http.ResponseWriter, code int, err error) {
	log.Printf("error: %v", err)
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	// The control API's Error schema: {"message": "..."}.
	_ = json.NewEncoder(w).Encode(map[string]string{"message": err.Error()})
}
