package main

import (
	"io"
	"net/http"
	"sync"
	"testing"
)

// TestChangeDoesNotRaceDocumentReads drives /change and /reset while the document endpoint is read
// concurrently, on the canonical translation and on a raw configuration. Under -race this fails if
// a published document is ever mutated in place.
func TestChangeDoesNotRaceDocumentReads(t *testing.T) {
	for _, tc := range []struct{ config, change string }{
		{defaultConfig, "/change"},
		{exampleConfig, "/change?flag=split-flag&value=%22raced%22"},
	} {
		t.Run(tc.config, func(t *testing.T) {
			tb := newTestbed(t)
			tb.installConfig(t, exampleConfig, readExample(t))
			if code, body := tb.post(t, "/start?config="+tc.config); code != http.StatusOK {
				t.Fatalf("/start: %d %s", code, body)
			}

			stop := make(chan struct{})
			var wg sync.WaitGroup
			for i := 0; i < 4; i++ {
				wg.Add(1)
				go func() {
					defer wg.Done()
					for {
						select {
						case <-stop:
							return
						default:
						}
						req, _ := http.NewRequest(http.MethodGet, tb.control.URL+"/api/v1/environment-document/", nil)
						req.Header.Set("X-Environment-Key", serverSideKey)
						resp, err := http.DefaultClient.Do(req)
						if err != nil {
							continue
						}
						_, _ = io.Copy(io.Discard, resp.Body)
						resp.Body.Close()
					}
				}()
			}

			for i := 0; i < 20; i++ {
				if code, body := tb.post(t, tc.change); code != http.StatusOK {
					t.Errorf("%s #%d: %d %s", tc.change, i, code, body)
				}
				if code, body := tb.post(t, "/reset"); code != http.StatusOK {
					t.Errorf("/reset #%d: %d %s", i, code, body)
				}
			}
			close(stop)
			wg.Wait()
		})
	}
}
