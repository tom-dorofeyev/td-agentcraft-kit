---
name: branch-naming
description: Choose a name for a new Git branch when no project-specific branch-naming skill or explicit branch-naming instructions apply.
---

# Branch Naming

Use the project's branch-naming skill if one applies. Otherwise, follow any explicit branch-naming instructions from the user or the repository. Skip branch listings and Git history when choosing a name.

If neither applies, use `<type>/<short-description>`. Write the description in lowercase kebab-case and choose the prefix that matches the main purpose of the branch.

| Prefix      | Purpose                   | Example                            |
| ----------- | ------------------------- | ---------------------------------- |
| `feature/`  | New functionality         | `feature/add-branch-naming-skill`  |
| `fix/`      | Bug fix                   | `fix/handle-empty-config`          |
| `hotfix/`   | Urgent production fix     | `hotfix/restore-sign-in`           |
| `chore/`    | Maintenance or tooling    | `chore/update-dependencies`        |
| `docs/`     | Documentation             | `docs/update-install-guide`        |
| `refactor/` | Code restructuring        | `refactor/simplify-config-loading` |
| `test/`     | Test coverage or fixtures | `test/cover-config-validation`     |
| `release/`  | Release preparation       | `release/prepare-v1-2-0`           |
