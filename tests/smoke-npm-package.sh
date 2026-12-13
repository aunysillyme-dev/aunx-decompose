#!/usr/bin/env bash
set -euo pipefail

archive=${1:-}
if [[ -n "$archive" && "$archive" != /* ]]; then
    archive="$PWD/$archive"
fi
cd "$(dirname "${BASH_SOURCE[0]}")/.."
scratch_dir=$(mktemp -d)
trap 'rm -rf "$scratch_dir"' EXIT
export npm_config_cache="$scratch_dir/npm-cache"
export DECOMPOSE_RECIPES="$scratch_dir/recipes.json"

if [[ -z "$archive" ]]; then
    filename=$(npm pack --ignore-scripts --pack-destination "$scratch_dir" --silent)
    archive="$scratch_dir/$filename"
fi
expected_version=$(node -p "require('./package.json').version")
mkdir "$scratch_dir/project"
cd "$scratch_dir/project"
printf '{"private":true}\n' > package.json
npm install --offline --ignore-scripts --no-audit --no-fund --no-package-lock "$archive"

checker=./node_modules/.bin/aunx-decompose
export HOME="$scratch_dir/home"
mkdir "$HOME"
test "$("$checker" --version)" = "$expected_version"
"$checker" install --agent all --project
for target in .agent .agents .claude .cursor .gemini .github .opencode .qwen; do
    test -f "$target/skills/decompose/SKILL.md"
done
COPILOT_HOME="$scratch_dir/custom profile" "$checker" install --agent copilot
test -f "$scratch_dir/custom profile/skills/decompose/SKILL.md"
test ! -e "$HOME/.copilot/skills/decompose"
env -u DECOMPOSE_RECIPES -u CLAUDE_PLUGIN_ROOT "$checker" install
claude_skill="$HOME/.claude/skills/decompose"
env -u DECOMPOSE_RECIPES -u CLAUDE_PLUGIN_ROOT python3 "$claude_skill/scripts/decompose.py" \
    --plan "$claude_skill/examples/plan.json" --json > "$scratch_dir/plan.json"

skill_dir=.agents/skills/decompose
"$checker" check --plan "$skill_dir/examples/plan.json"
python3 "$skill_dir/scripts/decompose.py" --plan "$skill_dir/examples/plan.json"
for flag in default pr push; do
    setting=""
    if [[ "$flag" != default ]]; then setting="$flag: no"; fi
    cat > CARD.md <<EOF
---
kind: build
ask: Add a CSV export
paths: $PWD/export.py
$setting
---
EOF
    "$checker" check --task CARD.md | python3 -c '
import json
import sys

kinds = [step["kind"] for step in json.load(sys.stdin)]
expected = ["frame", "code", "test-run", "audit-needed"]
if sys.argv[1] == "default":
    expected.append("pr")
if kinds != expected:
    sys.exit("Unexpected step kinds: " + repr(kinds))
' "$flag"
done
printf 'Packed installer and checker passed.\n'
