---
name: skill-creator
description: Create or improve a reusable Agent Cook skill, test its trigger and output against examples, and deliver a reviewable local skill package.
---
# Create or revise a skill

1. Identify the recurring task, intended user, inputs, output checks and cases where the skill should stay inactive. Use the conversation and verified corrections. Ask for missing requirements only when needed.
2. Work in a fresh drafts/<name>/ directory. For a revision, copy the original files first and keep the same name. Use a new name for a fork of a bundled or third-party skill. Do not edit mounted originals.
3. Write SKILL.md with YAML name matching the lowercase hyphenated directory and a specific description of when to use it. Explain the procedure and verification criteria. Keep reusable deterministic scripts in scripts/ and examples in references/. Never include credentials, conversation logs, private input samples or new permissions.
4. Exercise a normal example, an edge case and an unrelated prompt. Compare outputs with the previous version or no skill under identical conditions. Check objective assertions where possible. Report what you could actually test and any regressions.
5. Run python <this skill directory>/scripts/bundle.py drafts/<name> from the workspace. Submit <name>.skill.zip via submit_results. Summarize changes, tests and observed limits. The extension center reviews the diff before activation.
6. For CLI users the host owner can run agent-cook skill propose <name>.skill.zip, review with history and diff, then approve. Do not invoke host management commands inside the sandbox or claim a draft is installed.

The validation helper adapts anthropics/skills skill-creator under the bundled Apache-2.0 license.
