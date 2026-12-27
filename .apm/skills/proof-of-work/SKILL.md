---
name: proof-of-work
description: Require executable, requirement-focused proof whenever writing or changing production code, tests, scripts, or configuration that changes runtime behavior.
---

# Proof of Work

Every code change needs evidence that the requested behavior works. Before editing executable code, identify the observable requirement and the smallest automated check that proves it.

Select concrete input and expected outcome examples from the requirement or contract before implementation, including relevant boundaries and failure cases. Choose a stable public boundary that exercises the behavior; use integration tests when the interaction between components is the risk.

## Required Evidence

- Add or update a test that exercises the production code through the chosen interface and asserts observable outcomes. Derive expected results from requirements, examples, or contracts. Keep the logic under test out of assertions, helpers, and fakes. Check that the test would fail for a plausible defect in the requested behavior.
- For consequential behavior, check test effectiveness with a targeted mutation or deliberate fault when practical. Confirm the relevant test fails, restore the code, and rerun it. Report the fault and result, or why the check was impractical; do not count unrelated setup failures as detection.
- Run that focused test after the change. Run the project's build and full relevant test suite when available.
- Report the exact commands and their pass/fail results with the completed change.

Use the repository's existing test framework and conventions. For a bug fix, first reproduce the defect with a failing test where practical. For a new behavior, write the acceptance or unit/integration test before or alongside the implementation. When testing first, confirm the failure reflects missing behavior, not broken setup.

## Valid Alternatives

When an automated test cannot exercise the change, use the strongest executable verification available, such as a compiler/type check, linter with a behavior-specific rule, integration harness, smoke test, or reproducible command. State why a conventional test is not possible, what was run, and the remaining gap.

Build success, type checking, linting, code review, and an assertion-free command alone are not proof of the requested behavior when a behavior-focused test is feasible.

## Gate

Do not describe a code change as complete, working, or ready until its evidence passes. If verification is blocked or fails, keep the change incomplete, report the blocker or failure, and do not claim proof.
