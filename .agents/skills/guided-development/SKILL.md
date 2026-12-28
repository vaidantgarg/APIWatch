---
name: guided-development
description: Guide an approved APIWatch development increment from acceptance criteria through implementation, testing, code walkthrough, and mentor review. Use for project foundation and feature work.
---

# Guided development

1. Read the applicable `AGENTS.md`, the project requirements, and the current plan. Inspect the relevant files and Git status. Confirm the approved checkpoint and surface any conflicts or blockers before the affected work.
2. Before editing, explain the problem, the relevant concepts, the smallest proposed implementation, the files involved, and how the learner can recognize success. Use an API testing or SQL analogy when it makes a new concept easier to understand.
3. Implement the approved increments in dependency order. Start with each normal entry point. Cover meaningful negative, boundary, and failure cases with controlled inputs. Review changes and record actual commands, results, and anything still unverified. Continue after verification.
4. Walk through important code in execution order, explaining file responsibilities, important imports, inputs, outputs, dependencies, and relevant failures or database operations. Tie any Clean Code or SOLID claims to a specific implementation choice and its benefit.
5. Update the relevant documentation. Record concepts explained separately from learning the user has demonstrated. Report the objective, implementation, relative file paths, execution flow, verification, VS Code reproduction, mentor update, and next step.
6. During accelerated development, share brief milestone results and save teaching detail for the developer and mentor guides. Pause for approval only at the repository's explicit boundaries or when user intervention is the only path forward.

## Reviewing APIWatch changes

Read docs/CLEAN_CODE.md and apply chapters 1-10 module by module. Inventory tracked and untracked source with Git. Include existing edits and inspect callers, tests and error paths. Prioritize incorrect behavior over style. Give a location, trigger, impact and test for each actionable finding. Preserve contracts and existing user edits. Use scripts.local_postgres --verify --browser for integrated checks on the separate verification database. Record skipped checks and distinguish manual line review from automated scans. Resume full audits from docs/CODE_REVIEW.md after checking for changes.
