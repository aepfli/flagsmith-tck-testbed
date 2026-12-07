@flagsmith-refresh
Feature: Flagsmith: a running client sees a changed environment

  # A client that is already running must pick up a change made to the environment, without being
  # rebuilt: within its refresh interval when it evaluates locally (it polls the environment
  # document), and at the next evaluation when it evaluates remotely (every evaluation is a request
  # to the Edge Proxy, which already serves the change when the control call returns).
  #
  # Two ways to change the environment:
  # - /change?flag=<name>&value=<JSON> sets one feature's environment-level value. It cannot touch a
  #   segment override or a segment's rules.
  # - So a change to a segment override or to a segment rule is a second configuration swapped in
  #   with /start?config=<name>, while the client keeps running ("the Flagsmith environment is
  #   replaced by"). /start does not restart the Edge Proxy; it swaps the document and returns once
  #   the proxy serves it. refresh-before -> refresh-after changes refresh-segment-value's override
  #   ("segment-before" -> "segment-after") and the condition of the segment overriding
  #   refresh-segment-rule (plan = "premium" -> plan = "gold"), and nothing else.
  #
  # The harness gives the local client a short refresh interval ("refreshes its environment every
  # 1 second"), so every scenario finishes in a few seconds. The "within N seconds" step polls; no
  # scenario sleeps. See STEPS.md for which SDKs can be configured that way.
  #
  # Tags:
  # - @polling: needs a client that refreshes the environment document on its own, in the
  #   background. The PHP SDK does not (it refreshes only when the application calls
  #   updateEnvironment()), so a PHP harness excludes the tag.
  #
  # Config: launchpad/configs/refresh-before.json, refresh-after.json
  # Steps and tags: features/STEPS.md
  # Expected values: the configs' literal values; nothing here is generated.

  @local @polling
  Scenario: a changed environment value reaches a polling client within its refresh interval
    Given the Flagsmith client refreshes its environment every 1 second
    And a Flagsmith environment with "refresh-before" configuration
    And a String-flag with key "refresh-value" and a default value "fallback"
    When the flag is evaluated for identity "refresh-user"
    Then the flag value should be "before"
    When the environment value of flag "refresh-value" is changed to "after"
    Then within 5 seconds the flag value should become "after"

  @remote
  Scenario: a changed environment value is served at the next remote evaluation
    Given a Flagsmith environment with "refresh-before" configuration
    And a String-flag with key "refresh-value" and a default value "fallback"
    When the flag is evaluated for identity "refresh-user"
    Then the flag value should be "before"
    When the environment value of flag "refresh-value" is changed to "after"
    And the flag is evaluated for identity "refresh-user"
    Then the flag value should be "after"

  @local @polling
  Scenario Outline: a changed segment reaches a polling client within its refresh interval
    Given the Flagsmith client refreshes its environment every 1 second
    And a Flagsmith environment with "refresh-before" configuration
    And a String-flag with key "<flag>" and a default value "fallback"
    When the flag is evaluated for identity "refresh-user" with trait "plan" = "premium"
    Then the flag value should be "<before>"
    When the Flagsmith environment is replaced by the "refresh-after" configuration
    Then within 5 seconds the flag value should become "<after>"

    Examples:
      | flag                  | before         | after         | what changed                                  |
      | refresh-segment-value | segment-before | segment-after | the segment override's value                  |
      | refresh-segment-rule  | in             | out           | the segment's rule: plan = premium -> gold    |

  @remote
  Scenario Outline: a changed segment is served at the next remote evaluation
    Given a Flagsmith environment with "refresh-before" configuration
    And a String-flag with key "<flag>" and a default value "fallback"
    When the flag is evaluated for identity "refresh-user" with trait "plan" = "premium"
    Then the flag value should be "<before>"
    When the Flagsmith environment is replaced by the "refresh-after" configuration
    And the flag is evaluated for identity "refresh-user" with trait "plan" = "premium"
    Then the flag value should be "<after>"

    Examples:
      | flag                  | before         | after         | what changed                                  |
      | refresh-segment-value | segment-before | segment-after | the segment override's value                  |
      | refresh-segment-rule  | in             | out           | the segment's rule: plan = premium -> gold    |
