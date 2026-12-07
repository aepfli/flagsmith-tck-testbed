package main

// Supervision of the proxy process, and what the state-changing endpoints do while it is down.

import (
	"net/http"
	"os/exec"
	"strings"
	"testing"
	"time"
)

// killProxy kills the supervised process from outside, as a crash or `kill -9` inside the
// container would, and waits until the launchpad has noticed.
func killProxy(t *testing.T, tb *testbed) {
	t.Helper()
	tb.lp.proxy.mu.Lock()
	cmd := tb.lp.proxy.cmd
	tb.lp.proxy.mu.Unlock()
	if cmd == nil {
		t.Fatal("no proxy process to kill")
	}
	if err := cmd.Process.Kill(); err != nil {
		t.Fatal(err)
	}
	deadline := time.Now().Add(5 * time.Second)
	for tb.lp.proxy.running() {
		if time.Now().After(deadline) {
			t.Fatal("launchpad still reports the killed proxy as running")
		}
		time.Sleep(5 * time.Millisecond)
	}
}

// TestProxyDeathIsNoticed: a proxy that dies on its own is recorded as stopped, /stop on it
// succeeds, and /start launches a fresh one and serves the baseline promptly.
func TestProxyDeathIsNoticed(t *testing.T) {
	for _, then := range []string{"/start", "/stop"} {
		t.Run(then, func(t *testing.T) {
			tb := newTestbed(t)
			mustPost(t, tb, "/start")
			mustPost(t, tb, "/change")
			killProxy(t, tb)

			if err := tb.lp.proxy.stoppedError(); !strings.Contains(err.Error(), "exited: signal: killed") {
				t.Errorf("stoppedError() = %v, want it to record the exit", err)
			}
			if then == "/stop" {
				// The control API: calling /stop when the backend is already stopped MUST succeed.
				mustPost(t, tb, "/stop")
			}
			start := time.Now()
			mustPost(t, tb, "/start")
			if elapsed := time.Since(start); elapsed > 2*time.Second {
				t.Errorf("/start after the proxy died took %s", elapsed)
			}
			if !tb.lp.proxy.running() {
				t.Error("proxy not running after /start")
			}
			if v := tb.served(t, changingFlag); v != "foo" {
				t.Errorf("changing-flag = %v after the proxy died and /start, want foo", v)
			}
		})
	}
}

// TestProxyThatExitsAtOnceFailsFast: a proxy that cannot stay up (bad config, port taken) makes
// /start fail with the exit status well before the probe timeout, and is not left marked running.
func TestProxyThatExitsAtOnceFailsFast(t *testing.T) {
	tb := newTestbed(t)
	tb.lp.proxy.newCmd = func() *exec.Cmd { return exec.Command("sh", "-c", "exit 3") }

	start := time.Now()
	code, body := tb.post(t, "/start")
	if code != http.StatusInternalServerError || !strings.Contains(body, "exit status 3") {
		t.Errorf("/start with a proxy that exits: %d %s, want 500 naming the exit status", code, body)
	}
	if elapsed := time.Since(start); elapsed > 2*time.Second {
		t.Errorf("/start took %s; it should notice the exit, not wait out the %s probe", elapsed, tb.lp.probeTimeout)
	}
	if tb.lp.proxy.running() {
		t.Error("an exited proxy is reported as running")
	}
	mustPost(t, tb, "/stop")
}

// TestStateChangesWhileStopped: /change and /reset with the proxy down answer 409 at once and
// leave the state untouched, whether /stop or a crash took it down.
func TestStateChangesWhileStopped(t *testing.T) {
	for _, how := range []string{"stopped", "killed"} {
		t.Run(how, func(t *testing.T) {
			tb := newTestbed(t)
			mustPost(t, tb, "/start")
			mustPost(t, tb, "/change") // so /reset has something it would restore
			if how == "stopped" {
				mustPost(t, tb, "/stop")
			} else {
				killProxy(t, tb)
			}
			rev, body0 := tb.revision(), string(tb.lp.snapshot().body)

			for _, path := range []string{"/change", "/change?flag=" + changingFlag + "&value=%22baz%22", "/reset"} {
				start := time.Now()
				code, body := tb.post(t, path)
				if code != http.StatusConflict || !strings.Contains(body, "backend stopped") {
					t.Errorf("POST %s while %s: %d %s, want 409 backend stopped", path, how, code, body)
				}
				if elapsed := time.Since(start); elapsed > time.Second {
					t.Errorf("POST %s while %s took %s", path, how, elapsed)
				}
			}
			if tb.revision() != rev || string(tb.lp.snapshot().body) != body0 {
				t.Errorf("a refused call changed the state: revision %d -> %d", rev, tb.revision())
			}

			// /restart preserves that state, so the toggle from before the outage is still there.
			mustPost(t, tb, "/restart?seconds=0")
			if v := tb.served(t, changingFlag); v != "bar" {
				t.Errorf("changing-flag = %v after /restart, want bar", v)
			}
		})
	}
}

// TestResetAtBaselineDoesNotRepublish: /reset with nothing to reset keeps the revision and
// updated_at, so a polling SDK sees no configuration change; after a /change it publishes again.
// A /change toggled back to the baseline also counts as nothing to reset.
func TestResetAtBaselineDoesNotRepublish(t *testing.T) {
	for _, config := range []string{defaultConfig, exampleConfig} {
		t.Run(config, func(t *testing.T) {
			tb := newTestbed(t)
			tb.installConfig(t, exampleConfig, readExample(t))
			mustPost(t, tb, "/start?config="+config)
			change := "/change?flag=split-flag&value=%22changed%22"
			back := "" // a /change that restores the baseline value, where there is one
			if config == defaultConfig {
				change, back = "/change", "/change"
			}

			before := tb.lp.snapshot()
			mustPost(t, tb, "/reset")
			if after := tb.lp.snapshot(); after != before {
				t.Errorf("/reset at baseline republished: revision %d -> %d, updated_at %s -> %s",
					before.doc.Revision, after.doc.Revision, before.doc.UpdatedAt, after.doc.UpdatedAt)
			}

			mustPost(t, tb, change)
			changed := tb.revision()
			mustPost(t, tb, "/reset")
			if tb.revision() != changed+1 {
				t.Errorf("/reset after /change: revision %d, want %d", tb.revision(), changed+1)
			}
			if got, _ := tb.lp.proxy.servedRevision(); got != tb.revision() {
				t.Errorf("proxy serves revision %d after /reset, want %d", got, tb.revision())
			}

			if back != "" {
				mustPost(t, tb, change)
				mustPost(t, tb, back)
				rev := tb.revision()
				mustPost(t, tb, "/reset")
				if tb.revision() != rev {
					t.Errorf("/reset after toggling back to the baseline republished: %d -> %d", rev, tb.revision())
				}
			}
		})
	}
}

// TestRestartBeforeStartCausesNoOutage: /restart before the first /start refuses before it stops
// or sleeps.
func TestRestartBeforeStartCausesNoOutage(t *testing.T) {
	tb := newTestbed(t)
	start := time.Now()
	if code, body := tb.post(t, "/restart?seconds=2"); code != http.StatusConflict {
		t.Errorf("/restart before /start: %d %s, want 409", code, body)
	}
	if elapsed := time.Since(start); elapsed > time.Second {
		t.Errorf("/restart before /start took %s; it slept before refusing", elapsed)
	}
}
