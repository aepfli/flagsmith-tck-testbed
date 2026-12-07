@flagsmith-bucketing
Feature: Flagsmith: bucketing precision

  # The other bucketing features use integer weights and thresholds, give every multivariate value
  # an id, and so cannot fail an SDK whose arithmetic or ordering is only right for those. Each
  # scenario here targets one such bug class, named by its tag:
  #
  # - @float-boundary: the bucket hash is (md5 % 9999) / 9998 * 100, a double. Its largest value
  #   below 100, 99.98999800, sits two millionths below a 99.99 boundary. An SDK that computes the
  #   hash and the variant walk in float32 rounds both to the same number and serves the next
  #   variant (flagsmith-java-client does).
  # - @variant-without-id: a multivariate value with no `id` is ordered by its `mv_fs_value_uuid`
  #   as a 128-bit integer. An SDK that keeps only part of the UUID, or drops its top bit
  #   (flagsmith-java-client masks the most significant 64 bits with Long.MAX_VALUE), or keeps
  #   document order, walks the variants in another order.
  # - @decimal-threshold: a PERCENTAGE_SPLIT value of "33.33". An SDK that parses the threshold as
  #   an integer splits at 33.
  #
  # The tags only name what a scenario targets; a harness runs them all. The hash column shows
  # eight decimals here, because the rows that matter differ from the boundary in the sixth.
  #
  # Config: launchpad/configs/bucketing-precision.json
  # Steps and tags: features/STEPS.md
  # Expected values: tools/generate-expected.py rewrites every block between
  # "# BEGIN GENERATED <name>" and "# END GENERATED <name>"; never edit one by hand.

  @local @remote @float-boundary
  Scenario Outline: a hash just below a fractional variant boundary stays in the lower variant
    Given a Flagsmith environment with "bucketing-precision" configuration
    And a String-flag with key "mv-99-99" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED mv-99-99
    Examples:
      | identity       | value | hash        | why                                 |
      | mv-99-99-7605  | a     | 99.98999800 | 2e-6 below 99.99: a; float32 says b |
      | mv-99-99-11197 | a     | 99.97999600 | the next hash down: a               |
      | mv-99-99-46    | a     | 50.22004401 | mid-range: a                        |
    # END GENERATED mv-99-99

  @local @remote @variant-without-id
  Scenario Outline: variants without an id are ordered by their full UUID
    Given a Flagsmith environment with "bucketing-precision" configuration
    And a String-flag with key "mv-no-id" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED mv-no-id
    Examples:
      | identity     | value | hash    | why              |
      | mv-no-id-119 | x     | 0.7401  | near 0: x        |
      | mv-no-id-124 | x     | 29.0558 | just below 30: x |
      | mv-no-id-3   | y     | 30.0760 | just above 30: y |
      | mv-no-id-25  | y     | 69.9140 | just below 70: y |
      | mv-no-id-243 | y     | 70.5941 | just above 70: y |
      | mv-no-id-10  | y     | 99.0498 | near 100: y      |
    # END GENERATED mv-no-id

  @local @remote @decimal-threshold
  Scenario Outline: a percentage split with a decimal threshold splits at that threshold
    Given a Flagsmith environment with "bucketing-precision" configuration
    And a String-flag with key "split-33-33" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED split-33-33
    Examples:
      | identity         | value | hash        | why                                         |
      | split-33-33-378  | in    | 0.69013803  | near 0: in                                  |
      | split-33-33-372  | in    | 33.32666533 | just below 33.33: in; threshold 33 says out |
      | split-33-33-5431 | out   | 33.33666733 | just above 33.33: out                       |
      | split-33-33-308  | out   | 50.67013403 | mid-range: out                              |
    # END GENERATED split-33-33
