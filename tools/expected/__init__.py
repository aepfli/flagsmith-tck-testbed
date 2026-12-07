"""Per-area expectation modules for tools/generate-expected.py.

Each module owns some `# BEGIN GENERATED <name>` blocks and declares which:

    FEATURES   glob patterns (under features/) of the files whose blocks it may own
    TABLES     {name: generate(body, indent) -> new body lines}; `body` is what sits between the
               markers now, `indent` the BEGIN marker's indentation
    CASES      a list every generate() appends its evaluations to (for --cases)
    report()   optional: lines printed to stderr after a run

A block is owned when its file matches one of a module's FEATURES and its name is in that module's
TABLES. The driver never touches any other block.
"""

from . import bucketing, hide_disabled_flags, operators, override_priority, segment_rules

MODULES = (bucketing, override_priority, operators, segment_rules, hide_disabled_flags)
