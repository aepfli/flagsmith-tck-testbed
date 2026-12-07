@flagsmith-bucketing
Feature: Flagsmith: multivariate weight edge cases

  # Weight shapes an SDK's document mapping or its variant walk can get wrong: zero-weight
  # variants, uneven thirds, allocations below 100% whose remainder must fall back to the feature
  # state's own (control) value, and a single variant.
  #
  # Rows are searched so that each sits just inside or just outside a boundary (see the hash
  # column), and so that hashing the bare identifier instead of "<api_key>_<identifier>" would give
  # a different value. The 0/100 and 100/0 tables include an identity hashing to exactly 0.0000: a
  # variant owns [start, start + weight), so a zero-weight first variant owns nothing. A walk that
  # compares hash <= start + weight hands it that variant.
  #
  # Config: launchpad/configs/bucketing-weights.json
  # Steps and tags: features/STEPS.md
  # Expected values: tools/generate-expected.py rewrites every block between
  # "# BEGIN GENERATED <name>" and "# END GENERATED <name>"; never edit one by hand.

  @local @remote
  Scenario Outline: a 0/100 split always serves the second variant
    Given a Flagsmith environment with "bucketing-weights" configuration
    And a String-flag with key "mv-0-100" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED mv-0-100
    Examples:
      | identity      | value | hash    | why                                            |
      | mv-0-100-2975 | b     | 0.0000  | exactly 0: a zero-weight range [0, 0) is empty |
      | mv-0-100-17   | b     | 0.0900  | hash near 0                                    |
      | mv-0-100-0    | b     | 49.8000 | hash near 50                                   |
      | mv-0-100-250  | b     | 99.5899 | hash near 100                                  |
    # END GENERATED mv-0-100

  @local @remote
  Scenario Outline: a 100/0 split always serves the first variant
    Given a Flagsmith environment with "bucketing-weights" configuration
    And a String-flag with key "mv-100-0" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED mv-100-0
    Examples:
      | identity      | value | hash    | why                                            |
      | mv-100-0-8542 | a     | 0.0000  | exactly 0: a zero-weight range [0, 0) is empty |
      | mv-100-0-26   | a     | 0.3701  | hash near 0                                    |
      | mv-100-0-84   | a     | 49.9300 | hash near 50                                   |
      | mv-100-0-88   | a     | 99.8300 | hash near 100                                  |
    # END GENERATED mv-100-0

  @local @remote
  Scenario Outline: a 33/33/34 split puts the boundaries at 33 and 66
    Given a Flagsmith environment with "bucketing-weights" configuration
    And a String-flag with key "mv-33-33-34" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED mv-33-33-34
    Examples:
      | identity         | value | hash    | why              |
      | mv-33-33-34-375  | a     | 0.4001  | near 0: a        |
      | mv-33-33-34-743  | a     | 32.9366 | just below 33: a |
      | mv-33-33-34-2344 | b     | 33.0966 | just above 33: b |
      | mv-33-33-34-688  | b     | 65.9032 | just below 66: b |
      | mv-33-33-34-708  | c     | 66.0432 | just above 66: c |
      | mv-33-33-34-105  | c     | 99.2899 | near 100: c      |
    # END GENERATED mv-33-33-34

  @local @remote
  Scenario Outline: weights summing below 100 leave the remainder on the control value
    # 30/30: [0,30) a, [30,60) b, [60,100) the feature state's own value, "control".
    Given a Flagsmith environment with "bucketing-weights" configuration
    And a String-flag with key "mv-under-100" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED mv-under-100
    Examples:
      | identity          | value   | hash    | why                                                       |
      | mv-under-100-393  | a       | 29.9360 | just below 30: a                                          |
      | mv-under-100-6089 | b       | 30.0360 | just above 30: b                                          |
      | mv-under-100-2494 | b       | 59.9320 | just below 60: b                                          |
      | mv-under-100-2877 | control | 60.0420 | just above 60: the unallocated 40% gets the control value |
      | mv-under-100-23   | control | 99.1698 | near 100: control                                         |
    # END GENERATED mv-under-100

  @local @remote
  Scenario Outline: a single variant at 60% leaves 40% on the control value
    Given a Flagsmith environment with "bucketing-weights" configuration
    And a String-flag with key "mv-single" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED mv-single
    Examples:
      | identity       | value   | hash    | why                    |
      | mv-single-212  | a       | 0.5601  | near 0: a              |
      | mv-single-262  | a       | 59.9120 | just below 60: a       |
      | mv-single-2972 | control | 60.0620 | just above 60: control |
      | mv-single-17   | control | 99.6299 | near 100: control      |
    # END GENERATED mv-single
