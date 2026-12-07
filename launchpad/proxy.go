package main

// Supervision of the Flagsmith Edge Proxy child process, and the revision probe that makes the
// state-changing control endpoints honour their contract.

import (
	"encoding/json"
	"fmt"
	"io"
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
	mu  sync.Mutex
	cmd *exec.Cmd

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

func (p *edgeProxy) running() bool {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.cmd != nil && p.cmd.Process != nil
}

// start launches the proxy. It does NOT wait for readiness; callers use awaitRevision for that.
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
	p.cmd = cmd
	go func() { _ = cmd.Wait() }() // reap; launchpad is PID 1
	return nil
}

// stop kills the proxy process. The container keeps running -- the control API is explicit that
// simulating an outage MUST NOT stop the container, because dynamically mapped host ports do not
// survive it.
func (p *edgeProxy) stop() error {
	p.mu.Lock()
	cmd := p.cmd
	p.cmd = nil
	p.mu.Unlock()
	if cmd == nil || cmd.Process == nil {
		return nil
	}
	if err := cmd.Process.Kill(); err != nil {
		return err
	}
	// Wait for the port to actually be released, otherwise a fast /restart re-binds too early.
	deadline := time.Now().Add(5 * time.Second)
	for time.Now().Before(deadline) {
		if _, err := p.servedRevision(); err != nil {
			return nil
		}
		time.Sleep(probeInterval)
	}
	return nil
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
