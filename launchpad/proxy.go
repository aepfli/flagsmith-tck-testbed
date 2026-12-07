package main

// Supervision of the Flagsmith Edge Proxy child process, and the revision probe that makes the
// state-changing control endpoints honour their contract.

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"os/exec"
	"sync"
	"time"
)

const (
	proxyPort    = 8000
	proxyConfig  = "/app/config.json"
	proxyCmdName = "edge-proxy-serve"
	// defaultProbeTimeout bounds every wait for the proxy to serve a new document. The proxy polls
	// once a second, so this is generous; hitting it means the proxy is broken, not slow.
	defaultProbeTimeout = 30 * time.Second
	probeInterval       = 50 * time.Millisecond
)

type edgeProxy struct {
	mu sync.Mutex
	// cmd is the running proxy process, or nil when none is running. The reaper started by start
	// clears it when the process exits, whoever ended it, so a proxy that dies on its own is seen
	// as stopped rather than as running forever.
	cmd *exec.Cmd
	// exited is closed by the reaper once cmd has exited and been waited for.
	exited chan struct{}
	// lastExit describes how the most recent process ended, for error messages.
	lastExit string

	// baseURL is where the proxy serves its API, configPath where its config.json is rendered,
	// and newCmd builds the process to supervise. All three are fields rather than constants so
	// tests can substitute a fake proxy.
	baseURL    string
	configPath string
	newCmd     func() *exec.Cmd

	serverKey string
	clientKey string
	// upstreamURL is the launchpad's own environment-document endpoint. The Edge Proxy polls it
	// exactly as it would poll the real Flagsmith API: GET {api_url}/environment-document/ with an
	// X-Environment-Key header. Verified against Flagsmith/edge-proxy@main
	// src/edge_proxy/environments.py _fetch_document.
	upstreamURL string
	pollSeconds int

	client *http.Client
}

func newEdgeProxy(serverKey, clientKey, upstreamURL string, pollSeconds int) *edgeProxy {
	return &edgeProxy{
		serverKey:   serverKey,
		clientKey:   clientKey,
		upstreamURL: upstreamURL,
		pollSeconds: pollSeconds,
		baseURL:     fmt.Sprintf("http://127.0.0.1:%d", proxyPort),
		configPath:  proxyConfig,
		newCmd: func() *exec.Cmd {
			cmd := exec.Command(proxyCmdName)
			cmd.Env = append(os.Environ(), "CONFIG_PATH="+proxyConfig)
			return cmd
		},
		client: &http.Client{Timeout: 5 * time.Second},
	}
}

// writeConfig renders the Edge Proxy's config.json.
//
// Two settings are deliberate and must not be "tidied up":
//
//   - endpoint_caches is pinned to use_cache:false for both flags and identities. It defaults to
//     null (no caching) today, but an LRU in front of evaluation is exactly the trap that made
//     flagd's RPC resolver return stale repeat evaluations, and the repeat-evaluation scenarios
//     would hit it. Pin it rather than inherit it.
//   - api_poll_frequency_seconds is 1. The default is 10, and nothing about POST /change would
//     complete in a sane time at that rate.
func (p *edgeProxy) writeConfig() error {
	cfg := map[string]any{
		"environment_key_pairs": []map[string]string{{
			"server_side_key": p.serverKey,
			"client_side_key": p.clientKey,
		}},
		"api_url":                    p.upstreamURL,
		"api_poll_frequency_seconds": p.pollSeconds,
		"api_poll_timeout_seconds":   2,
		"endpoint_caches": map[string]any{
			"flags":      map[string]any{"use_cache": false},
			"identities": map[string]any{"use_cache": false},
		},
		"logging":      map[string]any{"log_level": "INFO"},
		"server":       map[string]any{"host": "0.0.0.0", "port": proxyPort},
		"health_check": map[string]any{"environment_update_grace_period_seconds": 30},
	}
	b, err := json.MarshalIndent(cfg, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(p.configPath, b, 0o644)
}

// errProxyStopped reports that the Edge Proxy process is not running, either because /stop ended
// it or because it exited on its own.
var errProxyStopped = errors.New("backend stopped: call /start")

// running reports whether the proxy process is alive. It turns false as soon as the process exits,
// including when it dies on its own.
func (p *edgeProxy) running() bool {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.cmd != nil
}

// stoppedError is errProxyStopped, with how the last process ended when it ended on its own.
func (p *edgeProxy) stoppedError() error {
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.lastExit != "" {
		return fmt.Errorf("%w (edge proxy %s)", errProxyStopped, p.lastExit)
	}
	return errProxyStopped
}

// start launches the proxy unless it is already running. It does NOT wait for readiness; callers
// use awaitRevision for that.
func (p *edgeProxy) start() error {
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.cmd != nil {
		return nil
	}
	cmd := p.newCmd()
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	if err := cmd.Start(); err != nil {
		return fmt.Errorf("starting %s: %w", cmd.Path, err)
	}
	exited := make(chan struct{})
	p.cmd, p.exited, p.lastExit = cmd, exited, ""
	go p.reap(cmd, exited) // launchpad is PID 1
	return nil
}

// reap waits for cmd to exit and records it. If cmd is still the current process, nobody asked it
// to stop: the proxy died on its own (crashed, failed to bind, was killed from outside). Clearing
// p.cmd then is what lets the next /start launch a fresh one instead of waiting on a dead one.
func (p *edgeProxy) reap(cmd *exec.Cmd, exited chan struct{}) {
	err := cmd.Wait()
	status := "exited: status 0"
	if err != nil {
		status = "exited: " + err.Error()
	}
	p.mu.Lock()
	if p.cmd == cmd {
		p.cmd = nil
		p.lastExit = status
		log.Printf("edge proxy %s without a /stop; the next /start launches a new one", status)
	}
	p.mu.Unlock()
	close(exited)
}

// stop kills the proxy process and waits until it has exited. Stopping a proxy that is not running
// -- never started, already stopped, or dead on its own -- succeeds, as the control API requires.
//
// The container keeps running: the control API is explicit that simulating an outage MUST NOT
// stop the container, because dynamically mapped host ports do not survive it.
func (p *edgeProxy) stop() error {
	p.mu.Lock()
	cmd, exited := p.cmd, p.exited
	p.cmd = nil
	p.mu.Unlock()
	if cmd == nil {
		return nil
	}
	// The process may exit between taking it and killing it; that is a stop that already happened.
	if err := cmd.Process.Kill(); err != nil && !errors.Is(err, os.ErrProcessDone) {
		return err
	}
	// Wait for the reaper, so the process is gone and its port released before /restart or /start
	// launches the next one.
	select {
	case <-exited:
		return nil
	case <-time.After(5 * time.Second):
		return fmt.Errorf("edge proxy (pid %d) did not exit within 5s of SIGKILL", cmd.Process.Pid)
	}
}

// servedRevision asks the proxy which document it holds: GET /api/v1/environment-document returns
// the cached document verbatim (edge_proxy/server.py environment_document), so its
// launchpad_revision is the revision the proxy's evaluations currently read.
func (p *edgeProxy) servedRevision() (uint64, error) {
	body, err := p.get("/api/v1/environment-document")
	if err != nil {
		return 0, err
	}
	var doc struct {
		Revision *uint64 `json:"launchpad_revision"`
	}
	if err := json.Unmarshal(body, &doc); err != nil {
		return 0, fmt.Errorf("environment document: %w", err)
	}
	if doc.Revision == nil {
		return 0, fmt.Errorf("environment document has no launchpad_revision")
	}
	return *doc.Revision, nil
}

// get performs an authenticated GET against the proxy and returns the body of a 200.
func (p *edgeProxy) get(path string) ([]byte, error) {
	req, err := http.NewRequest(http.MethodGet, p.baseURL+path, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("X-Environment-Key", p.serverKey)
	resp, err := p.client.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("GET %s: status %d: %.200s", path, resp.StatusCode, body)
	}
	return body, nil
}

// awaitRevision blocks until the proxy serves document revision want or a later one, and
// evaluates flags over it, or the timeout passes.
//
// This is the requirement POST /start, /change and /reset exist to satisfy, and the one
// flagd-testbed got wrong (flagd-testbed#394): a 200 is a promise that the very next evaluation
// resolves against the new state. A backend that answers a readiness probe while its flag store is
// still empty fails a stateless provider on essentially every scenario, which reads as a
// catastrophically broken provider rather than as a racing testbed.
//
// It probes the whole document rather than one flag's value. The proxy swaps its cached document
// in a single assignment and evaluates every request against that cache (endpoint caches are
// pinned off in writeConfig), so once it serves revision N, every flag resolves against document
// N -- whatever the configuration or operation changed. A later revision also counts: it can only
// come from a later publish, which supersedes this one. The final GET /api/v1/flags/ checks that
// the engine actually evaluates the document, not merely stores it.
func (p *edgeProxy) awaitRevision(want uint64, timeout time.Duration) error {
	deadline := time.Now().Add(timeout)
	var last error
	for {
		// A proxy that has exited will never serve anything; say so now rather than in 30s. %v, not
		// %w: a proxy dying while an endpoint waits on it is a server failure (500), not the
		// caller's mistake that errProxyStopped maps to (409).
		if !p.running() {
			return fmt.Errorf("edge proxy did not serve document revision %d: %v", want, p.stoppedError())
		}
		got, err := p.servedRevision()
		switch {
		case err != nil:
			last = err
		case got < want:
			last = fmt.Errorf("proxy still serves revision %d", got)
		default:
			if _, err := p.get("/api/v1/flags/"); err != nil {
				last = err
			} else {
				return nil
			}
		}
		if time.Now().After(deadline) {
			return fmt.Errorf("edge proxy did not serve document revision %d within %s: %w", want, timeout, last)
		}
		time.Sleep(probeInterval)
	}
}
