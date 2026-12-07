# Step vocabulary for `override-priority.feature`

The steps `features/override-priority.feature` uses beyond [`STEPS.md`](STEPS.md), in the same
neutral wording: an OpenFeature provider harness and a plain Flagsmith SDK harness can both
implement them. Meant to be merged into `STEPS.md`; a step listed in both means the same thing.

## Steps reused from `STEPS.md`

`Given a Flagsmith environment with "<config>" configuration`,
`Given a String-flag with key "<key>" and a default value "<default>"`,
`When the flag is evaluated for identity "<identifier>"`,
`When the flag is evaluated for identity "<identifier>" with trait "<key>" = "<value>"`,
`Then the flag value should be "<value>"`.

## New steps

| Step | Meaning |
| --- | --- |
| `When the flag is evaluated for identity "<identifier>" with traits "<key1>" = "<value1>" and "<key2>" = "<value2>"` | As the one-trait step, with exactly these two string traits. |
| `When the flag is evaluated for identity "<identifier>" with <type> trait "<key>" = "<value>"` | As the one-trait step, but the trait is sent with a JSON type. `<type>` is `String` (the text as is), `Boolean` (`true`/`false`) or `Integer` (a base-10 integer). OpenFeature: a context attribute of that type. Plain SDK: a trait of that type. Remote mode must put the typed value on the wire (`"trait_value": true`, not `"true"`). |
| `When the flag is evaluated without an identity` | Environment flags. OpenFeature: an evaluation context with no targeting key and no attributes. Plain SDK: `get_environment_flags()`, then the flag. Remote mode: `GET /api/v1/flags/`. |
| `Then the flag should be enabled` | Plain SDK: the flag is present and `enabled` is true (`is_feature_enabled(key)`). OpenFeature: the reason is not `DISABLED` and the error code is empty. |
| `Then the flag should be disabled` | Plain SDK: the flag is present and `enabled` is false. OpenFeature: the value is the caller's default, the reason is `DISABLED`, and the error code is empty -- the TCK's `@disabled-flags` contract. A provider that raises instead (FINDINGS.md #16) fails this step. |
| `Then the disabled flag's configured value should be "<value>"` | Plain SDK only: the flag's `value` (`get_feature_value(key)`), read although the flag is disabled. Only in `@disabled-value` scenarios. |

A scenario may evaluate more than once (`When ...` then `And the flag is evaluated ...`) on the
same client; `Then` steps assert the **last** evaluation. Earlier evaluations exist to leave state
behind in the SDK, which the last one must not see.

## Tags

| Tag | Meaning |
| --- | --- |
| `@flagsmith-override-priority` | The feature group (line 1). |
| `@local`, `@remote` | As in `STEPS.md`. Every scenario here carries both. |
| `@priority-tie` | Two matching segment overrides with equal priority; the engine keeps the first in `project.segments` order. A harness whose SDK documents another tie rule may exclude it, but should say so. |
| `@identity-overrides` | The `identity_overrides` section of the environment document, matched by exact identifier. Other scenarios use identity overrides too; this one is about the section itself. |
| `@disabled-value` | Reads the configured value of a disabled flag. **OpenFeature harnesses exclude it**: a provider must return the caller's default for a disabled flag. |

## Expected values

Every Examples table and `Then the flag value` line under a `# generated` comment is written by
[`tools/generate-override-priority.py`](../tools/generate-override-priority.py) from
`launchpad/configs/overrides-priority.json`, never by hand. After editing the document or a row's
inputs, run `uv run --script tools/generate-override-priority.py`; `--check` fails if the file
is stale, and `--cases` prints every evaluation as JSON for checking an SDK directly.
