// Package testbed ships the flagsmith-tck-testbed assets - the Flagsmith features
// with their step catalogue (features/STEPS.md), the named environment documents
// they start (configs/) and the docker-compose stack - as embedded files.
//
// It exists so that Go harnesses can depend on a released testbed through go.mod
// instead of a local checkout or a git submodule, the way flagd-testbed's module
// does. The features can be handed to godog straight from memory:
//
//	godog.TestSuite{Options: &godog.Options{FS: testbed.Features(), Paths: []string{"."}}}
//
// Image is the testbed image of the same release. The image carries the
// configurations itself (in /configs), so a harness only has to run it; the
// embedded copies are there for suites that want to inspect them.
package testbed

import (
	"embed"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
)

// launchpad/ is a module of its own and is deliberately not embedded: it is the
// image's source, not something a harness consumes.
//
//go:embed docker-compose.yaml version.txt features/*.feature features/STEPS.md configs/*.json
var assets embed.FS

const (
	// ImageRepository is where the testbed image is published.
	ImageRepository = "ghcr.io/aepfli/flagsmith-tck-testbed"

	// ImageTag is the image tag of this release. release-please stamps it on every
	// release, together with version.txt and the compose file's default.
	ImageTag = "0.3.0" // x-release-please-version

	// ComposeFileName is the name of the compose file, relative to the directory
	// passed to Materialize.
	ComposeFileName = "docker-compose.yaml"
)

// Image returns the pinned image reference of this release,
// e.g. "ghcr.io/aepfli/flagsmith-tck-testbed:0.2.0".
func Image() string {
	return ImageRepository + ":" + ImageTag
}

// FS returns all embedded assets, laid out exactly like the repository.
func FS() fs.FS {
	return assets
}

// Features returns the Flagsmith features and STEPS.md, rooted at the features
// directory. It can be handed to godog as Options.FS.
func Features() fs.FS {
	return sub("features")
}

// Configs returns the named environment documents, rooted at the configs
// directory: <name>.json is what POST /start?config=<name> serves.
func Configs() fs.FS {
	return sub("configs")
}

// ComposeYAML returns the raw compose file, for compose runners that accept the
// stack as a reader rather than a path. Its image defaults to Image().
func ComposeYAML() []byte {
	return mustRead(ComposeFileName)
}

// Version reports the testbed release the embedded assets were taken from,
// without a leading "v".
//
// Between releases - when the module is consumed at a pseudo-version - this is the
// version of the preceding release, matching ImageTag and the image the compose
// file defaults to.
func Version() string {
	return strings.TrimSpace(string(mustRead("version.txt")))
}

// Materialize writes the embedded assets into dir, creating it if needed, and
// returns the path of the compose file. Use it for runners that need the stack,
// or the features, on disk.
func Materialize(dir string) (string, error) {
	err := fs.WalkDir(assets, ".", func(path string, entry fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		target := filepath.Join(dir, filepath.FromSlash(path))
		if entry.IsDir() {
			return os.MkdirAll(target, 0o755)
		}
		content, err := assets.ReadFile(path)
		if err != nil {
			return err
		}
		return os.WriteFile(target, content, 0o644)
	})
	if err != nil {
		return "", fmt.Errorf("materializing testbed assets into %s: %w", dir, err)
	}

	return filepath.Join(dir, ComposeFileName), nil
}

func sub(dir string) fs.FS {
	subFS, err := fs.Sub(assets, dir)
	if err != nil {
		// Unreachable: the directory is embedded above.
		panic(err)
	}

	return subFS
}

func mustRead(name string) []byte {
	content, err := assets.ReadFile(name)
	if err != nil {
		// Unreachable: the file is embedded above.
		panic(err)
	}

	return content
}
