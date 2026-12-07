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
  # - @hash-scaling: the bucket is md5 % 9999, a whole number from 0 to 9998, divided by 9998. An
  #   SDK that divides by 9999 instead lands bucket 7499 at 74.9975, not 75.0050, and serves the
  #   first variant of a 75 / 25 split (mv-75-25) where the reference serves the second.
  # - @hash-100: bucket 9998 scales to exactly 100, outside [0, 100). The engine then hashes again,
  #   with the ids repeated ("<key>,<api_key>_<id>,<key>,<api_key>_<id>"). An SDK that keeps 100
  #   serves the control value of a multivariate flag and leaves the identity out of every split.
  #   The hash column shows the re-hash.
  #
  # The tags only name what a scenario targets; a harness runs them all. The hash column shows
  # eight decimals here, because the rows that matter differ from the boundary in the sixth.
  #
  # Config: configs/bucketing-precision.json
  # Steps and tags: features/STEPS.md
  # Expected values: tools/generate-expected.py rewrites every block between
  # "# BEGIN GENERATED <name>" and "# END GENERATED <name>"; never edit one by hand.

  @local @remote @float-boundary
  Scenario Outline: a hash just below a fractional variant boundary stays in the lower variant
    Given a stable provider with "bucketing-precision" configuration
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
    Given a stable provider with "bucketing-precision" configuration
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
    Given a stable provider with "bucketing-precision" configuration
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

  @local @remote @hash-scaling
  Scenario Outline: the bucket is scaled by 9998, so bucket 7499 is just above 75
    Given a stable provider with "bucketing-precision" configuration
    And a String-flag with key "mv-75-25" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED mv-75-25
    Examples:
      | identity       | value | hash        | why                                              |
      | mv-75-25-11851 | a     | 74.99499900 | bucket 7498: 74.9950, a under either scaling     |
      | mv-75-25-7609  | b     | 75.00500100 | bucket 7499: 75.0050, b; / 9999 gives 74.9975, a |
      | mv-75-25-26    | b     | 75.87517504 | just above 75: b                                 |
    # END GENERATED mv-75-25

  @local @remote @hash-100
  Scenario Outline: an identity whose hash is exactly 100 is hashed again
    Given a stable provider with "bucketing-precision" configuration
    And a String-flag with key "<flag>" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED hash-100
    Examples:
      | flag        | identity        | value | hash    | why                                             |
      | mv-75-25    | hash-100-6874   | a     | 3.2006  | re-hashed into a; kept at 100 it is control     |
      | mv-75-25    | hash-100-157991 | b     | 99.8800 | re-hashed into b; kept at 100 it is control     |
      | split-33-33 | hash-100-131089 | in    | 10.1420 | re-hashed into the split; kept at 100 it is out |
    # END GENERATED hash-100
