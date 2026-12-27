# AGENTS.md

Instructions for coding agents working with `aunx-decompose`.

## Use this skill

`aunx-decompose` splits a multi-step task into the smallest checkable units, checks clause coverage and write-path conflicts, builds parallel execution waves, and prints a plan table.

- Install the skill and plugins: `npx aunx-decompose`
- Read the portable skill contract: `skills/decompose/SKILL.md`
- Supported hosts: Claude Code, Codex CLI, Gemini CLI, Antigravity, Cursor, Copilot CLI, OpenCode, Qwen Code, and Hermes.

## Contribute

### Verify changes locally

Run the same checks enforced in `.github/workflows/checks.yml`:

```sh
python3 -m unittest discover -s tests
bash tests/smoke-npm-package.sh
```

### Repository layout

- `skills/decompose/`: core `SKILL.md`, validator scripts, and references
- `bin/aunx-decompose.mjs`: `npx aunx-decompose` installer entrypoint
- `.claude-plugin/`, `.codex-plugin/`, `.cursor-plugin/`, `gemini-extension.json`, `plugin.yaml`: host plugin manifests
- `tests/`: Python unit tests and npm package smoke test
- `website/`: product site source deployed to `https://decompose.aunysillyme.dev`

### Guidelines

- Keep host plugin versions and `package.json` metadata in sync when cutting a release.
- Never commit secrets, tokens, or local absolute home paths.
- Keep `README.md` and `llms.txt` aligned with the implemented CLI flags and supported hosts.
