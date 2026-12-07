@flagsmith-override-priority
Feature: Flagsmith: precedence of identity overrides, segment overrides and environment defaults

  # Every Flagsmith SDK must resolve the same environment document to the same flags. The engine
  # rule itself ("lowest priority number wins", identity overrides above every segment) is already
  # pinned by Flagsmith/engine-test-data, at the level of the engine's evaluation context. What
  # that suite cannot reach is the step before it: each SDK's mapping of the *environment
  # document* -- `feature_states`, `project.segments[].feature_states[].feature_segment.priority`,
  # `identity_overrides` -- into its engine, and the public SDK API on top. Those mappers are
  # written separately per language. This file pins them, in local evaluation (the SDK's own
  # engine over GET /api/v1/environment-document/) and in remote evaluation (the Edge Proxy).
  #
  # Segments in the document:
  #   gold-tier  (id 101)  trait tier   EQUAL "gold"
  #   region-eu  (id 103)  trait region EQUAL "eu"    -- listed before plan-pro, higher id
  #   plan-pro   (id 102)  trait plan   EQUAL "pro"
  # Identity overrides: overridden-user, second-overridden-user.
  #
  # Every expected value, and the enabled state each scenario asserts, is generated from the exact
  # document by flagsmith-engine as mapped by flagsmith-python-client (the mapping the Edge Proxy
  # runs). The inputs of each row (identity, traits, flag key) are written by hand.
  #
  # Remote mode: the Edge Proxy's /api/v1/flags/ drops every segment whose conditions are not
  # `$.environment.*` or `$.flags.*`, so every trait segment here applies only through identity
  # evaluation. Scenarios that evaluate without an identity assert exactly that.
  #
  # Config: launchpad/configs/overrides-priority.json
  # Steps and tags: features/STEPS.md
  # Expected values: tools/generate-expected.py rewrites every block between
  # "# BEGIN GENERATED <name>" and "# END GENERATED <name>"; never edit one by hand.

  # --- 1. The three levels ---------------------------------------------------------------------

  @local @remote
  Scenario Outline: An identity override beats a segment override, which beats the environment default
    # Every identity sends tier=gold except the first, so the identities that reach the identity
    # level also match the segment -- the identity override has something to beat.
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "tiered-flag" and a default value "code-default"
    When the flag is evaluated for identity "<identity>" with trait "tier" = "<tier>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED three-levels
    Examples:
      | identity               | tier   | value                 |
      | plain-user             | silver | environment-default   |
      | gold-user              | gold   | segment-gold          |
      | overridden-user        | gold   | identity-value        |
      | second-overridden-user | gold   | second-identity-value |
    # END GENERATED three-levels

  # --- 2. Two matching segments ----------------------------------------------------------------

  @local @remote
  Scenario Outline: Each segment matches on its own
    # Control for the next scenario: without it, a mapper that dropped one segment would make
    # "the other one wins" pass for the wrong reason.
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "<key>" and a default value "code-default"
    When the flag is evaluated for identity "one-segment-user" with trait "<trait>" = "<trait value>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED one-segment
    Examples:
      | key                    | trait  | trait value | value       |
      | priority-low-wins-flag | region | eu          | from-region |
      | priority-low-wins-flag | plan   | pro         | from-plan   |
      | priority-reversed-flag | region | eu          | from-region |
      | priority-reversed-flag | plan   | pro         | from-plan   |
      | priority-tie-flag      | region | eu          | from-region |
      | priority-tie-flag      | plan   | pro         | from-plan   |
    # END GENERATED one-segment

  @local @remote
  Scenario Outline: When two segments match, the override with the lower priority number wins
    # feature_segment.priority is an ordering: 0 is the strongest. priority-low-wins-flag gives
    # region-eu 0 and plan-pro 1; priority-reversed-flag swaps them, so a mapper that ignores the
    # number and takes document order fails exactly one of the two rows.
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "<key>" and a default value "code-default"
    When the flag is evaluated for identity "multi-segment-user" with traits "region" = "eu" and "plan" = "pro"
    Then the flag value should be "<value>"

    # BEGIN GENERATED two-segments
    Examples:
      | key                    | value       |
      | priority-low-wins-flag | from-region |
      | priority-reversed-flag | from-plan   |
    # END GENERATED two-segments

  @local @remote @priority-tie
  Scenario: Equal priorities: the segment listed first in the document wins
    # Both overrides of priority-tie-flag carry priority 0. flagsmith-engine keeps the first
    # override seen ("the first seen wins a tie", flag_engine/segments/evaluator.py `_wins_over`),
    # and segments are seen in `project.segments` order: region-eu (id 103) before plan-pro
    # (id 102). A mapper that keys segments by id in a sorted map, or iterates a hash map, gives
    # plan-pro instead -- or a different answer per run. The document schema requires
    # feature_segment.priority to be an integer, so "missing" or null priority is not covered:
    # it is a malformed document, not a tie (the Python mapper raises on it).
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "priority-tie-flag" and a default value "code-default"
    When the flag is evaluated for identity "multi-segment-user" with traits "region" = "eu" and "plan" = "pro"
    # BEGIN GENERATED priority-tie
    Then the flag value should be "from-region"
    # END GENERATED priority-tie

  # --- 3. A segment that does not match --------------------------------------------------------

  @local @remote
  Scenario Outline: A segment override whose segment does not match falls through to the environment default
    # The first row is the control: the same step, matching. The others miss the segment by value,
    # by case, and by type. Boolean `true` is left out on purpose: flagsmith-engine casts the
    # condition value to the trait's type, and every string but "false"/"False" casts to true, so
    # Boolean true EQUALs "gold". That is engine semantics (engine-test-data's ground), not mapping.
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "tiered-flag" and a default value "code-default"
    When the flag is evaluated for identity "unmatched-user" with <type> trait "tier" = "<tier>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED no-match
    Examples:
      | type    | tier   | value               |
      | String  | gold   | segment-gold        |
      | String  | silver | environment-default |
      | String  | Gold   | environment-default |
      | Boolean | false  | environment-default |
      | Integer | 1      | environment-default |
    # END GENERATED no-match

  @local @remote
  Scenario: A segment override is not applied when the trait is missing
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "tiered-flag" and a default value "code-default"
    When the flag is evaluated for identity "unmatched-user"
    # BEGIN GENERATED no-trait
    Then the flag value should be "environment-default"
    # END GENERATED no-trait

  @local @remote
  Scenario Outline: Without an identity, no trait segment and no identity override applies
    # Environment flags. Locally the SDK evaluates the document with no identity; remotely this is
    # /api/v1/flags/, which drops trait segments outright. Either way only the environment level
    # remains. segment-multivariate-flag has no identity to bucket, so it gives its control value.
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "<key>" and a default value "code-default"
    When the flag is evaluated without an identity
    Then the flag value should be "<value>"

    # BEGIN GENERATED no-identity
    Examples:
      | key                       | value                   |
      | tiered-flag               | environment-default     |
      | companion-flag            | environment-companion   |
      | priority-low-wins-flag    | environment-default     |
      | value-only-flag           | environment-value       |
      | identity-disabled-flag    | identity-disabled-value |
      | segment-multivariate-flag | environment-control     |
    # END GENERATED no-identity

  # --- 4. An identity override inside a matching segment ----------------------------------------

  @local @remote
  Scenario Outline: An identity override wins only for the features it overrides
    # overridden-user overrides tiered-flag. With tier=gold it is also in gold-tier, whose overrides
    # must still reach every other feature; the identity override replaces one feature state, not
    # the identity's whole flag set.
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "<key>" and a default value "code-default"
    When the flag is evaluated for identity "overridden-user" with trait "tier" = "gold"
    Then the flag value should be "<value>"

    # BEGIN GENERATED identity-in-segment
    Examples:
      | key                    | value               |
      | tiered-flag            | identity-value      |
      | companion-flag         | segment-companion   |
      | value-only-flag        | segment-value       |
      | priority-low-wins-flag | environment-default |
    # END GENERATED identity-in-segment

  @local @remote
  Scenario Outline: Traits stored with an identity override are not evaluation input
    # The document stores identity_traits tier=gold for overridden-user. Evaluation uses the traits
    # the caller passes -- here none -- so gold-tier must not match.
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "<key>" and a default value "code-default"
    When the flag is evaluated for identity "overridden-user"
    Then the flag value should be "<value>"

    # BEGIN GENERATED stored-traits
    Examples:
      | key            | value                 |
      | tiered-flag    | identity-value        |
      | companion-flag | environment-companion |
    # END GENERATED stored-traits

  @local @remote
  Scenario: Traits from an earlier evaluation do not stick to an overridden identity
    # Two evaluations on one client; only the second is asserted. Evaluation is a function of the
    # traits passed in this call. An SDK that caches the overridden identity's model and merges
    # each call's traits into it still sees tier=gold the second time.
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "companion-flag" and a default value "code-default"
    When the flag is evaluated for identity "overridden-user" with trait "tier" = "gold"
    And the flag is evaluated for identity "overridden-user"
    # BEGIN GENERATED sticky-traits
    Then the flag value should be "environment-companion"
    # END GENERATED sticky-traits

  # --- 5. Overrides that change only `enabled`, or only the value -------------------------------

  @local @remote
  Scenario Outline: An override that changes only the value or only the state, observed while enabled
    # value-only-flag: gold-tier changes the value. enabled-only-flag: gold-tier disables it, value
    # unchanged. enabled-by-segment-flag: disabled in the environment, gold-tier enables it, value
    # unchanged. identity-disabled-flag: overridden-user's identity override disables it.
    # The rows here are the ones where the flag ends up enabled; the next scenario has the rest.
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "<key>" and a default value "code-default"
    When the flag is evaluated for identity "<identity>" with trait "tier" = "<tier>"
    Then the flag should be enabled
    And the flag value should be "<value>"

    # BEGIN GENERATED state-enabled
    Examples:
      | key                     | identity   | tier   | value                   |
      | value-only-flag         | gold-user  | gold   | segment-value           |
      | value-only-flag         | plain-user | silver | environment-value       |
      | enabled-only-flag       | plain-user | silver | configured-value        |
      | enabled-by-segment-flag | gold-user  | gold   | dormant-value           |
      | identity-disabled-flag  | gold-user  | gold   | identity-disabled-value |
    # END GENERATED state-enabled

  @local @remote
  Scenario Outline: An override that changes only the state, observed while disabled
    # OpenFeature: a disabled flag resolves to the caller's default with reason DISABLED, so the
    # value is not observable here -- only the state is asserted. A plain SDK reads `enabled`.
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "<key>" and a default value "code-default"
    When the flag is evaluated for identity "<identity>" with trait "tier" = "<tier>"
    Then the flag should be disabled

    # BEGIN GENERATED state-disabled
    Examples:
      | key                     | identity        | tier   |
      | enabled-only-flag       | gold-user       | gold   |
      | enabled-by-segment-flag | plain-user      | silver |
      | identity-disabled-flag  | overridden-user | gold   |
    # END GENERATED state-disabled

  @local @remote @disabled-value
  Scenario Outline: A state-only override keeps the configured value
    # Plain SDK harnesses only: the configured value of a disabled flag is readable from the SDK's
    # flag object, but an OpenFeature provider must not return it. Exclude @disabled-value in an
    # OpenFeature harness.
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "<key>" and a default value "code-default"
    When the flag is evaluated for identity "<identity>" with trait "tier" = "<tier>"
    Then the flag should be disabled
    And the disabled flag's configured value should be "<value>"

    # BEGIN GENERATED state-disabled-value
    Examples:
      | key                     | identity        | tier   | value                   |
      | enabled-only-flag       | gold-user       | gold   | configured-value        |
      | enabled-by-segment-flag | plain-user      | silver | dormant-value           |
      | identity-disabled-flag  | overridden-user | gold   | identity-disabled-value |
    # END GENERATED state-disabled-value

  # --- 6. A segment override on a multivariate feature ------------------------------------------

  @local @remote
  Scenario Outline: A segment override on a multivariate feature applies the segment's weights
    # In the environment segment-multivariate-flag sends 100% to environment-variant. gold-tier
    # overrides it with three variants of 30% each and its own control value for the remaining 10%.
    # The bucket hashes the *segment* feature state's key with the identity, so a mapper that keeps
    # the environment's weights, drops the segment's variants or hashes the environment feature
    # state's key lands at least one of these identities elsewhere. overridden-user's identity
    # override (which never carries variants) beats the segment.
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "segment-multivariate-flag" and a default value "code-default"
    When the flag is evaluated for identity "<identity>" with trait "tier" = "<tier>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED multivariate
    Examples:
      | identity        | tier   | value               |
      | mv-user-1       | gold   | segment-variant-b   |
      | mv-user-2       | gold   | segment-variant-a   |
      | mv-user-3       | gold   | segment-control     |
      | mv-user-4       | gold   | segment-control     |
      | mv-user-5       | gold   | segment-variant-c   |
      | mv-user-6       | gold   | segment-control     |
      | mv-user-7       | gold   | segment-variant-b   |
      | mv-user-8       | gold   | segment-variant-a   |
      | mv-user-1       | silver | environment-variant |
      | mv-user-3       | silver | environment-variant |
      | overridden-user | gold   | identity-fixed      |
    # END GENERATED multivariate

  # --- 7. Identity overrides delivered in the environment document -------------------------------

  @local @remote @identity-overrides
  Scenario Outline: Identity overrides in the environment document apply to exactly their identifier
    # The `identity_overrides` section is what the SDK mappers handle most differently, so it gets
    # its own scenario. The identifier is matched exactly: no case folding, trimming or prefix
    # match. Every identity evaluates with no traits, so only the identity level can change a value.
    # "comma,user" is one identifier: a mapper that groups identifiers into a comma-joined IN value
    # instead applies its override to "comma" and to "user", and to "comma,user" not at all.
    Given a Flagsmith environment with "overrides-priority" configuration
    And a String-flag with key "<key>" and a default value "code-default"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED identity-overrides
    Examples:
      | key                       | identity               | value                 |
      | tiered-flag               | overridden-user        | identity-value        |
      | tiered-flag               | second-overridden-user | second-identity-value |
      | segment-multivariate-flag | overridden-user        | identity-fixed        |
      | tiered-flag               | Overridden-User        | environment-default   |
      | tiered-flag               | overridden-user-2      | environment-default   |
      | tiered-flag               | overridden             | environment-default   |
      | tiered-flag               | someone-else           | environment-default   |
      | tiered-flag               | comma,user             | comma-identity-value  |
      | tiered-flag               | comma                  | environment-default   |
      | tiered-flag               | user                   | environment-default   |
    # END GENERATED identity-overrides
