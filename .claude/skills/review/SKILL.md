---
description: Review the current changes before the owner commits
disable-model-invocation: true
---

Review the current changes (`git diff` and `git diff --staged`).

Check, in this order:
1. Does it match docs/design.md and the decisions? Flag anything that goes beyond them.
2. Bugs and edge cases.
3. Missing or weak tests.
4. Naming, readability, and anything I might not understand.

List findings with file and line. Don't change any files.
End with: ready to commit, or what to fix first.
