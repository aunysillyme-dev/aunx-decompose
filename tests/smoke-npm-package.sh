#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
scratch_dir=$(mktemp -d)
trap 'rm -rf "$scratch_dir"' EXIT
export npm_config_cache="$scratch_dir/npm-cache"
export DECOMPOSE_RECIPES="$scratch_dir/recipes.json"

archive=$(npm pack --ignore-scripts --pack-destination "$scratch_dir" --silent)
mkdir "$scratch_dir/project"
cd "$scratch_dir/project"
printf '{"private":true}\n' > package.json
npm install --offline --ignore-scripts --no-audit --no-fund --no-package-lock "$scratch_dir/$archive"

checker=./node_modules/.bin/aunx-decompose
"$checker" install --agent all --project
for target in .agent .agents .claude .cursor .gemini .github .opencode .qwen; do
    test -f "$target/skills/decompose/SKILL.md"
done

skill_dir=.agents/skills/decompose
"$checker" check --plan "$skill_dir/examples/plan.json"
python3 "$skill_dir/scripts/decompose.py" --plan "$skill_dir/examples/plan.json"
for flag in pr push; do
    cat > CARD.md <<EOF
---
kind: build
ask: Add a CSV export
paths: $PWD/export.py
$flag: no
---
EOF
    "$checker" check --task CARD.md | python3 -c '
import json
import sys

kinds = [step["kind"] for step in json.load(sys.stdin)]
if kinds != ["frame", "code", "test-run", "audit-needed"]:
    sys.exit("Unexpected step kinds: " + repr(kinds))
'
done
printf 'Packed installer and checker passed.\n'
