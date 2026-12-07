# flagsmith-tck-testbed

A Flagsmith backend for the OpenFeature **provider conformance suite** (the provider TCK). It runs
the real Flagsmith [Edge Proxy](https://github.com/Flagsmith/edge-proxy) and exposes the HTTP
control API the TCK drives, so every OpenFeature Flagsmith provider can be tested against the same
known flag state.

Image: `ghcr.io/flagsmith/flagsmith-tck-testbed`

> Version 0.1.0 was published as `ghcr.io/aepfli/flagsmith-tck-testbed`, before the repository
> moved to the Flagsmith organisation. Use the `ghcr.io/flagsmith/...` name for anything newer.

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
docker run -d --name flagsmith-tck -P ghcr.io/flagsmith/flagsmith-tck-testbed:<version>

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
| `POST /start?config=<name>` | Rebuilds the environment document from the named configuration (default `default`, the canonical set), starts the proxy if needed, and returns only once a real evaluation through the proxy serves the seeded state. Unknown configuration: `400`. |
| `POST /stop` | Kills the Edge Proxy. The container and the control API stay up. |
| `POST /restart?seconds=<n>` | Kills the proxy, waits `n` seconds (default 0), starts it again and waits until it serves. Flag state is preserved. |
| `POST /change` | Toggles `changing-flag` between `foo` and `bar` and returns once the new value is served. `409` before the first `/start`. |
| `POST /reset` | Restores the state seeded by the last `/start` without restarting the proxy. `409` before the first `/start`. |
| `GET /healthz` | `200` while the control API is up. |

Errors are returned as JSON, `{"error": "..."}`.

Two behaviours look like bugs and are not:

- **`/healthz` reports the control API, not the backend.** During an outage scenario the backend is
  down on purpose, and the control API must stay reachable to end it. `POST /start` is the call that
  carries the readiness guarantee.
- **`/start` genuinely resets.** It rebuilds the document from the canonical source, so a `/change`
  cannot leak into the next scenario.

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
| `-configs` | `/configs` | directory of named configurations: `/start?config=foo` loads `/configs/foo.json` |
| `-poll` | `1` | Edge Proxy `api_poll_frequency_seconds` |

The Edge Proxy itself always listens on `:8000`, with endpoint caches disabled.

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

Flagsmith-specific scenarios that go beyond the canonical TCK, such as bucketing, segment splits and
override priority, are planned to live in this repository.

## Limits

- No segments, so segment evaluation is untested.
- No Postgres and no Django, so it does not show the control API surviving a database-backed
  Flagsmith stack.
- `/change`, `/restart` and `/reset` work and CI checks them, but no provider declares an event or
  lifecycle capability yet, so no scenario drives them.

## Maintaining

### Releasing

Releases are cut by [release-please](https://github.com/googleapis/release-please) from Conventional
Commit titles. It keeps a release pull request open that bumps `version.txt`, `CHANGELOG.md` and the
image tag in `docker-compose.yaml`. Do not edit `version.txt` by hand.

Merging the release pull request tags `vX.Y.Z`, creates the GitHub release and publishes the image
as `X.Y.Z`, `X.Y` and `latest`, for `linux/amd64` and `linux/arm64`, after the same smoke test every
build runs. Pushes to `main` publish `main` and `sha-<commit>`. Pull requests build and smoke-test
the image but never push it.

### Keeping the canonical flag set in sync

`flags/canonical-flags.json` is copied from
[`specification/assets/provider-tck/flags/canonical-flags.json`](https://github.com/open-feature/spec/blob/main/specification/assets/provider-tck/flags/canonical-flags.json)
in open-feature/spec (Apache-2.0, see [`flags/README.md`](flags/README.md)). When the spec changes it:

1. Copy the new file over `flags/canonical-flags.json` unchanged.
2. If it adds a flag or a new kind of rule, extend `launchpad/document.go`. An unrecognised
   targeting shape fails loudly by design; do not make it skip silently.
3. Open a pull request. The CI smoke test derives its key list from the file, so a flag the testbed
   does not serve fails the build.

### Bumping the Edge Proxy

The image is built `FROM flagsmith/edge-proxy`, pinned to 2.24.0 by tag and digest in the
[`Dockerfile`](Dockerfile). Renovate proposes Edge Proxy upgrades, bumping tag and digest together,
as `feat` commits, so merging one cuts a release. Before merging, check that:

- the launchpad's generated `config.json` is still accepted (keys are in `launchpad/proxy.go`),
- the proxy still polls `{api_url}/environment-document/` with an `X-Environment-Key` header,
- the CI smoke test passes, since it evaluates every canonical flag through the proxy.

## Licence

BSD-3-Clause, see [`LICENSE`](LICENSE). The canonical flag set in `flags/` comes from the
OpenFeature specification and is Apache-2.0; see [`flags/README.md`](flags/README.md).
