@flagsmith-hide-disabled-flags
Feature: Flagsmith: hide_disabled_flags does not hide a disabled flag from local evaluation

  # `project.hide_disabled_flags` tells the Flagsmith API to leave disabled flags out of its
  # answers. It is an API-side setting. The SDKs' own engines no longer read it: Python since 4.0
  # (flagsmith-python-client#150, "Stop respecting hide_disabled_flags in Local evaluation mode"),
  # Go since 5.0, Node since 7.0 and Java since 8.0. A client that evaluates locally therefore still
  # sees the flag, disabled, and an OpenFeature provider resolves it to the caller's default with
  # reason DISABLED.
  #
  # Why this matters for OpenFeature: a provider can report DISABLED only for a flag it can see. A
  # flag the SDK hides is indistinguishable from one that does not exist, so it resolves with
  # error code FLAG_NOT_FOUND instead, and the same flag gets a different reason depending on the
  # SDK version under the provider. Older SDKs still hide it locally: flagsmith-nodejs 6.x and
  # flagsmith-java-client 7.x, which the JS and Java OpenFeature providers pin at the time of
  # writing. Those fail the @hide-disabled-flags scenarios, as do providers that report a disabled
  # flag as an error (GENERAL) instead of reason DISABLED.
  #
  # Remote mode: the Edge Proxy applies the setting only to client-side keys, and the TCK uses the
  # server-side key, so through the Edge Proxy the flag is served disabled too, and the same
  # expectations hold. The real Flagsmith API hides disabled flags for every key type; these
  # scenarios pin the Edge Proxy (2.24.0), not production `/api/v1/flags/`.
  #
  # Tags:
  # - @hide-disabled-flags: the scenarios that assert the disabled flag is visible and DISABLED
  #   while the project hides disabled flags. See STEPS.md: run them; an SDK that still hides the
  #   flag, or a provider that maps disabled to GENERAL, fails them.
  #
  # Config: configs/hide-disabled-flags.json
  # Steps and tags: features/STEPS.md
  # Expected values: tools/generate-expected.py rewrites every block between
  # "# BEGIN GENERATED <name>" and "# END GENERATED <name>"; never edit one by hand. The generator
  # checks each row's enabled state; a disabled flag's expected value is the caller's default, not
  # anything the engine computes, so the disabled rows have no value column.

  @local @remote @hide-disabled-flags
  Scenario Outline: A disabled flag stays visible, disabled, in the environment flags
    Given a stable provider with "hide-disabled-flags" configuration
    And a String-flag with key "<key>" and a default value "code-default"
    When the flag is evaluated without an identity
    Then the flag should be disabled

    # BEGIN GENERATED disabled-no-identity
    Examples:
      | key           |
      | disabled-flag |
    # END GENERATED disabled-no-identity

  @local @remote @hide-disabled-flags
  Scenario Outline: A disabled flag stays visible, disabled, for an identity
    Given a stable provider with "hide-disabled-flags" configuration
    And a String-flag with key "<key>" and a default value "code-default"
    When the flag is evaluated for identity "<identity>"
    Then the flag should be disabled

    # BEGIN GENERATED disabled-identity
    Examples:
      | key           | identity   |
      | disabled-flag | plain-user |
    # END GENERATED disabled-identity

  @local @remote
  Scenario Outline: An enabled flag in the same project resolves to its value
    # Control: the setting leaves enabled flags alone, so a provider that fails the scenarios
    # above fails them because of the disabled flag, not because the configuration did not load.
    Given a stable provider with "hide-disabled-flags" configuration
    And a String-flag with key "<key>" and a default value "code-default"
    When the flag is evaluated without an identity
    Then the flag should be enabled
    And the flag value should be "<value>"

    # BEGIN GENERATED control-no-identity
    Examples:
      | key          | value |
      | enabled-flag | on    |
    # END GENERATED control-no-identity

  @local @remote
  Scenario Outline: An enabled flag in the same project resolves to its value for an identity
    Given a stable provider with "hide-disabled-flags" configuration
    And a String-flag with key "<key>" and a default value "code-default"
    When the flag is evaluated for identity "<identity>"
    Then the flag should be enabled
    And the flag value should be "<value>"

    # BEGIN GENERATED control-identity
    Examples:
      | key          | identity   | value |
      | enabled-flag | plain-user | on    |
    # END GENERATED control-identity
