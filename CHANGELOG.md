# Changelog

## 0.4.0 (unreleased)

- Breaking: the `ship` step kind is now `pr` (push the branch, open the pull request, merge it after review, pull main), and the card flag `ship: no` is now `pr: no`; a card that still sets `ship` is refused with an error. `push: no` still drops the step. Saved recipes and maps that name `ship` need the new kind.
- The source installer supports Antigravity and honors `COPILOT_HOME` for Copilot user installs. A failed forced reinstall preserves the existing skill.
- The installed helper resolves its path and default recipe store from a clean skill-only installation.
- Advisor patch validation reports malformed operations, and dispatch counts only units in the selected group. Deep dependency graphs validate in either row order.
- JSON output preserves an applied advisor review across picks-only edits and separates requested importance from the computed value.
- The live site build uses one agent guide filename, and pull requests verify the Python checker, packaged installer, and website builds.

## 0.3.1

- `--plan` accepts its own `--json` output, with or without `--apply-patch`, so picks can be added to a saved plan and checked again. Unknown fields are still rejected.
- A split that adds a review child now gates every reader of the split unit on that review.
- Parallel top-level writers in one wave get the `split-worktrees` shape, not `single`.
- Warnings for an output no unit reads and for a gated map with no invalidator. Warnings never change the exit code.
- When the advisor gate fires, the checker prints one question per trigger, naming the units and the metric.
- SKILL.md: the reviewer runs on a different model family from the map's author, and a single-model setup skips the picking step.

## 0.3.0

- Multi-agent skill installs: repeat `--agent` for Claude Code, Codex, Gemini CLI, Cursor, OpenCode, Copilot CLI and Qwen Code, or use `--agent all`. User and project installs support `--force` per destination.
- Added Gemini CLI extension and slash command, Codex plugin manifest, and Cursor plugin and marketplace. The Claude Code manifest also supports Copilot CLI.
- Agent-neutral helper path guidance, matching plugin versions and npm package metadata, with the existing Claude Code, Hermes and skills.sh install paths preserved.

## 0.2.1

- Published on npm as `aunx-decompose`. `npx aunx-decompose install` copies the skill to `~/.claude/skills/decompose`, and `npx aunx-decompose check` runs the checker.
- Listed on skills.sh: `npx skills add aunysillyme-dev/aunx-skills --skill decompose`.
- The skill now works when installed on its own, outside the plugin, where `CLAUDE_PLUGIN_ROOT` is not set.
- README trailer, a CHANGELOG, and search and AI answer metadata (keywords, FAQ, llms.txt).

## 0.2.0

- Unit maps: 14 types by 3 speeds, clause coverage, false and missing edge checks, parallel waves, dispatch shapes, an advisor gate with patches, the critical path and a plan table.

## 0.1.0

- Step plans with dependency cycle and write-path overlap checks, parallel waves and reusable task recipes.
