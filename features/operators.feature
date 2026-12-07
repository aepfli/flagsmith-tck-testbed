@flagsmith-operators
Feature: Flagsmith: segment condition operators, end to end

  # One thin scenario per segment condition operator, driven through the SDK's public trait API
  # (OpenFeature: evaluation context attributes; plain SDK: identity traits). The operators
  # themselves are specified, row by row, by Flagsmith/engine-test-data; this file does not repeat
  # that. What it asks is the step in front of the engine: how an SDK turns a trait given as a
  # String, Integer, Float or Boolean into the value the engine sees, and whether that is the value
  # the Edge Proxy sees when the same trait arrives as JSON. So most rows pass one logical value as
  # several types ("5", 5, 5.0; true, "true").
  #
  # The reference behaviour, which every expectation below comes from, has three rules worth
  # knowing when a row looks surprising:
  # - A String trait that looks like a number is a number: "5" and "05" are 5, "5.0" is 5.0. So
  #   "9" > "10" is false, "3123" contains nothing, and "5.5" is never IN a list.
  # - A Boolean meets a condition value cast to a boolean (any text but "false"/"False" is true),
  #   is a number to MODULO, and is never IN a list.
  # - REGEX matches the text of the value from its start (a Float 5.0 is "5.0"; a Boolean true is
  #   "True").
  #
  # Each segment overrides one flag from "out" to "in", so segment membership is the flag value.
  # Every scenario evaluates for an identity: the Edge Proxy's /flags/ ignores trait segments.
  #
  # Tags:
  # - @integral-float: Examples that pass a Float with an integral value (5.0) and need it to stay
  #   distinct from Integer 5 into the engine. A runtime with one number type (JavaScript), or a
  #   JSON encoder that writes 5.0 as 5 (Go's encoding/json; it matters for @remote), cannot keep
  #   that apart. A harness that excludes the tag says so.
  # - @engine-reference-debated: Examples whose expected value is the Python engine's answer to a
  #   type-coercion question that is still open for every Flagsmith engine:
  #   https://github.com/Flagsmith/engine-test-data/issues/44. A number-like String compared as a
  #   number where text would answer differently ("3123" CONTAINS "12" is out), a Boolean against a
  #   condition that is not "true"/"false", a number against "true"/"false", a Float in IN or an
  #   integral Float in REGEX, a number in CONTAINS, NOT_CONTAINS or :semver. The rows stay, as
  #   today's reference behaviour; an SDK whose engine disagrees is not necessarily wrong. A harness
  #   may report these rows apart, or exclude the tag and say so. The generator decides which rows
  #   carry it (tools/expected/operators.py, debated()).
  #
  # Percentage splits are only here as one thin scenario; their boundaries live in
  # bucketing-percentage-split.feature.
  #
  # Config: configs/operators.json
  # Steps and tags: features/STEPS.md
  # Expected values: tools/generate-expected.py rewrites every block between
  # "# BEGIN GENERATED <name>" and "# END GENERATED <name>"; never edit one by hand.

  @local @remote
  Scenario Outline: EQUAL against text (EQUAL "premium" on trait "plan")
    Given a stable provider with "operators" configuration
    And a String-flag with key "equal-premium" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "plan" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED equal-premium
    Examples:
      | type   | value   | expected | why                |
      | String | premium | in       | plain string match |
      | String | Premium | out      | case differs       |
    # END GENERATED equal-premium

  @local @remote
  Scenario Outline: EQUAL against a number (EQUAL "5" on trait "level")
    Given a stable provider with "operators" configuration
    And a String-flag with key "equal-5" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "level" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED equal-5
    Examples:
      | type    | value | expected | why                            |
      | Integer | 5     | in       | same number                    |
      | String  | 5     | in       | numeric string is coerced to 5 |
      | Float   | 5.5   | out      | different number               |
      | Integer | 6     | out      | different number               |

    @engine-reference-debated
    Examples:
      | type    | value | expected | why                                                      |
      | String  | 05    | in       | leading zero: coerced to 5, not compared as text         |
      | String  | 5.0   | in       | decimal string: coerced to 5.0, compared as float        |
      | Boolean | true  | in       | bool: condition cast to bool, any non-false text is true |

    @integral-float
    Examples:
      | type  | value | expected | why                                |
      | Float | 5.0   | in       | integral float compares equal to 5 |
    # END GENERATED equal-5

  @local @remote
  Scenario Outline: EQUAL against "true" (EQUAL "true" on trait "beta")
    Given a stable provider with "operators" configuration
    And a String-flag with key "equal-true" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "beta" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED equal-true
    Examples:
      | type    | value | expected | why                               |
      | Boolean | true  | in       | bool true                         |
      | String  | true  | in       | the text true                     |
      | Boolean | false | out      | bool false                        |
      | String  | True  | out      | text comparison is case-sensitive |

    @engine-reference-debated
    Examples:
      | type    | value | expected | why                                        |
      | Integer | 1     | out      | 1 is not a boolean here: int('true') fails |
    # END GENERATED equal-true

  @local @remote
  Scenario Outline: NOT_EQUAL against a number (NOT_EQUAL "5" on trait "level")
    Given a stable provider with "operators" configuration
    And a String-flag with key "not-equal-5" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "level" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED not-equal-5
    Examples:
      | type    | value | expected | why                            |
      | Integer | 5     | out      | same number                    |
      | String  | 5     | out      | numeric string is coerced to 5 |
      | Integer | 6     | in       | different number               |
      | String  | abc   | in       | non-numeric text differs       |

    @engine-reference-debated
    Examples:
      | type    | value | expected | why                                            |
      | String  | 5.0   | out      | decimal string: coerced to 5.0, equal as float |
      | Boolean | false | in       | bool: condition cast to true, false differs    |

    @integral-float
    Examples:
      | type  | value | expected | why                     |
      | Float | 5.0   | out      | integral float equals 5 |
    # END GENERATED not-equal-5

  @local @remote
  Scenario Outline: GREATER_THAN compares numbers, not text (GREATER_THAN "10" on trait "age")
    Given a stable provider with "operators" configuration
    And a String-flag with key "greater-than-10" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "age" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED greater-than-10
    Examples:
      | type    | value | expected | why                              |
      | Integer | 11    | in       | numeric                          |
      | Integer | 9     | out      | numeric                          |
      | String  | 11    | in       | numeric string                   |
      | Float   | 10.5  | in       | float above                      |
      | String  | 10.5  | in       | decimal string, coerced to float |

    @engine-reference-debated
    Examples:
      | type    | value | expected | why                                                  |
      | String  | 9     | out      | numeric string: 9 > 10 is false (as text "9" > "10") |
      | Boolean | true  | out      | bool: condition cast to true, true > true is false   |

    @integral-float
    Examples:
      | type  | value | expected | why                         |
      | Float | 10.0  | out      | integral float, not greater |
    # END GENERATED greater-than-10

  @local @remote
  Scenario Outline: GREATER_THAN_INCLUSIVE compares numbers, not text (GREATER_THAN_INCLUSIVE "10" on trait "age")
    Given a stable provider with "operators" configuration
    And a String-flag with key "greater-than-inclusive-10" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "age" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED greater-than-inclusive-10
    Examples:
      | type    | value | expected | why                   |
      | Integer | 10    | in       | equal                 |
      | String  | 10    | in       | numeric string, equal |
      | Integer | 9     | out      | below                 |
      | Float   | 9.99  | out      | float below           |

    @engine-reference-debated
    Examples:
      | type   | value | expected | why                                                    |
      | String | 9     | out      | numeric string: 9 >= 10 is false (as text "9" >= "10") |

    @integral-float
    Examples:
      | type  | value | expected | why                   |
      | Float | 10.0  | in       | integral float, equal |
    # END GENERATED greater-than-inclusive-10

  @local @remote
  Scenario Outline: LESS_THAN compares numbers, not text (LESS_THAN "9" on trait "age")
    Given a stable provider with "operators" configuration
    And a String-flag with key "less-than-9" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "age" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED less-than-9
    Examples:
      | type    | value | expected | why                              |
      | Integer | 8     | in       | numeric                          |
      | Integer | 10    | out      | numeric                          |
      | String  | 8     | in       | numeric string                   |
      | Float   | 8.5   | in       | float below                      |
      | String  | 8.5   | in       | decimal string, coerced to float |

    @engine-reference-debated
    Examples:
      | type   | value | expected | why                                                  |
      | String | 10    | out      | numeric string: 10 < 9 is false (as text "10" < "9") |
    # END GENERATED less-than-9

  @local @remote
  Scenario Outline: LESS_THAN_INCLUSIVE compares numbers, not text (LESS_THAN_INCLUSIVE "10" on trait "age")
    Given a stable provider with "operators" configuration
    And a String-flag with key "less-than-inclusive-10" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "age" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED less-than-inclusive-10
    Examples:
      | type    | value | expected | why                   |
      | Integer | 10    | in       | equal                 |
      | String  | 10    | in       | numeric string, equal |
      | Float   | 10.1  | out      | float above           |
      | String  | 100   | out      | numeric string above  |

    @integral-float
    Examples:
      | type  | value | expected | why                   |
      | Float | 10.0  | in       | integral float, equal |
    # END GENERATED less-than-inclusive-10

  @local @remote
  Scenario Outline: CONTAINS needs a string trait (CONTAINS "12" on trait "code")
    Given a stable provider with "operators" configuration
    And a String-flag with key "contains-12" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "code" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED contains-12
    Examples:
      | type   | value | expected | why          |
      | String | a12b  | in       | substring    |
      | String | ab    | out      | no substring |

    @engine-reference-debated
    Examples:
      | type    | value | expected | why                                                              |
      | String  | 3123  | out      | numeric string is coerced to an int, and an int contains nothing |
      | Integer | 3123  | out      | an int contains nothing                                          |
    # END GENERATED contains-12

  @local @remote
  Scenario Outline: NOT_CONTAINS needs a string trait (NOT_CONTAINS "12" on trait "code")
    Given a stable provider with "operators" configuration
    And a String-flag with key "not-contains-12" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "code" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED not-contains-12
    Examples:
      | type   | value | expected | why          |
      | String | abc   | in       | no substring |
      | String | a12b  | out      | substring    |

    @engine-reference-debated
    Examples:
      | type    | value | expected | why                                                              |
      | String  | 345   | out      | numeric string is coerced to an int; NOT_CONTAINS needs a string |
      | Integer | 345   | out      | NOT_CONTAINS needs a string                                      |
    # END GENERATED not-contains-12

  @local @remote
  Scenario Outline: REGEX matches a trait as text (REGEX "^[0-9]+$" on trait "code")
    Given a stable provider with "operators" configuration
    And a String-flag with key "regex-digits" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "code" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED regex-digits
    Examples:
      | type    | value | expected | why                           |
      | String  | 123   | in       | matches                       |
      | Integer | 123   | in       | an int is matched as its text |
      | String  | 12a   | out      | trailing letter               |
      | Float   | 1.5   | out      | float text has a dot          |

    @integral-float @engine-reference-debated
    Examples:
      | type  | value | expected | why                                         |
      | Float | 5.0   | out      | integral float is matched as "5.0", not "5" |
    # END GENERATED regex-digits

  @local @remote
  Scenario Outline: REGEX matches from the start of the trait (REGEX "[0-9]" on trait "code")
    Given a stable provider with "operators" configuration
    And a String-flag with key "regex-digit" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "code" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED regex-digit
    Examples:
      | type   | value | expected | why                                                                 |
      | String | 1a    | in       | digit at the start                                                  |
      | String | a1    | out      | digit not at the start: the reference engine matches from the start |
    # END GENERATED regex-digit

  @local @remote
  Scenario Outline: REGEX on a boolean trait (REGEX "^true$" on trait "beta")
    Given a stable provider with "operators" configuration
    And a String-flag with key "regex-true" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "beta" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED regex-true
    Examples:
      | type   | value | expected | why           |
      | String | true  | in       | the text true |

    @engine-reference-debated
    Examples:
      | type    | value | expected | why                                                     |
      | Boolean | true  | out      | a bool is matched as the reference engine's text for it |
    # END GENERATED regex-true

  @local @remote
  Scenario Outline: IN compares a trait as text (IN "5,6,7" on trait "level")
    Given a stable provider with "operators" configuration
    And a String-flag with key "in-5-6-7" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "level" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED in-5-6-7
    Examples:
      | type    | value | expected | why                         |
      | Integer | 5     | in       | int is compared as its text |
      | String  | 5     | in       | the text 5                  |
      | Integer | 8     | out      | not in the list             |

    @engine-reference-debated
    Examples:
      | type   | value | expected | why                                              |
      | String | 05    | in       | leading zero: coerced to 5, then compared as "5" |

    @integral-float @engine-reference-debated
    Examples:
      | type  | value | expected | why                        |
      | Float | 5.0   | out      | a float is never IN a list |
    # END GENERATED in-5-6-7

  @local @remote
  Scenario Outline: IN never matches a float (IN "5.5,abc" on trait "level")
    Given a stable provider with "operators" configuration
    And a String-flag with key "in-decimal" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "level" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED in-decimal
    Examples:
      | type   | value | expected | why          |
      | String | abc   | in       | the text abc |

    @engine-reference-debated
    Examples:
      | type   | value | expected | why                                                                  |
      | String | 5.5   | out      | decimal string is coerced to a float, and a float is never IN a list |
      | Float  | 5.5   | out      | a float is never IN a list                                           |
    # END GENERATED in-decimal

  @local @remote
  Scenario Outline: IN never matches a boolean (IN "true,false" on trait "beta")
    Given a stable provider with "operators" configuration
    And a String-flag with key "in-true-false" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "beta" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED in-true-false
    Examples:
      | type   | value | expected | why           |
      | String | true  | in       | the text true |

    @engine-reference-debated
    Examples:
      | type    | value | expected | why                       |
      | Boolean | true  | out      | a bool is never IN a list |
      | Boolean | false | out      | a bool is never IN a list |
    # END GENERATED in-true-false

  @local @remote
  Scenario Outline: MODULO needs a number (MODULO "2|0" on trait "level")
    Given a stable provider with "operators" configuration
    And a String-flag with key "modulo-2-0" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "level" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED modulo-2-0
    Examples:
      | type    | value | expected | why          |
      | Integer | 4     | in       | even         |
      | Integer | 5     | out      | odd          |
      | Float   | 4.5   | out      | not integral |
      | String  | four  | out      | not a number |

    @engine-reference-debated
    Examples:
      | type    | value | expected | why                                             |
      | String  | 4     | in       | numeric string is coerced to 4                  |
      | Boolean | true  | out      | bool is a number to the reference engine: 1 % 2 |
      | Boolean | false | in       | bool is a number to the reference engine: 0 % 2 |

    @integral-float
    Examples:
      | type  | value | expected | why            |
      | Float | 4.0   | in       | integral float |
    # END GENERATED modulo-2-0

  @local @remote
  Scenario Outline: IS_SET is about presence, not truthiness (IS_SET on trait "plan")
    Given a stable provider with "operators" configuration
    And a String-flag with key "is-set-plan" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "<key>" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED is-set-plan
    Examples:
      | key   | type    | value | expected | why                                |
      | plan  | String  | free  | in       | set                                |
      | plan  | String  |       | in       | empty string is set                |
      | plan  | Integer | 0     | in       | zero is set                        |
      | plan  | Boolean | false | in       | false is set                       |
      | other | String  | free  | out      | a different trait is set, not plan |
    # END GENERATED is-set-plan

  @local @remote
  Scenario Outline: IS_NOT_SET is about presence, not truthiness (IS_NOT_SET on trait "plan")
    Given a stable provider with "operators" configuration
    And a String-flag with key "is-not-set-plan" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "<key>" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED is-not-set-plan
    Examples:
      | key   | type    | value | expected | why                                |
      | plan  | String  | free  | out      | set                                |
      | plan  | String  |       | out      | empty string is set                |
      | plan  | Integer | 0     | out      | zero is set                        |
      | plan  | Boolean | false | out      | false is set                       |
      | other | String  | free  | in       | a different trait is set, not plan |
    # END GENERATED is-not-set-plan

  @local @remote
  Scenario Outline: IS_SET and IS_NOT_SET for an identity with no traits at all
    Given a stable provider with "operators" configuration
    And a String-flag with key "<flag>" and a default value "fallback"
    When the flag is evaluated for identity "operators-user"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED no-traits
    Examples:
      | flag            | expected |
      | is-set-plan     | out      |
      | is-not-set-plan | in       |
    # END GENERATED no-traits

  # The split hashes "<segment id>,<api_key>_<identity>"; a trait, of any type, must not move it.
  # Each identity is also chosen so that hashing the bare identifier would put it on the other side.
  @local @remote
  Scenario Outline: PERCENTAGE_SPLIT ignores traits (PERCENTAGE_SPLIT "50")
    Given a stable provider with "operators" configuration
    And a String-flag with key "percentage-split-50" and a default value "fallback"
    When the flag is evaluated for identity "<identity>" with trait "level" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED percentage-split-50
    Examples:
      | identity     | type    | value | expected | hash    |
      | split-user-8 | Integer | 5     | in       | 11.8924 |
      | split-user-8 | String  | 5     | in       | 11.8924 |
      | split-user-1 | Integer | 5     | out      | 59.0118 |
      | split-user-1 | String  | 5     | out      | 59.0118 |
    # END GENERATED percentage-split-50

  @local @remote
  Scenario Outline: EQUAL with a :semver value (EQUAL "1.2.3:semver" on trait "version")
    Given a stable provider with "operators" configuration
    And a String-flag with key "semver-equal" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "version" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED semver-equal
    Examples:
      | type   | value      | expected | why                             |
      | String | 1.2.3      | in       | same version                    |
      | String | 1.2.4      | out      | different patch                 |
      | String | 1.2.3-beta | out      | pre-release of the same version |
    # END GENERATED semver-equal

  @local @remote
  Scenario Outline: NOT_EQUAL with a :semver value (NOT_EQUAL "1.2.3:semver" on trait "version")
    Given a stable provider with "operators" configuration
    And a String-flag with key "semver-not-equal" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "version" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED semver-not-equal
    Examples:
      | type   | value | expected | why               |
      | String | 1.2.4 | in       | different version |
      | String | 1.2.3 | out      | same version      |
    # END GENERATED semver-not-equal

  @local @remote
  Scenario Outline: GREATER_THAN with a :semver value compares versions (GREATER_THAN "1.2.3:semver" on trait "version")
    Given a stable provider with "operators" configuration
    And a String-flag with key "semver-greater-than" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "version" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED semver-greater-than
    Examples:
      | type   | value      | expected | why                                              |
      | String | 1.10.0     | in       | 1.10.0 > 1.2.3 as versions (not as text)         |
      | String | 1.2.4      | in       | patch above                                      |
      | String | 1.2.3      | out      | same version                                     |
      | String | 1.2.3-rc.1 | out      | a pre-release sorts below its release            |
      | String | 2          | out      | "2" is coerced to an int, which is not a version |

    @engine-reference-debated
    Examples:
      | type    | value | expected | why                     |
      | Integer | 2     | out      | an int is not a version |
    # END GENERATED semver-greater-than

  @local @remote
  Scenario Outline: GREATER_THAN_INCLUSIVE with a :semver value (GREATER_THAN_INCLUSIVE "1.2.3:semver" on trait "version")
    Given a stable provider with "operators" configuration
    And a String-flag with key "semver-greater-than-inclusive" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "version" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED semver-greater-than-inclusive
    Examples:
      | type   | value | expected | why          |
      | String | 1.2.3 | in       | same version |
      | String | 1.2.2 | out      | below        |
    # END GENERATED semver-greater-than-inclusive

  @local @remote
  Scenario Outline: LESS_THAN with a :semver value compares versions (LESS_THAN "2.0.0:semver" on trait "version")
    Given a stable provider with "operators" configuration
    And a String-flag with key "semver-less-than" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "version" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED semver-less-than
    Examples:
      | type   | value       | expected | why                                                     |
      | String | 1.99.0      | in       | below                                                   |
      | String | 2.0.0-alpha | in       | a pre-release sorts below its release                   |
      | String | 10.0.0      | out      | 10.0.0 > 2.0.0 as versions (as text "10.0.0" < "2.0.0") |
    # END GENERATED semver-less-than

  @local @remote
  Scenario Outline: LESS_THAN_INCLUSIVE with a :semver value (LESS_THAN_INCLUSIVE "2.0.0:semver" on trait "version")
    Given a stable provider with "operators" configuration
    And a String-flag with key "semver-less-than-inclusive" and a default value "fallback"
    When the flag is evaluated for identity "operators-user" with trait "version" of type "<type>" = "<value>"
    Then the flag value should be "<expected>"

    # BEGIN GENERATED semver-less-than-inclusive
    Examples:
      | type   | value | expected | why          |
      | String | 2.0.0 | in       | same version |
      | String | 2.0.1 | out      | above        |
    # END GENERATED semver-less-than-inclusive

