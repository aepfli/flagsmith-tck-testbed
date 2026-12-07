# Steps for `operators.feature` and `refresh.feature`

The steps these two features add to [STEPS.md](STEPS.md). Everything in STEPS.md (tags, the
environment step, the flag step, the evaluation steps, the value assertion) applies unchanged; a
step listed in both files means the same thing.

## Tags

| Tag | Meaning |
| --- | --- |
| `@flagsmith-operators`, `@flagsmith-refresh` | Feature groups, as in STEPS.md. |
| `@integral-float` | On `Examples:` blocks. The row passes a Float with an integral value (`5.0`) and needs it to reach the engine as a float, distinct from Integer `5`. A runtime with one number type (JavaScript) cannot express that, and neither can a client whose JSON encoder writes `5.0` as `5` (Go's `encoding/json`) in `@remote`. A harness that cannot keep the two apart excludes the tag and says so. Sent as `5`, two of these rows change outcome at the Edge Proxy (`regex-digits` and `in-5-6-7`). |
| `@polling` | Needs a client that refreshes the environment document by itself, in the background, at a configurable interval. PHP excludes it (see below). |

## Operator steps

| Step | Meaning |
| --- | --- |
| `When the flag is evaluated for identity "<identifier>" with trait "<key>" of type "<type>" = "<value>"` | As STEPS.md's trait step, but the trait has a type. `<type>` uses the OpenFeature TCK's names: `String` (the text as is, `""` included), `Integer` (a whole number), `Float` (a double; `5.0` stays a float), `Boolean` (`true` / `false`). OpenFeature: a context attribute of that type beside the targeting key. Plain SDK: a trait whose value is the language's native value of that type. The harness must not convert the value further: passing `"5"` as text and `5` as a number is the point of the rows. Where a provider reads traits from somewhere other than top-level attributes (the JS provider reads `context.traits`), the harness puts the trait there, with its type. |

The untyped STEPS.md step (`with trait "<key>" = "<value>"`) is the same as this step with
`of type "String"`.

Tables in `operators.feature` sit between `# BEGIN GENERATED-OPERATORS` and
`# END GENERATED-OPERATORS` and are written by `tools/generate-operators.py`. The marker is not
STEPS.md's `# BEGIN GENERATED`, which belongs to `tools/generate-expected.py`. Columns no step reads
(`why`, `hash`) are documentation, as in STEPS.md.

## Refresh steps

| Step | Meaning |
| --- | --- |
| `Given the Flagsmith client refreshes its environment every <n> second(s)` | Comes before `a Flagsmith environment with ...`. The client that step creates refreshes the environment document every `<n>` seconds (`@local`). In `@remote` the harness ignores it, but its remote client must still have no client-side flag cache (every evaluation reaches the Edge Proxy). |
| `When the environment value of flag "<flag>" is changed to "<value>"` | `POST /change?flag=<flag>&value=<value as a JSON string>`, i.e. `value=%22after%22`. Returns once the Edge Proxy serves the change. Does **not** touch the client. |
| `When the Flagsmith environment is replaced by the "<config>" configuration` | `POST /start?config=<config>`. Unlike `a Flagsmith environment with ...`, the client is **kept**: this is the running client seeing a new document. Used where `/change` cannot express the change (a segment override's value, a segment's rules). |
| `Then within <n> seconds the flag value should become "<value>"` | Repeat the scenario's most recent evaluation (same flag, identity and traits), at most every 250 ms, until its value is `<value>`; fail if it is not after `<n>` seconds. Never sleep the whole time and check once. |

### Configuring the refresh interval

A harness sets the interval on the Flagsmith client it builds. `<n>` is 1 in every scenario, a
whole number of seconds, so every SDK below can take it. From the SDK sources at the commits shown:

| SDK | Option | Unit | Notes |
| --- | --- | --- | --- |
| Python (84c732a) | `environment_refresh_interval_seconds` | seconds (int or float) | Fetches in the constructor, then polls on a thread. |
| Node (1d09d82) | `environmentRefreshIntervalSeconds` | seconds (fractions allowed) | `0` silently becomes 60. The first poll is one interval after construction. |
| Java (b636a84) | `withEnvironmentRefreshIntervalSeconds(Integer)` | whole seconds | `0` polls in a tight loop. |
| Go (2992cd5) | `WithEnvironmentRefreshInterval(time.Duration)` | Duration | `0` panics. |
| .NET (fa256be) | `EnvironmentRefreshInterval` | `TimeSpan` | |
| Ruby (2de8165) | `environment_refresh_interval_seconds` | seconds | Stops polling for good after more than 10 failures in a row. |
| Rust (3203f2a) | `environment_refresh_interval_mills` | milliseconds | |
| Elixir (84bbffe) | `environment_refresh_interval_milliseconds` | milliseconds | Poller starts on the first flag call; a non-positive value becomes 60000. |
| PHP (520df5c) | `withEnvironmentTtl(int)` | seconds | **No background refresh**: the document is re-fetched only when the application calls `updateEnvironment()`. Excludes `@polling`. |

OpenFeature providers: the Java provider exposes `localEvaluation` and
`environmentRefreshIntervalSeconds` as provider options and builds its own client; the Go, JS and
Python providers take a client the harness builds, so the harness sets the option on that client.

Remote clients cache nothing by default in any of these SDKs (Java, .NET, Node and PHP have an
opt-in cache); a harness must leave it off, or `@remote` refresh scenarios see a stale value.
