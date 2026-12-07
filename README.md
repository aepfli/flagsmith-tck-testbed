# flagsmith-tck-testbed

A Flagsmith backend for the OpenFeature **provider conformance suite** (the provider TCK). It runs
the real Flagsmith [Edge Proxy](https://github.com/Flagsmith/edge-proxy) and exposes the HTTP
control API the TCK drives, so every OpenFeature Flagsmith provider can be tested against the same
known flag state.

Image: `ghcr.io/aepfli/flagsmith-tck-testbed`. Repository and Go module:
`github.com/aepfli/flagsmith-tck-testbed`.

> **Planned transfer to the Flagsmith org.** The repository is meant to move to the Flagsmith
> organisation. When it does, the image name and the Go module path will change with it; the
> release that makes the change will say so in its changelog. Until then, the names above are the
> only ones published.

## Background: what the provider TCK is

[OpenFeature](https://openfeature.dev) is a vendor-neutral feature-flag API. Each vendor ships a
*provider* per language (for Flagsmith: Go, Java, JS, Python and others) that maps OpenFeature
calls onto the vendor's SDK. The providers are written by different people at different times, and
nothing checks that they behave the same way.

The provider TCK ([open-feature/spec#417](https://github.com/open-feature/spec/issues/417)) is that
check. It is a set of Gherkin scenarios, a canonical flag set and a control API, all shipped in the
spec repository under
[`specification/assets/provider-tck/`](https://github.com/open-feature/spec/tree/main/specification/assets/provider-tck).
Each language's provider runs the scenarios against a real backend that serves the canonical flags.
The normative description is Appendix F, which is still under review in
[open-feature/spec#439](https://github.com/open-feature/spec/pull/439).

The scenarios need a backend they can drive: seed a known flag set, change a flag, take the backend
down and bring it back. A production Flagsmith project cannot do that on demand. This repository
provides one that can, as a single container.

### Fake the config source, never the evaluation

The provider under test talks to an unmodified Edge Proxy, which runs Flagsmith's own `flag_engine`
over a real environment document. Only the *delivery* of that document is synthetic. A small Go
program, the **launchpad**, stands in for the Flagsmith API: it serves
`GET /api/v1/environment-document/`, which the Edge Proxy polls, and the TCK control API next to it.
If the testbed faked evaluation, the suite would test the fake. Because only the config source is
faked, it tests the real engine and the real wire format.

## How it works

```
 provider under test ──► Edge Proxy :8000 ──polls──► launchpad :8080 ◄── TCK control API
                         (real flag_engine)          (environment document,
                                                      /start /stop /change ...)
```

The launchpad is PID 1. It renders the Edge Proxy's `config.json`, starts the proxy as a child
process (`edge-proxy-serve`) and supervises it, so `POST /stop` kills the backend without stopping
the container. That matters because dynamically mapped host ports do not survive a container
restart.

On boot it loads the `default` configuration, so the container serves the canonical flag set
without an explicit `/start`.

## Quickstart

Pin a released version. `:latest` is the newest release; `:main` and `:sha-<commit>` are built
from the tip of `main`.

```bash
docker run -d --name flagsmith-tck -P ghcr.io/aepfli/flagsmith-tck-testbed:<version>

PROXY=$(docker port flagsmith-tck 8000/tcp | head -1)
CONTROL=$(docker port flagsmith-tck 8080/tcp | head -1)

# evaluate a flag through the Edge Proxy
curl -H "X-Environment-Key: ser.provider-tck-server-key" \
     "http://$PROXY/api/v1/flags/?feature=boolean-flag"

# flip changing-flag through the control API
curl -X POST "http://$CONTROL/change"
```

Or use the compose file in this repository, which runs the published image at the release the
checkout belongs to (override with `IMAGE` and `VERSION`, e.g. `VERSION=main`):

```bash
docker compose up -d
docker compose port flagsmith 8000
docker compose port flagsmith 8080
```

To build the image from your checkout instead, layer the build override on top. The result is
tagged `flagsmith-testbed:dev`, so it cannot be mistaken for a published image:

```bash
docker compose -f docker-compose.yaml -f docker-compose.build.yaml up --build
```

Ports are never pinned: the TCK reads the mapped ports from the container, so parallel runs do not
collide.

## Connecting a provider

| | |
| --- | --- |
| Evaluation URL | `http://<host>:<mapped 8000>/api/v1/` |
| Control API | `http://<host>:<mapped 8080>` |
| Server-side environment key | `ser.provider-tck-server-key` |
| Client-side environment key | `provider-tck-client-key` |

The keys are fixed because the control API has no way to hand connection parameters to a provider:
`POST /start` returns an empty `200`.

## Control API

Served by the launchpad on `:8080`. The contract is
[`control-api.yaml`](https://github.com/open-feature/spec/blob/main/specification/assets/provider-tck/openapi/control-api.yaml)
in the spec repository; this table describes how this testbed implements it.

| Endpoint | Behaviour |
| --- | --- |
| `POST /start?config=<name>` | Loads the named configuration (default `default`, the canonical set; see [Configurations](#configurations)), starts the proxy if it is not running (including after it exited on its own), and returns only once the proxy serves the new document. Unknown or malformed name: `400`, listing the available configurations. |
| `POST /stop` | Kills the Edge Proxy and waits until it has exited. The container and the control API stay up. Succeeds when the proxy is already stopped, including when it exited on its own. |
| `POST /restart?seconds=<n>` | Kills the proxy, waits `n` seconds (default 5), starts it again and waits until it serves. Flag state is preserved. A non-integer or negative `n`: `400`. |
| `POST /change` | Toggles `changing-flag` between `foo` and `bar` and returns once the new value is served. `409` if the current configuration has no `changing-flag`. |
| `POST /change?flag=<name>&value=<JSON literal>` | Sets one flag's environment-level `feature_state_value` and returns once it is served. Segment and identity overrides of the flag are left alone. Missing or malformed `flag` or `value`: `400`. No environment-level state for the flag: `404`. |
| `POST /reset` | Restores the configuration last started, without restarting the proxy, and returns once it is served. If the served document already equals that baseline (ignoring `updated_at` and `launchpad_revision`), it publishes nothing, so the revision and `updated_at` stay put and a polling SDK sees no change. |
| `GET /healthz` | `200` with `{"status":"ok"}` while the control API is up. |

Every control endpoint is `POST`; any other method gets `405`. `/change`, `/reset` and `/restart`
answer `409` before the first `/start`. `/change` (both forms) and `/reset` also answer `409`, at
once and without changing flag state, while the proxy is stopped, whether `/stop` stopped it or it
exited on its own: call `/start` (or `/restart`, which keeps the state). The control API does not
expect `/reset` to start a stopped backend. Errors use the control API's `Error` schema,
`{"message": "..."}`.

`value` is a JSON literal, so it carries its type, and strings need their quotes URL-encoded:

```bash
curl -X POST "http://$CONTROL/change?flag=split-flag&value=%22on%22"  # the string "on"
curl -X POST "http://$CONTROL/change?flag=split-flag&value=42"        # the integer 42
curl -X POST "http://$CONTROL/change?flag=split-flag&value=true"      # the boolean true
```

Two behaviours look like bugs and are not:

- **`/healthz` reports the control API, not the backend.** During an outage scenario the backend is
  down on purpose, and the control API must stay reachable to end it. `POST /start` is the call that
  carries the readiness guarantee.
- **`/start` genuinely resets.** It rebuilds the document from the configuration's source, so a
  `/change` cannot leak into the next scenario.

### How the launchpad knows the proxy has caught up

A `200` from `/start`, `/change`, `/reset` or `/restart` promises that the very next evaluation sees
the new state. The launchpad never edits a published document: each change builds a new one,
numbers it, and stamps it with a top-level `launchpad_revision` (a counter that only goes up) and a
fresh `updated_at`. The endpoint then polls the proxy's `GET /api/v1/environment-document`, which
returns the document the proxy evaluates against, until it carries that revision or a later one,
and checks that `GET /api/v1/flags/` answers. It gives up with a `500` after 30 seconds, or at
once if the proxy process exits meanwhile. A `/reset` with nothing to reset publishes no new
document, and only checks that the proxy serves the current one.

The launchpad supervises the proxy process: if it exits without a `/stop` (a crash, a failed bind,
a `kill` inside the container), the launchpad logs the exit status and treats the proxy as
stopped, so the next `/start` launches a fresh one.

`launchpad_revision` is not part of Flagsmith's schema. The Edge Proxy keeps and serves it without
complaint, and the SDKs ignore it, as they ignore the other fields the real API sends that their
models do not declare.

The launchpad also serves `GET /api/v1/environment-document/` on `:8080`. That endpoint is for the
Edge Proxy, not for providers.

### What the Edge Proxy serves

On `:8000`, the standard Edge Proxy endpoints: `GET /api/v1/flags/`, `GET|POST /api/v1/identities/`,
`GET /api/v1/environment-document`, and `/proxy/health`, `/proxy/health/liveness`,
`/proxy/health/readiness`. `missing-flag` returns `404`, which the `FLAG_NOT_FOUND` scenario relies on.

## Configuration

The launchpad takes command-line flags. The image's defaults are what the TCK expects, so adoptions
normally change nothing.

| Flag | Default | Meaning |
| --- | --- | --- |
| `-port` | `8080` | control API port |
| `-flags` | `/flags/canonical-flags.json` | canonical flag set, used by the `default` configuration |
| `-configs` | `/configs` | directory of named configurations: `/start?config=foo` serves `/configs/foo.json` (see [Configurations](#configurations)) |
| `-poll` | `1` | Edge Proxy `api_poll_frequency_seconds` |

The Edge Proxy itself always listens on `:8000`, with endpoint caches disabled.

## Configurations

`/start?config=default` (or no `config`) serves the canonical flag set, translated as described in
[Flag translation](#flag-translation). Any other name loads `<configs>/<name>.json`, which must be a
Flagsmith **environment document**, the payload the real API serves from
`GET /api/v1/environment-document/`. These are for Flagsmith behaviour the canonical set cannot
express: multivariate weights, percentage splits, segment overrides and their priority, identity
overrides. [`configs/multivariate-segments.json`](configs/multivariate-segments.json)
is a worked example.

The document is served **verbatim**, apart from two top-level fields the launchpad sets on every
publish: `updated_at` and `launchpad_revision`. Unknown fields pass through untouched and numbers
keep their literal form.

Names are letters, digits, `_` and `-`, and resolve only inside the configs directory, so a name
cannot reach any other file. The launchpad checks only what the proxy needs to read the document at
all: `api_key`, `name`, `project.segments`, and the shape of each feature state. A document that
fails them makes `/start` answer `500` with the reason.

### Writing an environment document

The launchpad does not check these rules. A document that breaks them can load without complaint
and still evaluate wrongly, or fail only in an SDK's local evaluation.

- **`api_key` must be `provider-tck-client-key`.** The launchpad does not rewrite it, because it is
  evaluation input: the engine hashes `<api_key>_<identifier>` for multivariate and percentage-split
  bucketing.
- **Condition values are strings**, whatever they compare: `"value": "50"` for a 50% split,
  `"value": "3"` for a numeric trait.
- **Dates are RFC 3339 with a timezone**, e.g. `2026-01-01T00:00:00.000000Z`. Python accepts a naive
  timestamp; the Go engine does not.
- **No notes in the document**, such as a `$comment` key. An unknown top-level key is tolerated,
  as the `launchpad_revision` the launchpad adds shows, but the document is served verbatim to
  every local-evaluation SDK, so keep it to what Flagsmith's API would send plus that one stamp.
- **`PERCENTAGE_SPLIT` conditions carry `"property_": null`.**
- **Test segments with identity evaluation.** The proxy's `GET /api/v1/flags/` evaluates the
  environment without an identity, so it ignores trait and percentage-split segments altogether.
  Use `GET /api/v1/identities/?identifier=<id>` (with traits via `POST /api/v1/identities/`), or
  local evaluation with an identity.

## Flagsmith features

[`features/`](features) holds Gherkin features for Flagsmith behaviour the canonical TCK does not
ask about. Each one starts a named configuration from `configs/` and pins one thing every
Flagsmith SDK has to get the same, in local evaluation and through the Edge Proxy:

| Feature | Covers |
| --- | --- |
| `bucketing-multivariate`, `bucketing-weights`, `bucketing-reweight` | Which multivariate variant an identity lands on: the hashed key, variant order, zero and uneven weights, allocations under 100%, exact boundaries, Unicode and long identifiers, and which identities move when a weight changes. |
| `bucketing-percentage-split` | `PERCENTAGE_SPLIT` at 0, 50 and 100%, including a hash of exactly 50. |
| `bucketing-precision` | What integer weights and thresholds hide: float32 hashing at a 99.99 boundary, variants without an `id`, a 33.33% split, scaling by 9998 rather than 9999, and the re-hash of a hash of exactly 100. |
| `override-priority` | Identity override over segment override over environment default; segment priority and ties; enabled state; the document's `identity_overrides`. |
| `operators` | Every segment condition operator, with a trait passed as String, Integer, Float and Boolean. |
| `segment-rules` | `ANY`, `NONE` and `ALL` over conditions and over sub-rules, several top-level rules, and missing traits. |
| `refresh` | A running client sees a changed value, segment override and segment rule. |
| `hide-disabled-flags` | With `project.hide_disabled_flags` on, a disabled flag is still visible, disabled, in local evaluation and through the Edge Proxy with the server-side key, so an OpenFeature provider reports `DISABLED`, not `FLAG_NOT_FOUND`. |

308 test cases (scenarios and Examples rows) in all; 305 run in `@remote` and 305 in `@local`.

**Consuming them.** A harness, either an OpenFeature provider harness or one that drives a
Flagsmith SDK directly, implements the steps in [`features/STEPS.md`](features/STEPS.md) and runs
every scenario once per evaluation mode it supports, selecting by tag (`@local`, `@remote`). STEPS.md
also lists the tags a harness may or must exclude (`@disabled-value` for OpenFeature,
`@integral-float` where a runtime cannot tell 5.0 from 5, `@polling` for PHP,
`@engine-reference-debated` for operator rows whose answer is still being settled in
[engine-test-data#44](https://github.com/Flagsmith/engine-test-data/issues/44)), the tags a harness
runs although its SDK or provider may fail them (`@hide-disabled-flags`), and each SDK's
refresh-interval option. How to pin them is in
[Using the features from a harness](#using-the-features-from-a-harness).

**Expected values are generated, never hand-written.**
[`tools/generate-expected.py`](tools/generate-expected.py) evaluates every row against the
scenario's environment document with the Flagsmith Python SDK and flagsmith-flag-engine, pinned in
that file. So an expected value is what the Python reference engine computes. The Edge Proxy runs
the same libraries at its own versions (edge-proxy 2.24.0: flagsmith 6.2.2, flagsmith-flag-engine
11.1.1), which Renovate bumps apart from the generator's pins. The generator rewrites only the blocks between
`# BEGIN GENERATED <name>` and `# END GENERATED <name>`; the per-area logic is in
[`tools/expected/`](tools/expected). After changing a config or a row's inputs:

```bash
uv run tools/generate-expected.py           # rewrite the generated blocks
uv run tools/generate-expected.py --check   # what CI runs: exit 1 and print a diff if any is stale
uv run tools/check-features.py              # parse every feature, check steps, tags and headers
```

CI ([`features.yaml`](.github/workflows/features.yaml)) runs both, then builds the image, prints
the flagsmith and flagsmith-flag-engine versions its Edge Proxy runs next to the generator's pins,
and runs every `@remote` scenario against it over plain HTTP with
[`tools/verify-remote.py`](tools/verify-remote.py), so a disagreement between the reference engine
and the Edge Proxy fails there first. Differing versions alone do not fail the job; a row the Edge
Proxy answers differently does.

## Using the features from a harness

Consume a released tag, never a local checkout, and run the image of that same release. The image
already carries every configuration in `/configs`, so a harness starts one with
`POST /start?config=<name>` and mounts nothing. Feature files, STEPS.md, configurations and the
image tag move together, the same way the flagd providers consume
[flagd-testbed](https://github.com/open-feature/flagd-testbed).

### Go: the module

The repository root is a Go module, `github.com/aepfli/flagsmith-tck-testbed` (package `testbed`),
that embeds `features/` (with STEPS.md), `configs/` and `docker-compose.yaml`. The path will change
when the repository moves to the Flagsmith organisation.

```bash
go get github.com/aepfli/flagsmith-tck-testbed@vX.Y.Z
```

| API | What it is |
| --- | --- |
| `testbed.Features()` | `fs.FS` rooted at `features/`: every `*.feature` and `STEPS.md`; hand it to godog as `Options.FS` |
| `testbed.Configs()` | `fs.FS` rooted at `configs/`: `<name>.json` per named configuration |
| `testbed.FS()` | everything, laid out like the repository |
| `testbed.Image()` | the image of this release, `ghcr.io/aepfli/flagsmith-tck-testbed:X.Y.Z` (`ImageRepository`, `ImageTag`) |
| `testbed.ComposeYAML()`, `testbed.Materialize(dir)` | the compose file, as bytes or written to disk with the rest |
| `testbed.Version()` | the release, without the `v` |

```go
suite := godog.TestSuite{
	Options: &godog.Options{FS: testbed.Features(), Paths: []string{"."}, Tags: "@remote && ~@disabled-value"},
}
// start testbed.Image() with testcontainers or compose
```

Releases before 0.3.0 have no `go.mod`; until a tag has one, pin a pseudo-version of `main`.

### Java, JavaScript and Python: a git submodule at a tag

Add the repository as a submodule pinned to a release tag, with a `branch` line so Renovate proposes
new tags as version updates:

```bash
git submodule add https://github.com/aepfli/flagsmith-tck-testbed.git <path>/flagsmith-testbed
git -C <path>/flagsmith-testbed checkout vX.Y.Z
git config -f .gitmodules submodule.<path>/flagsmith-testbed.branch vX.Y.Z
```

Then read `<path>/flagsmith-testbed/features` as the feature directory, and run
`ghcr.io/aepfli/flagsmith-tck-testbed:X.Y.Z`, the same version as the tag: either use the
submodule's `docker-compose.yaml`, whose default is that image, or keep your own compose file with
its default moved to it whenever the submodule moves. CI must check submodules out
(`actions/checkout` with `submodules: recursive`, or `git submodule update --init` before the tests).

| Language | Feature directory | Where flagd does the same |
| --- | --- | --- |
| Java | `test-harness/features` as a plain `testResource` under the TCK's extensions path | java-sdk-contrib `providers/flagd/test-harness` |
| JavaScript | `features/` of the submodule, resolved from the suite file | js-sdk-contrib `libs/shared/flagd-core/test-harness` |
| Python | `features/` of the submodule, resolved from `conftest.py` | python-sdk-contrib `openfeature/test-harness` |

## Flag translation

[`flags/canonical-flags.json`](flags/canonical-flags.json) is the spec's canonical flag set, in
flagd's flag-definition format. [`launchpad/document.go`](launchpad/document.go) turns it into a
Flagsmith environment document.

- `feature_state_value` is natively boolean, integer or string. Flagsmith has no float or object
  type, so floats and objects are seeded as strings, which is what the providers expect.
- `state` maps onto `enabled`. The four `disabled-*` flags are served disabled with their values
  intact. Everything else is enabled, and booleans are modelled as values: a disabled flag resolves
  to the caller's default, which would defeat the falsy-value scenarios.
- The flag set is decoded with `UseNumber`, so `10.0` stays distinct from `10`. Otherwise
  `integral-float-flag` would be seeded as an integer and the lossless-coercion scenario would pass
  without coercing anything.
- `targeting-key-flag` is seeded as an **identity override**, because a targeting key is a Flagsmith
  identifier. Segments would be the wrong tool: they match on traits, and the canonical rule has none.

## Who uses it

These provider repositories run the TCK against this image (all pull requests are open at the time
of writing):

| Language | Repository | Pull request |
| --- | --- | --- |
| Go | open-feature/go-sdk-contrib | [#959](https://github.com/open-feature/go-sdk-contrib/pull/959) |
| Java | open-feature/java-sdk-contrib | [#1849](https://github.com/open-feature/java-sdk-contrib/pull/1849) |
| JavaScript | open-feature/js-sdk-contrib | [#1623](https://github.com/open-feature/js-sdk-contrib/pull/1623) |
| Python | Flagsmith/flagsmith-openfeature-provider-python | [#40](https://github.com/Flagsmith/flagsmith-openfeature-provider-python/pull/40) |

Each one points its TCK compose file at the image, uses the fixed server-side key and lets the TCK
own the stack.

Flagsmith-specific scenarios that go beyond the canonical TCK live in this repository; see
[Flagsmith features](#flagsmith-features).

## Limits

- The canonical set has no segments, and no canonical TCK scenario covers segment evaluation.
  The [Flagsmith features](#flagsmith-features) do, and CI evaluates their `@remote` rows against
  the image; their `@local` rows are only as checked as the harnesses that run them.
- No Postgres and no Django, so it does not show the control API surviving a database-backed
  Flagsmith stack.
- `/change`, `/restart` and `/reset` work and CI's smoke test checks them (state kept across
  `/restart`, restored by `/reset`, no republish on a no-op `/reset`, `409` while stopped, and
  recovery after the proxy is killed), but no provider declares an event or lifecycle capability
  yet, so no scenario drives them.

## Maintaining

### Releasing

Releases are cut by [release-please](https://github.com/googleapis/release-please) from Conventional
Commit titles. It keeps a release pull request open that bumps `version.txt`, `CHANGELOG.md` and the
image tag in `docker-compose.yaml` and in `testbed.go` (`ImageTag`, which the Go module exposes).
Do not edit `version.txt` by hand; `go test ./...` at the root fails if the three disagree.

Merging the release pull request tags `vX.Y.Z`, creates the GitHub release and publishes the image
as `X.Y.Z`, `X.Y` and `latest`, for `linux/amd64` and `linux/arm64`, after the same smoke test every
build runs. Pushes to `main` publish `main` and `sha-<commit>`. Pull requests build and smoke-test
the image but never push it.

### Testing the launchpad

The launchpad has unit tests that run it against a fake Edge Proxy. CI runs them, with `go vet`,
before it builds the image:

```bash
cd launchpad
go vet ./...
go test -race ./...
```

They read `../flags/canonical-flags.json` and `../configs`, and supervise `sleep` as the stand-in proxy process.

### Keeping the canonical flag set in sync

`flags/canonical-flags.json` is copied from
[`specification/assets/provider-tck/flags/canonical-flags.json`](https://github.com/open-feature/spec/blob/main/specification/assets/provider-tck/flags/canonical-flags.json)
in open-feature/spec (Apache-2.0, see [`flags/README.md`](flags/README.md)). When the spec changes it:

1. Copy the new file over `flags/canonical-flags.json` unchanged.
2. If it adds a flag or a new kind of rule, extend `launchpad/document.go`. An unrecognised
   targeting shape fails loudly by design; do not make it skip silently.
3. Bump `SPEC_REF` in [`.github/workflows/canonical-drift.yaml`](.github/workflows/canonical-drift.yaml)
   to the spec commit the file came from. That workflow compares the file byte for byte with the
   spec at `SPEC_REF`, so a hand edit fails it.
4. Open a pull request. The CI smoke test derives its key list from the file, so a flag the testbed
   does not serve fails the build.

### Bumping the Edge Proxy

The image is built `FROM flagsmith/edge-proxy`, pinned to 2.24.0 by tag and digest in the
[`Dockerfile`](Dockerfile). Renovate proposes Edge Proxy upgrades, bumping tag and digest together,
as `feat` commits, so merging one cuts a release. Before merging, check that:

- the launchpad's generated `config.json` is still accepted (keys are in `launchpad/proxy.go`),
- the proxy still polls `{api_url}/environment-document/` with an `X-Environment-Key` header,
- the CI smoke test passes, since it evaluates every canonical flag through the proxy,
- `tools/verify-remote.py` still passes every `@remote` case against the new image. The expected
  values come from the engine pinned in `tools/generate-expected.py`, which may differ from the
  engine the new Edge Proxy bundles, so a disagreement here means the two engines differ.

## Licence

BSD-3-Clause, see [`LICENSE`](LICENSE). The canonical flag set in `flags/` comes from the
OpenFeature specification and is Apache-2.0; see [`flags/README.md`](flags/README.md).
