@flagsmith-bucketing
Feature: Flagsmith: changing a weight moves only the expected identities

  # Raising alpha from 30% to 50% (beta 70% -> 50%) must move exactly the identities whose hash is
  # in [30, 50) from beta to alpha, and nobody else. That only holds if the bucket is a pure
  # function of the identity and the feature state's key, which is what Flagsmith promises users
  # who tune a rollout. The row hashing to exactly 50.0000 sits on the new boundary: [50, 100) is
  # beta, so a walk that compares hash <= start + weight wrongly serves alpha.
  #
  # Two configs, not /change: /change?flag=&value= sets the environment-level value only and
  # cannot express a weight. launchpad/configs/bucketing-reweight-before.json and
  # bucketing-reweight-after.json differ in percentage_allocation and nothing else (same
  # django_id, same multivariate value ids). The second Given starts the second config and
  # replaces the client, so no document is cached across the change.
  #
  # Config: launchpad/configs/bucketing-reweight-before.json, bucketing-reweight-after.json
  # Steps and tags: features/STEPS.md
  # Expected values: tools/generate-expected.py rewrites every block between
  # "# BEGIN GENERATED <name>" and "# END GENERATED <name>"; never edit one by hand.

  @local @remote
  Scenario Outline: only identities hashed into [30, 50) move from beta to alpha
    Given a Flagsmith environment with "bucketing-reweight-before" configuration
    And a String-flag with key "mv-reweight" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<before>"
    Given a Flagsmith environment with "bucketing-reweight-after" configuration
    And a String-flag with key "mv-reweight" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<after>"

    # BEGIN GENERATED mv-reweight
    Examples:
      | identity       | before | after | hash    | why                                       |
      | reweight-180   | alpha  | alpha | 0.7702  | below 30 in both: stays alpha             |
      | reweight-1036  | alpha  | alpha | 29.9260 | just below 30: stays alpha                |
      | reweight-969   | beta   | alpha | 30.0860 | just above 30: moves beta -> alpha        |
      | reweight-427   | beta   | alpha | 40.4781 | inside [30, 50): moves beta -> alpha      |
      | reweight-535   | beta   | alpha | 49.9800 | just below 50: moves beta -> alpha        |
      | reweight-14449 | beta   | beta  | 50.0000 | exactly 50: [50, 100) is beta, stays beta |
      | reweight-472   | beta   | beta  | 50.0400 | just above 50: stays beta                 |
      | reweight-353   | beta   | beta  | 99.2799 | near 100: stays beta                      |
    # END GENERATED mv-reweight
