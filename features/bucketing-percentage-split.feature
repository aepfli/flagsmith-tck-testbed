@flagsmith-bucketing
Feature: Flagsmith: percentage-split segments

  # A PERCENTAGE_SPLIT condition matches when the hash of "<segment id>,<api_key>_<identifier>"
  # is <= the condition's value. Each segment here overrides one flag from "out" to "in", so
  # segment membership is observable as a flag value.
  #
  # The rows sit at 0%, 100%, and on both sides of 50%, including an identity whose hash is
  # exactly 50.0000 (and one at exactly 0.0000 for the 0% split): an SDK that compares with < instead
  # of <= fails those rows and no other.
  #
  # Remote evaluation applies percentage-split and trait segments only to identity requests
  # (the Edge Proxy's /flags/ drops them), so every scenario evaluates for an identity.
  #
  # Config: launchpad/configs/bucketing-percentage-split.json
  # Steps and tags: features/STEPS.md
  # Expected values: tools/generate-expected.py rewrites every block between
  # "# BEGIN GENERATED <name>" and "# END GENERATED <name>"; never edit one by hand.

  @local @remote
  Scenario Outline: a 0% split admits only an identity hashing to exactly 0
    Given a Flagsmith environment with "bucketing-percentage-split" configuration
    And a String-flag with key "split-0" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED split-0
    Examples:
      | identity      | value | hash    | why                                      |
      | split-0-14387 | in    | 0.0000  | exactly 0: the split is hash <= 0, so in |
      | split-0-4     | out   | 0.0900  | near 0, above it: out                    |
      | split-0-63    | out   | 49.7600 | mid-range: out                           |
    # END GENERATED split-0

  @local @remote
  Scenario Outline: a 100% split admits every identity
    Given a Flagsmith environment with "bucketing-percentage-split" configuration
    And a String-flag with key "split-100" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED split-100
    Examples:
      | identity       | value | hash    | why           |
      | split-100-28   | in    | 0.8202  | near 0: in    |
      | split-100-31   | in    | 50.8102 | mid-range: in |
      | split-100-2240 | in    | 99.9400 | near 100: in  |
    # END GENERATED split-100

  @local @remote
  Scenario Outline: a 50% split admits hashes up to and including 50
    Given a Flagsmith environment with "bucketing-percentage-split" configuration
    And a String-flag with key "split-50" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED split-50
    Examples:
      | identity      | value | hash    | why                                        |
      | split-50-40   | in    | 0.7301  | near 0: in                                 |
      | split-50-261  | in    | 49.9800 | just below 50: in                          |
      | split-50-2533 | in    | 50.0000 | exactly 50: the split is hash <= 50, so in |
      | split-50-682  | out   | 50.0300 | just above 50: out                         |
      | split-50-524  | out   | 99.1298 | near 100: out                              |
    # END GENERATED split-50

  @local @remote
  Scenario Outline: a split combined with a trait condition needs both
    Given a Flagsmith environment with "bucketing-percentage-split" configuration
    And a String-flag with key "split-50-premium" and a default value "fallback"
    When the flag is evaluated for identity "<identity>" with trait "plan" = "<plan>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED split-50-premium
    Examples:
      | identity             | plan    | value | hash    | why                           |
      | split-50-premium-70  | premium | in    | 49.7800 | inside the split and premium  |
      | split-50-premium-70  | free    | out   | 49.7800 | inside the split, not premium |
      | split-50-premium-574 | premium | out   | 50.1700 | premium, outside the split    |
      | split-50-premium-574 | free    | out   | 50.1700 | neither                       |
    # END GENERATED split-50-premium
