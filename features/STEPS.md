# Step vocabulary for `features/`

Every step a Flagsmith feature in this directory uses, and what a harness must do for it. The
wording is deliberately neutral: an OpenFeature provider harness and a plain Flagsmith SDK harness
(in the style of Flagsmith/sdk-spec) can both implement it without contortion.

Other feature groups keep their own list beside this one (`STEPS-<group>.md`); a step listed in
more than one file means the same thing everywhere.

## Tags

| Tag | Meaning |
| --- | --- |
| `@local` | Run with the SDK evaluating locally: it fetches the environment document (`GET /api/v1/environment-document/`, server-side key) and runs its own engine. |
| `@remote` | Run with the SDK evaluating remotely, against the Edge Proxy (`/api/v1/flags/`, `/api/v1/identities/`). |
| `@flagsmith-<group>` | The feature group, on line 1 of each file (e.g. `@flagsmith-bucketing`). Lets an adopter take or skip a whole group. |

Every scenario carries `@local`, `@remote` or both. A harness runs each scenario once per mode it
supports and selects with a tag expression (`@local`, `@remote`). A scenario with neither tag is a
mistake.

## Steps

| Step | Meaning |
| --- | --- |
| `Given a Flagsmith environment with "<config>" configuration` | `POST /start?config=<config>` on the control API, then create a **fresh** client (OpenFeature: set a new provider and wait for READY) in the scenario's mode. May appear more than once in a scenario: each occurrence replaces the environment and the client, so nothing cached from the previous document survives. |
| `Given a String-flag with key "<key>" and a default value "<default>"` | The flag the following `When` evaluates, and the value the caller passes as its default. Same wording and meaning as the OpenFeature TCK step. A plain SDK harness that has no caller default uses `<default>` when the flag is absent. |
| `When the flag is evaluated for identity "<identifier>"` | Evaluate the flag as a string for the Flagsmith identity `<identifier>` with no traits. OpenFeature: the targeting key is `<identifier>`, nothing else in the context. Plain SDK: `get_identity_flags(<identifier>)`, then the flag's value. |
| `When the flag is evaluated for identity "<identifier>" with trait "<key>" = "<value>"` | As above, with exactly one trait `<key>` whose value is the string `<value>`. OpenFeature: a context attribute `<key>` = `<value>` beside the targeting key. |
| `Then the flag value should be "<value>"` | The evaluated value, as a string, equals `<value>` byte for byte. |

The identifier is passed through **unchanged**: no trimming, case folding or Unicode
normalisation, in the harness or in the transport. Several examples exist to catch exactly those.

## Examples tables

Columns no step reads (`hash`, `why`) are documentation: the bucket percentage the reference
engine computed and the reason the row exists. Tables between `# BEGIN GENERATED` and
`# END GENERATED` are written by `tools/generate-expected.py`; edit the generator or the config,
never the table.
