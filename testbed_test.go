package testbed_test

import (
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"

	testbed "github.com/aepfli/flagsmith-tck-testbed"
)

// The image tag, version.txt and the compose default are stamped independently by
// release-please; a harness pinning the module runs the wrong image if they disagree.
func TestImageMatchesTheRelease(t *testing.T) {
	if got, want := testbed.ImageTag, testbed.Version(); got != want {
		t.Errorf("ImageTag is %s, version.txt says %s", got, want)
	}

	matches := regexp.MustCompile(`image: \$\{IMAGE:-([^}]+)\}:\$\{VERSION:-([^}]+)\}`).FindSubmatch(testbed.ComposeYAML())
	if matches == nil {
		t.Fatal("compose file has no ${IMAGE:-...}:${VERSION:-...} image")
	}
	if got, want := string(matches[1])+":"+string(matches[2]), testbed.Image(); got != want {
		t.Errorf("compose defaults to %s, Image() is %s", got, want)
	}
}

// Every feature names the configurations it starts; each must be embedded, or the
// harness has features whose documents it cannot inspect, and the image presumably
// lacks them too.
func TestEveryReferencedConfigIsEmbedded(t *testing.T) {
	features, err := fs.Glob(testbed.Features(), "*.feature")
	if err != nil {
		t.Fatalf("Glob: %v", err)
	}
	if len(features) == 0 {
		t.Fatal("no feature files embedded")
	}

	step := regexp.MustCompile(`(?:a stable provider with|environment is replaced by the) "([^"]+)" configuration`)
	seen := 0
	for _, name := range features {
		content, err := fs.ReadFile(testbed.Features(), name)
		if err != nil {
			t.Fatalf("reading %s: %v", name, err)
		}
		for _, m := range step.FindAllSubmatch(content, -1) {
			config := string(m[1])
			if strings.HasPrefix(config, "<") {
				continue // an Examples placeholder; the rows are checked through the configs below
			}
			seen++
			if _, err := fs.Stat(testbed.Configs(), config+".json"); err != nil {
				t.Errorf("%s starts configuration %q, which is not embedded: %v", name, config, err)
			}
		}
	}
	if seen == 0 {
		t.Fatal("no configuration step found in any feature")
	}
}

func TestStepsCatalogueIsEmbedded(t *testing.T) {
	if _, err := fs.Stat(testbed.Features(), "STEPS.md"); err != nil {
		t.Errorf("STEPS.md not embedded: %v", err)
	}
}

func TestMaterializeWritesTheStack(t *testing.T) {
	dir := t.TempDir()

	composePath, err := testbed.Materialize(dir)
	if err != nil {
		t.Fatalf("Materialize: %v", err)
	}

	if want := filepath.Join(dir, testbed.ComposeFileName); composePath != want {
		t.Errorf("compose path is %s, want %s", composePath, want)
	}

	for _, name := range []string{testbed.ComposeFileName, "features/STEPS.md", "features/operators.feature", "configs/operators.json"} {
		if _, err := os.Stat(filepath.Join(dir, filepath.FromSlash(name))); err != nil {
			t.Errorf("%s not materialized: %v", name, err)
		}
	}

	// The launchpad is the image's source, not a harness asset.
	if _, err := os.Stat(filepath.Join(dir, "launchpad")); !os.IsNotExist(err) {
		t.Errorf("launchpad must not be embedded, got %v", err)
	}
}
