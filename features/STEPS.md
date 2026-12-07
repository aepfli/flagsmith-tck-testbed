# Steps and tags for `features/`

Every step and tag the Flagsmith features in this directory use, and what a harness must do for
each. The wording is neutral on purpose: two kinds of harness implement the same vocabulary.

- An **OpenFeature harness** drives a Flagsmith OpenFeature provider through the OpenFeature SDK.
  The steps that overlap with the OpenFeature provider TCK use the TCK's wording and meaning.
- A **plain SDK harness** drives a Flagsmith SDK directly, in the style of Flagsmith/sdk-spec.

`tools/check-features.py` holds the same steps as patterns and fails CI on a step that is not
listed here; to add a step, add it to both. It reads the allowed tags from the [Tags](#tags) table
itself, so a new tag needs only its row there. It also fails on a step that names a config
`configs/` does not have.

## Files

| Feature | Group tag | Configs (`configs/`) | What it pins |
| --- | --- | --- | --- |
| `bucketing-multivariate.feature` | `@flagsmith-bucketing` | `bucketing-multivariate` | Which variant an identity lands on, across UUIDs, case variants, Unicode and a 1 KB identifier. |
| `bucketing-weights.feature` | `@flagsmith-bucketing` | `bucketing-weights` | Zero, uneven, under-100% and single-variant weights, at their exact boundaries. |
| `bucketing-reweight.feature` | `@flagsmith-bucketing` | `bucketing-reweight-before`, `-after` | Changing a weight moves exactly the identities hashed into the moved range. |
| `bucketing-precision.feature` | `@flagsmith-bucketing` | `bucketing-precision` | What integer weights and thresholds hide: a hash 2e-6 below a 99.99 boundary, variants without an `id`, a 33.33 split, the scaling by 9998 at a 75 boundary, and the re-hash of a hash of exactly 100. |
| `bucketing-percentage-split.feature` | `@flagsmith-bucketing` | `bucketing-percentage-split` | `PERCENTAGE_SPLIT` at 0, 50 and 100, including a hash of exactly 50 (`<=`, not `<`). |
| `override-priority.feature` | `@flagsmith-override-priority` | `overrides-priority` | Identity override over segment override over environment default; segment priority; ties; enabled state. |
| `operators.feature` | `@flagsmith-operators` | `operators` | Every segment condition operator, fed a trait as String, Integer, Float and Boolean. |
| `segment-rules.feature` | `@flagsmith-segment-rules` | `segment-rules` | ANY, NONE and ALL over conditions and over sub-rules, several top-level rules, and missing traits. |
| `refresh.feature` | `@flagsmith-refresh` | `refresh-before`, `refresh-after` | A running client sees a changed value, segment override and segment rule. |
| `hide-disabled-flags.feature` | `@flagsmith-hide-disabled-flags` | `hide-disabled-flags` | With `project.hide_disabled_flags` on, a disabled flag is still visible, disabled, in local evaluation (and through the Edge Proxy with the server-side key), so an OpenFeature provider reports `DISABLED`. |

## How a harness runs a scenario

- **Once per mode.** Every scenario carries `@local`, `@remote` or both. A harness runs it once in
  each mode it supports, selected by tag expression, against the same expected values: local ==
  expected == remote.
- **The configuration step is in every scenario, never in a `Background`.** Each scenario starts
  with `Given a stable provider with "<config>" configuration` (in `refresh.feature`, after the one
  step that configures the client it creates). Three reasons: a refresh scenario has to set the
  client's interval before the client exists; a reweight scenario starts a second configuration
  mid-scenario; and a scenario that names its document reads, and fails, on its own.
- **A fresh client per configuration step.** Nothing cached from an earlier scenario or document
  survives. Switching the document under a running client is a different step,
  `When the Flagsmith environment is replaced by the "<config>" configuration`.
- **Ready means the document has arrived.** Every "wait for `READY`" below means "ready to
  evaluate". In `@local` mode a harness must also wait until the client has fetched the first
  environment document before it evaluates. A provider that reports `READY` before that (the Java
  provider has no `initialize()`, so it is `READY` as soon as it is set) does not get to skip the
  wait: the harness waits on the document itself, by polling the client, or by building the
  Flagsmith client so it fetches the document before returning.
- **The last evaluation counts.** A scenario may evaluate more than once on the same client
  (`When ...`, then `And the flag is evaluated ...`). `Then` steps assert the **last** evaluation;
  earlier ones exist to leave state behind that the last one must not see.
- **Identifiers and trait values pass through unchanged**: no trimming, case folding or Unicode
  normalisation, in the harness or in the transport. Several rows exist to catch exactly that.
- **Remote mode caches nothing.** Every evaluation reaches the Edge Proxy. Java, .NET, Node and
  PHP have an opt-in client cache; leave it off.

Connection details (Edge Proxy URL, control API, the fixed server-side key
`ser.provider-tck-server-key`) are in the README's "Connecting a provider" section.

## Tags

| Tag | Where | What a harness must do |
| --- | --- | --- |
| `@local` | Scenario | Run with the SDK evaluating locally: it fetches the environment document (`GET /api/v1/environment-document/`, server-side key) and runs its own engine. OpenFeature: the provider in local-evaluation mode. |
| `@remote` | Scenario | Run with the SDK evaluating remotely against the Edge Proxy (`GET /api/v1/flags/`, `POST /api/v1/identities/`). |
| `@flagsmith-bucketing`, `@flagsmith-override-priority`, `@flagsmith-operators`, `@flagsmith-segment-rules`, `@flagsmith-refresh`, `@flagsmith-hide-disabled-flags` | Feature (line 1) | The feature group. Lets an adopter take or skip a whole group. No behaviour of its own. |
| `@priority-tie` | Scenario | Two matching segment overrides with equal priority; the engine keeps the first in `project.segments` order. Run it. A harness whose SDK documents another tie rule may exclude it, and must say so. |
| `@identity-overrides` | Scenario | Exercises the document's `identity_overrides` section itself: exact identifier match (no case folding, trimming or prefix match), and an identifier containing a comma. Run it. Local mode needs an SDK that maps `identity_overrides` from the environment document; an SDK version that does not may exclude it, and must say so. |
| `@disabled-value` | Scenario | Reads the configured value of a disabled flag, which **only a plain SDK harness can read**. **Every OpenFeature harness excludes it** (e.g. `@local and not @disabled-value`): a provider must return the caller's default for a disabled flag, so no OpenFeature API exposes the value. Plain SDK harnesses run it. Every scenario with the step `Then the disabled flag's configured value should be` carries this tag, and no other step needs it. |
| `@integral-float` | Examples | Rows pass a Float with an integral value (`5.0`) and need it to reach the engine as a float, distinct from Integer `5`. A runtime with one number type (JavaScript) cannot express that, and neither can a client whose JSON encoder writes `5.0` as `5` (Go's `encoding/json`) in `@remote`. A harness that cannot keep the two apart excludes the tag and says so. Sent as `5`, two rows change outcome at the Edge Proxy (`regex-digits`, `in-5-6-7`). |
| `@engine-reference-debated` | Examples | Rows whose expected value is the Python reference engine's answer to a type-coercion question Flagsmith has not settled for every engine ([engine-test-data#44](https://github.com/Flagsmith/engine-test-data/issues/44)): a number-like String trait compared as a number (`"3123"` CONTAINS `"12"` is out), a Boolean against a condition that is not `true`/`false`, a Float in `IN`, and similar. Run them: they are today's reference behaviour, and the Edge Proxy serves them. An SDK whose engine disagrees may be right; a harness may report these rows apart, or exclude the tag and say so. Only `operators.feature` has them. |
| `@float-boundary` | Scenario | Targets float32 hashing: a hash 2e-6 below a 99.99 variant boundary, which float32 rounds onto the boundary. Run it; the tag only names the bug class. |
| `@variant-without-id` | Scenario | Targets the variant order when a multivariate value has no `id`: the engine orders by the full 128-bit `mv_fs_value_uuid`. Run it; the tag only names the bug class. |
| `@decimal-threshold` | Scenario | Targets a `PERCENTAGE_SPLIT` threshold of `33.33` parsed as an integer. Run it; the tag only names the bug class. |
| `@hash-scaling` | Scenario | Targets the bucket's scaling: `md5 % 9999` divided by 9998, not 9999. Bucket 7499 is 75.0050, just above a 75 boundary, and 74.9975 under the off-by-one. Run it; the tag only names the bug class. |
| `@hash-100` | Scenario | Targets the re-hash: an identity whose bucket scales to exactly 100 is hashed again with its ids repeated. An SDK that keeps 100 serves the control value or leaves the identity out of a split. Run it; the tag only names the bug class. |
| `@hide-disabled-flags` | Scenario | Asserts that a disabled flag is visible and disabled while the project has `hide_disabled_flags` on. The setting is API-side: current SDKs ignore it in local evaluation (Python 4.0+, Go 5.0+, Node 7.0+, Java 8.0+), and the Edge Proxy applies it only to client-side keys, never to the TCK's server-side key. OpenFeature can report `DISABLED` only for a flag the SDK can see; a hidden flag resolves to `FLAG_NOT_FOUND`. **Run it.** An SDK that still hides disabled flags locally (flagsmith-nodejs 6.x, flagsmith-java-client 7.x) fails it, and so does a provider that reports a disabled flag as an error (`GENERAL`) instead of reason `DISABLED`: that is what the scenarios exist to show. Excluding the TCK's `@disabled-flags` does not cover this tag; a harness that excludes it must say so. Every scenario that starts a config with `project.hide_disabled_flags` on and asserts `Then the flag should be disabled` carries this tag (`tools/check-features.py` enforces it). |
| `@polling` | Scenario | Needs a client that refreshes the environment document by itself, in the background, at a configurable interval. **PHP excludes it** (see [Refresh intervals](#refresh-intervals)). |

A scenario with neither `@local` nor `@remote` is a mistake; `tools/check-features.py` rejects it.

## Steps

`<...>` is a parameter. Every quoted parameter is a string as written; nothing is unescaped.

### Environment and client

| Step | OpenFeature harness | Plain SDK harness |
| --- | --- | --- |
| `Given the Flagsmith client refreshes its environment every <n> second(s)` | Comes before the configuration step and applies to the client it creates. `@local`: configure the provider (or the Flagsmith client it wraps) to refresh the environment document every `<n>` seconds. `@remote`: ignore it. | Same, on the Flagsmith client. See [Refresh intervals](#refresh-intervals) for each SDK's option and traps. |
| `Given a stable provider with "<config>" configuration` | The OpenFeature TCK's own step (`a {} provider with {string} configuration` in the Java TCK, `ProviderSteps`): `POST /start?config=<config>` on the control API, then set a **new** provider in the scenario's mode and wait for `READY` (and, `@local`, for the first document: see [above](#how-a-harness-runs-a-scenario)). May appear more than once in a scenario: each occurrence replaces the environment and the provider. A harness built on a language TCK uses the TCK's step as is. | "Provider" is the TCK's word for the thing under test; here it is the Flagsmith client. `POST /start?config=<config>`, then build a **new** Flagsmith client in the scenario's mode (`@local`: it has fetched the document before the first evaluation). Only `stable` occurs. |
| `When the environment value of flag "<flag>" is changed to "<value>"` | `POST /change?flag=<flag>&value=<value as a JSON string>`, i.e. `value=%22after%22`. Returns once the Edge Proxy serves the change. Does **not** touch the provider. | Same. Does not touch the client. |
| `When the Flagsmith environment is replaced by the "<config>" configuration` | `POST /start?config=<config>`, and **keep** the provider: this is the running client seeing a new document. Not the configuration step: it creates nothing. Used where `/change` cannot express the change (a segment override's value, a segment's rules). | Same; keep the client. |

### The flag

| Step | OpenFeature harness | Plain SDK harness |
| --- | --- | --- |
| `Given a String-flag with key "<key>" and a default value "<default>"` | The flag the following evaluation reads as a string, and the default the caller passes. Same wording and meaning as the OpenFeature TCK step. | The flag the following evaluation reads. `<default>` is the value to report when the flag is absent from the result. |

### Evaluation

Each step evaluates the flag from the previous step, as a string, and keeps the result (value,
enabled state, reason) for the `Then` steps.

**Traits are top-level context attributes.** An OpenFeature harness passes every trait as a
top-level attribute of the evaluation context, beside the targeting key:
`{targetingKey: "<identifier>", "<key>": <value>}`. That is how OpenFeature carries user attributes,
and it is what these steps mean. It never nests them in a `traits` object or any other
provider-specific shape. A provider that reads traits only from somewhere else (the JS provider
reads only `context.traits`) fails the trait rows. That is a provider bug the scenarios exist to
expose, and the harness must not work around it.

| Step | OpenFeature harness | Plain SDK harness |
| --- | --- | --- |
| `When the flag is evaluated for identity "<identifier>"` | Context: targeting key `<identifier>`, nothing else. | `get_identity_flags(<identifier>)` with no traits, then the flag. |
| `When the flag is evaluated for identity "<identifier>" with trait "<key>" = "<value>"` | As above, plus one top-level context attribute `<key>` = `<value>` (a string). | As above, with exactly one trait `<key>` whose value is the string `<value>`. |
| `When the flag is evaluated for identity "<identifier>" with traits "<key1>" = "<value1>" and "<key2>" = "<value2>"` | As above, with exactly these two top-level string attributes. | As above, with exactly these two string traits. |
| `When the flag is evaluated for identity "<identifier>" with trait "<key>" of type "<type>" = "<value>"` | One top-level context attribute of that type. `<type>` uses the TCK's names: `String` (the text as is, `""` included), `Integer` (a whole number), `Float` (a double; `5.0` stays a float), `Boolean` (`true` / `false`). | One trait whose value is the language's native value of that type. |
| `When the flag is evaluated without an identity` | Context with no targeting key and no attributes. | `get_environment_flags()`, then the flag. Remote mode: `GET /api/v1/flags/`. |

For the typed steps, the harness must not convert the value further: passing `"5"` as text and `5`
as a number is the point of the rows. In `@remote` the type must reach the wire
(`"trait_value": true`, `5`, `5.0`, not `"true"`). The untyped `with trait "<key>" = "<value>"` is
the typed step with `String`. There is one typed spelling; the quoted `<type>` covers all four
types, `Float` included.

### Assertions

| Step | OpenFeature harness | Plain SDK harness |
| --- | --- | --- |
| `Then the flag value should be "<value>"` | The evaluated value equals `<value>` byte for byte. | The flag's value as a string (the default if the flag is absent) equals `<value>` byte for byte. |
| `Then within <n> seconds the flag value should become "<value>"` | Repeat the scenario's most recent evaluation (same flag, identity and attributes) at most every 250 ms until its value is `<value>`; fail if it is not after `<n>` seconds. Never sleep the whole time and check once. | Same, repeating the same SDK call. |
| `Then the flag should be enabled` | The reason is not `DISABLED` and the error code is empty. | The flag is present and `enabled` is true (`is_feature_enabled(key)`). |
| `Then the flag should be disabled` | The value is the caller's default, the reason is `DISABLED`, and the error code is empty: the TCK's `@disabled-flags` contract. A provider that raises instead fails this step. | The flag is present and `enabled` is false. |
| `Then the disabled flag's configured value should be "<value>"` | Not implementable: an OpenFeature provider returns the caller's default for a disabled flag, so the configured value never reaches the harness. Occurs only in `@disabled-value` scenarios (`tools/check-features.py` enforces the tag); exclude them with `not @disabled-value`. | The flag's `value` (`get_feature_value(key)`), read although the flag is disabled. |

## Refresh intervals

A harness sets the interval on the Flagsmith client it builds. `<n>` is 1 in every scenario, a whole
number of seconds, so every SDK below can take it. Never pass 0: several SDKs treat it as a
special value. From the SDK sources at the commits shown:

| SDK | Option | Unit | Trap |
| --- | --- | --- | --- |
| Python (84c732a) | `environment_refresh_interval_seconds` | seconds (int or float) | Fetches in the constructor, then polls on a thread. |
| Node (1d09d82) | `environmentRefreshIntervalSeconds` | seconds (fractions allowed) | `0` silently becomes 60. The first poll is one interval after construction. |
| Java (b636a84) | `withEnvironmentRefreshIntervalSeconds(Integer)` | whole seconds | `0` polls in a tight loop. |
| Go (2992cd5) | `WithEnvironmentRefreshInterval(time.Duration)` | `Duration` | `0` panics. |
| .NET (fa256be) | `EnvironmentRefreshInterval` | `TimeSpan` | |
| Ruby (2de8165) | `environment_refresh_interval_seconds` | seconds | Stops polling for good after more than 10 failures in a row. |
| Rust (3203f2a) | `environment_refresh_interval_mills` | milliseconds | |
| Elixir (84bbffe) | `environment_refresh_interval_milliseconds` | milliseconds | Poller starts on the first flag call; a non-positive value becomes 60000. |
| PHP (520df5c) | `withEnvironmentTtl(int)` | seconds | **No background refresh**: the document is re-fetched only when the application calls `updateEnvironment()`. Excludes `@polling`. |

OpenFeature providers: the Java provider exposes `localEvaluation` and
`environmentRefreshIntervalSeconds` as provider options and builds its own client; the Go, JS and
Python providers take a client the harness builds, so the harness sets the option on that client.

## Expected values and Examples tables

Every expected value is generated from the exact environment document the scenario starts with, by
[`tools/generate-expected.py`](../tools/generate-expected.py) (the Flagsmith Python SDK and
flagsmith-flag-engine, pinned in that file). It rewrites only what sits
between `# BEGIN GENERATED <name>` and `# END GENERATED <name>`: an Examples table, or a single
`Then the flag value should be` step. Edit the generator's inputs or the config, never a generated
block. `refresh.feature` has no generated blocks: its values are the configs' literal values.

The generator also checks the steps around each block. It replays every scenario through the
reference client, step by step, and fails if a `Then` does not hold, or if a step evaluates a
config, flag, identity or trait (with its type) that the block's generator did not evaluate. So
editing a step without regenerating, or regenerating from inputs the steps do not use, fails
`--check` even when the value happens to stay the same.

The pins are the libraries the Edge Proxy runs, not necessarily its versions: the image's Edge
Proxy brings its own (edge-proxy 2.24.0 runs flagsmith 6.2.2 and flagsmith-flag-engine 11.1.1).
An expected value is what the **Python reference engine** computes at the pins. CI shows that the
image serves the same: it prints the versions the image runs and runs every `@remote` row against
it (`tools/verify-remote.py`). Where engines in other languages may legitimately disagree, the rows
are tagged `@engine-reference-debated`.

Columns no step reads (`hash`, `why`, `what changed`) are documentation: the bucket percentage the
reference engine computed, and why the row exists.

`uv run tools/generate-expected.py --cases cases.json` writes every evaluation the generator made,
per area, as JSON, for checking an SDK directly without a harness.

## Changes to the steps

What a harness changes, mechanically, when it moves to a newer version of these features. Newest
first. Expected values and the scenarios themselves did not change: only the step text.

### Unreleased (breaking)

| Old step | New step |
| --- | --- |
| `Given a Flagsmith environment with "<config>" configuration` (also as `And ...`) | `Given a stable provider with "<config>" configuration`: the OpenFeature TCK's step, same meaning (start the config, then a new provider, `READY`). A harness that aliased one to the other drops the alias. |
| `When the flag is evaluated for identity "<identifier>" with <type> trait "<key>" = "<value>"` | `When the flag is evaluated for identity "<identifier>" with trait "<key>" of type "<type>" = "<value>"`: the one typed-trait spelling. Only `override-priority.feature` used the old one. |

Unchanged on purpose: `When the Flagsmith environment is replaced by the "<config>" configuration`
keeps the running provider, so it is not the configuration step. Clarified, not changed:
`@disabled-value` is plain-SDK only, and `@local` evaluates only after the first environment
document has arrived.
