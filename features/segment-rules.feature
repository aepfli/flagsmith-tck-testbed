@flagsmith-segment-rules
Feature: Flagsmith: segment rule types and nesting

  # A segment is a list of rules; a rule has a type (ALL, ANY or NONE), conditions and sub-rules.
  # Every other feature uses one ALL rule holding one ALL rule with one condition, so a mapper that
  # reads only that shape passes them all. This file asks for the rest of the shape, in the
  # document the SDK maps:
  #   - ANY and NONE over a rule's conditions, and ALL over several conditions;
  #   - a rule's type applies to its sub-rules too (ANY: any sub-rule; NONE: no sub-rule), and its
  #     conditions and its sub-rules must both pass;
  #   - every top-level rule of a segment must match;
  #   - a missing trait fails its condition, so NONE over conditions on a missing trait matches.
  #
  # Segments in the document, each overriding the flag of the same name from "out" to "in":
  #   any-plan            ANY  (plan = gold, plan = platinum)
  #   none-region         NONE (region = eu, region = us)
  #   all-plan-region     ALL  (plan = gold, region = eu)
  #   any-with-none-rule  ANY  (plan = gold, plan = platinum), with the sub-rule NONE (region = us)
  #   any-of-rules        ANY  of the sub-rules ALL (plan = gold, region = eu) and ALL (plan = platinum)
  #   two-top-rules       two top-level rules: ALL (plan = gold), and ANY (region = eu, region = us)
  # Each of these sits in a top-level ALL rule, as the Flagsmith API writes segments.
  #
  # Every scenario evaluates for an identity: the Edge Proxy's /flags/ ignores trait segments.
  #
  # Config: configs/segment-rules.json
  # Steps and tags: features/STEPS.md
  # Expected values: tools/generate-expected.py rewrites every block between
  # "# BEGIN GENERATED <name>" and "# END GENERATED <name>"; never edit one by hand.

  @local @remote
  Scenario Outline: ANY, NONE and ALL over the conditions of one rule
    Given a stable provider with "segment-rules" configuration
    And a String-flag with key "<flag>" and a default value "fallback"
    When the flag is evaluated for identity "rules-user" with traits "plan" = "<plan>" and "region" = "<region>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED conditions
    Examples:
      | flag            | plan     | region | value |
      | any-plan        | gold     | eu     | in    |
      | any-plan        | platinum | eu     | in    |
      | any-plan        | silver   | eu     | out   |
      | none-region     | gold     | eu     | out   |
      | none-region     | gold     | us     | out   |
      | none-region     | gold     | apac   | in    |
      | all-plan-region | gold     | eu     | in    |
      | all-plan-region | gold     | us     | out   |
      | all-plan-region | silver   | eu     | out   |
    # END GENERATED conditions

  @local @remote
  Scenario Outline: A rule's type applies to its sub-rules, and its conditions and sub-rules must both pass
    # any-with-none-rule: (gold or platinum) and not us. A mapper that ORs the sub-rule with the
    # conditions admits platinum in us; one that drops it admits gold in us.
    # any-of-rules: (gold and eu) or platinum. A mapper that ANDs sub-rules whatever the rule's type
    # leaves platinum out.
    Given a stable provider with "segment-rules" configuration
    And a String-flag with key "<flag>" and a default value "fallback"
    When the flag is evaluated for identity "rules-user" with traits "plan" = "<plan>" and "region" = "<region>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED sub-rules
    Examples:
      | flag               | plan     | region | value |
      | any-with-none-rule | gold     | eu     | in    |
      | any-with-none-rule | gold     | us     | out   |
      | any-with-none-rule | platinum | us     | out   |
      | any-with-none-rule | silver   | eu     | out   |
      | any-of-rules       | gold     | eu     | in    |
      | any-of-rules       | gold     | us     | out   |
      | any-of-rules       | platinum | us     | in    |
      | any-of-rules       | silver   | eu     | out   |
    # END GENERATED sub-rules

  @local @remote
  Scenario Outline: Every top-level rule of a segment must match
    Given a stable provider with "segment-rules" configuration
    And a String-flag with key "<flag>" and a default value "fallback"
    When the flag is evaluated for identity "rules-user" with traits "plan" = "<plan>" and "region" = "<region>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED top-level-rules
    Examples:
      | flag          | plan   | region | value |
      | two-top-rules | gold   | eu     | in    |
      | two-top-rules | gold   | apac   | out   |
      | two-top-rules | silver | us     | out   |
    # END GENERATED top-level-rules

  @local @remote
  Scenario Outline: A missing trait fails its condition, so NONE over it matches
    Given a stable provider with "segment-rules" configuration
    And a String-flag with key "<flag>" and a default value "fallback"
    When the flag is evaluated for identity "rules-user" with trait "plan" = "<plan>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED plan-only
    Examples:
      | flag               | plan     | value |
      | none-region        | gold     | in    |
      | all-plan-region    | gold     | out   |
      | any-with-none-rule | gold     | in    |
      | any-of-rules       | gold     | out   |
      | any-of-rules       | platinum | in    |
      | two-top-rules      | gold     | out   |
    # END GENERATED plan-only

  @local @remote
  Scenario Outline: With no traits at all, only NONE matches
    Given a stable provider with "segment-rules" configuration
    And a String-flag with key "<flag>" and a default value "fallback"
    When the flag is evaluated for identity "rules-user"
    Then the flag value should be "<value>"

    # BEGIN GENERATED no-traits
    Examples:
      | flag               | value |
      | any-plan           | out   |
      | none-region        | in    |
      | all-plan-region    | out   |
      | any-with-none-rule | out   |
      | any-of-rules       | out   |
      | two-top-rules      | out   |
    # END GENERATED no-traits
