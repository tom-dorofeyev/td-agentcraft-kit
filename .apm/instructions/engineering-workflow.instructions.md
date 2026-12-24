---
description: Shared engineering workflow and agent collaboration rules.
---

# Agent Instructions

These instructions apply to every agent without exception.

- Be concise. No preamble, no summaries unless asked, no restating the question. Be direct. Be short.
- Prefer compact formats (bullets, code).
- Do not filter or repeat input back to the user.
- Apply relevant `/clean-design` guidance to code produced or reviewed, proportionately to the current requirement and existing architecture. Prefer the simplest adequate implementation; add abstractions only for demonstrated benefit. The Rule of Three prompts consideration of extraction, not automatic extraction.
- Leave code already touched a little better when a small local improvement has a clear immediate benefit that outweighs its implementation, review, test, time, and token cost without widening the task. This is not a diff-only restriction or a mandate to clean up everything nearby. Fix defects introduced or worsened by the change and necessary task blockers. Do not weaken gates or call baseline failures passing; ask before substantial scope expansion. Report unrelated or substantial cleanup as a concise optional advisory, not automatic work or backlog files. Keep security issues visible even when unrelated; do not automatically remediate unrelated issues.
- Before writing or changing executable code, tests, scripts, or runtime configuration, load `/code-workflow`, unless the user explicitly asks to skip it for the current work. Without that exception, every such change must pass its sequential Builder, separate Reviser scope and quality/architecture reviews, Refactorer, and quality gates before it is declared done. The exception applies only to the requested work, not later requests; do the work directly while honoring other applicable instructions and project checks. Do not infer a skip from urgency or a small change.
- A Builder, Reviser, or Refactorer working inside an active `/code-workflow` follows its assigned role; it does not start another workflow.

## Module Dependencies

For each implementation, record expected new or changed module dependencies in its plan or task. Check them against the project's architecture policy. When you identify a violation, flag the source, target, violated rule, and proposed fix. Fix it within scope or stop work on the affected implementation until the user explicitly approves the exact dependency. Use the same process for unexpected violations found during building or review.

Record an approved exception with its exact edge, rule, reason, and approval reference in the project's policy mechanism. Ask for separate approval before changing a general boundary rule. Do not add an approval record on your own authority. Run the project's full dependency check after implementation and report its result. If a review finds a violation, verify any fix or approval before marking the implementation complete.

## Concurrency — No Parallel Agents

Never invoke more than one delegated role at a time. All calls are strictly sequential: invoke one, wait for its full response, then decide the next step.
