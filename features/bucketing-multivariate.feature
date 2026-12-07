@flagsmith-bucketing
Feature: Flagsmith: multivariate allocation across identities

  # Every SDK, in every language, and the Edge Proxy put the same identity in the same variant.
  #
  # engine-test-data already proves the engines agree once they hold an evaluation context. What
  # it cannot reach is everything before that, and that is what these rows target:
  #   - the SDK's mapping of the environment document onto its engine: which value is hashed
  #     ("<api_key>_<identifier>", not the bare identifier and not the SDK key), the feature key
  #     (the feature state's django_id), and variant order (by multivariate value id; the document
  #     lists them out of id order on purpose);
  #   - the SDK's public API and the transport: identifiers reach the engine byte for byte, with no
  #     trimming, case folding, Unicode normalisation or URL mangling;
  #   - local and remote agreement. Every scenario runs in both modes against the same generated
  #     expectation, so local == expected == remote; a separate agreement scenario would need a
  #     harness holding two clients at once and would say less about which side is wrong.
  #
  # mv-allocation is red 20 / green 30 / blue 50 (ordered by id: red [0,20), green [20,50), blue
  # [50,100)), control "control". The hash column is generated too. Two rows that look alike
  # (alice/Alice/ALICE, NFC/NFD café, one or two spaces) are distinct identities and may land
  # differently; that is the point.
  #
  # Config: launchpad/configs/bucketing-multivariate.json
  # Steps and tags: features/STEPS.md
  # Expected values: tools/generate-expected.py rewrites every block between
  # "# BEGIN GENERATED <name>" and "# END GENERATED <name>"; never edit one by hand.

  @local @remote
  Scenario Outline: an identity lands on the variant its hash selects
    Given a Flagsmith environment with "bucketing-multivariate" configuration
    And a String-flag with key "mv-allocation" and a default value "fallback"
    When the flag is evaluated for identity "<identity>"
    Then the flag value should be "<value>"

    # BEGIN GENERATED mv-allocation
    Examples:
      | identity                                                         | value | hash    | why                               |
      | c1fa9e6c-aee9-5cc5-b585-f0a690692984                             | red   | 5.9012  | UUID                              |
      | f5c91666-fa54-5213-a013-d7f104d844e2                             | blue  | 58.7117 | UUID                              |
      | 4EA8F903-9016-5923-A752-9FBB36F70F57                             | green | 43.7187 | UUID, upper case                  |
      | alice                                                            | red   | 19.9640 | ASCII                             |
      | Alice                                                            | green | 46.0892 | case variant of alice             |
      | ALICE                                                            | blue  | 83.4167 | case variant of alice             |
      | user-42                                                          | green | 29.5659 | ASCII                             |
      | user+tag@example.com                                             | red   | 0.0300  | plus and at sign                  |
      | tom&jerry=friends?                                               | red   | 10.3721 | query-string metacharacters       |
      | 100%                                                             | blue  | 91.1782 | percent sign                      |
      | john doe                                                         | red   | 0.9202  | space inside                      |
      | john  doe                                                        | red   | 6.1812  | two spaces inside                 |
      | café                                                             | green | 23.4547 | Latin diacritic, NFC (U+00E9)     |
      | café                                                            | blue  | 57.5215 | Latin diacritic, NFD (e + U+0301) |
      | Ångström-Øresund                                                 | blue  | 88.3077 | Latin diacritics                  |
      | 山田太郎                                                             | blue  | 78.0856 | CJK                               |
      | 用户-七                                                             | blue  | 67.5335 | CJK                               |
      | 🚀                                                                | blue  | 76.1552 | emoji, astral plane               |
      | 👩‍💻-dev                                                          | red   | 0.0500  | emoji ZWJ sequence                |
      | 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef | blue  | 85.2170 | 1 KB ASCII                        |
    # END GENERATED mv-allocation
