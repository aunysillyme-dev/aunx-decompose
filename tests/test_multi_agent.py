import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

try:
    import tomllib
except ImportError:  # The Python helper supports versions before tomllib.
    tomllib = None


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "bin/aunx-decompose.mjs"
AGENTS = {
    "claude": (".claude/skills/decompose", ".claude/skills/decompose"),
    "codex": (".agents/skills/decompose", ".agents/skills/decompose"),
    "gemini": (".gemini/skills/decompose", ".gemini/skills/decompose"),
    "antigravity": (".gemini/config/skills/decompose", ".agent/skills/decompose"),
    "cursor": (".cursor/skills/decompose", ".cursor/skills/decompose"),
    "opencode": (".config/opencode/skills/decompose", ".opencode/skills/decompose"),
    "copilot": (".copilot/skills/decompose", ".github/skills/decompose"),
    "qwen": (".qwen/skills/decompose", ".qwen/skills/decompose"),
}
MANIFESTS = (
    ".claude-plugin/plugin.json",
    ".codex-plugin/plugin.json",
    ".agents/plugins/marketplace.json",
    ".cursor-plugin/plugin.json",
    ".cursor-plugin/marketplace.json",
    "gemini-extension.json",
)
INSTALLER_PRELOAD = """
const os = require('node:os');
const fs = require('node:fs');
const path = require('node:path');
os.homedir = () => process.env.DECOMPOSE_TEST_HOME;

if (process.env.DECOMPOSE_TEST_INSTALL_FAILURE === 'copy') {
  fs.cpSync = (_, destination) => {
    fs.mkdirSync(destination);
    fs.writeFileSync(path.join(destination, 'SKILL.md'), 'partial copy');
    throw new Error('simulated copy failure');
  };
}
const failure = process.env.DECOMPOSE_TEST_INSTALL_FAILURE;
if (failure === 'swap' || failure === 'restore') {
  const renameSync = fs.renameSync;
  fs.renameSync = (source, destination) => {
    if (path.basename(source) === 'replacement') throw new Error('simulated swap failure');
    if (failure === 'restore' && path.basename(source) === 'previous') {
      throw new Error('simulated restore failure');
    }
    return renameSync(source, destination);
  };
}
require('node:module').syncBuiltinESMExports();
"""
CHECKER_RUNNER = """
import runpy
import sys
from pathlib import Path

test_home = Path(sys.argv[1])
Path.home = classmethod(lambda cls: test_home)
sys.argv = sys.argv[2:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


class MultiAgentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / "home"
        self.project = Path(self.temp.name) / "project"
        self.home.mkdir()
        self.project.mkdir()
        self.preload = Path(self.temp.name) / "installer-preload.cjs"
        self.preload.write_text(INSTALLER_PRELOAD)
        self.env = dict(os.environ, DECOMPOSE_TEST_HOME=str(self.home))
        self.env.pop("COPILOT_HOME", None)
        self.env.pop("DECOMPOSE_RECIPES", None)
        self.env.pop("DECOMPOSE_TEST_INSTALL_FAILURE", None)

    def run_cli(self, *args, installer=INSTALLER, **env):
        return subprocess.run(["node", "-r", str(self.preload), str(installer), *args],
                              cwd=self.project, env={**self.env, **env},
                              capture_output=True, text=True)

    def run_installed_checker(self, destination, *args, **env):
        script = destination / "scripts/decompose.py"
        return subprocess.run([sys.executable, "-B", "-c", CHECKER_RUNNER,
                               str(self.home), str(script), *map(str, args)],
                              cwd=self.project, env={**self.env, **env},
                              capture_output=True, text=True)

    def assert_skill(self, destination):
        self.assertTrue((destination / "SKILL.md").is_file())
        self.assertTrue((destination / "scripts/decompose.py").is_file())
        self.assertFalse(list(destination.rglob("__pycache__")))

    def assert_one_line(self, result, destination):
        lines = (result.stdout + result.stderr).splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn(str(destination), lines[0])

    def test_each_agent_user_install(self):
        for agent, (user, _) in AGENTS.items():
            with self.subTest(agent=agent):
                result = self.run_cli("install", "--agent", agent)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assert_skill(self.home / user)
                self.assert_one_line(result, self.home / user)
                self.assertEqual(list(self.project.iterdir()), [])

    def test_each_agent_project_install(self):
        for agent, (_, project) in AGENTS.items():
            with self.subTest(agent=agent):
                result = self.run_cli("install", "--agent", agent, "--project")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assert_skill(self.project / project)
                self.assert_one_line(result, self.project / project)
                self.assertEqual(list(self.home.iterdir()), [])

    def test_default_claude_install(self):
        for flags, base in (((), self.home), (("--project",), self.project)):
            with self.subTest(flags=flags):
                result = self.run_cli("install", *flags)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assert_skill(base / AGENTS["claude"][0])
                self.assert_one_line(result, base / AGENTS["claude"][0])

    def test_default_claude_copy_uses_default_recipe_store(self):
        result = self.run_cli("install")
        self.assertEqual(result.returncode, 0, result.stderr)
        dest = self.home / AGENTS["claude"][0]

        result = self.run_installed_checker(dest, "--plan", dest / "examples/plan.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PLAN valid", result.stdout)

        card = self.project / "CARD.md"
        card.write_text("---\nkind: read\nask: Read the README\n---\n")
        result = self.run_installed_checker(dest, card)
        self.assertEqual(result.returncode, 0, result.stderr)
        steps = self.project / "steps.json"
        steps.write_text(result.stdout)

        result = self.run_installed_checker(dest, "--validate", steps, "--save-recipe", "custom")
        self.assertEqual(result.returncode, 0, result.stderr)
        store = self.home / ".claude/decompose/recipes.json"
        self.assertIn("custom", json.loads(store.read_text()))

        internal_store = dest / "user-recipes.json"
        result = self.run_installed_checker(dest, "--validate", steps, "--save-recipe", "custom",
                                          DECOMPOSE_RECIPES=str(internal_store))
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("outside the plugin directory", result.stderr)
        self.assertFalse(internal_store.exists())

    def test_plugin_without_npm_wrapper_rejects_internal_recipes(self):
        plugin = self.project / "plugin"
        shutil.copytree(ROOT / "skills", plugin / "skills")
        shutil.copytree(ROOT / ".claude-plugin", plugin / ".claude-plugin")
        skill = plugin / "skills/decompose"
        result = self.run_installed_checker(skill, "--plan", skill / "examples/plan.json",
                                            DECOMPOSE_RECIPES=str(plugin / "recipes.json"))
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("outside the plugin directory", result.stderr)

    def test_copilot_user_install_uses_configured_home(self):
        profile = Path(self.temp.name) / "custom copilot"
        result = self.run_cli("install", "--agent", "copilot", COPILOT_HOME=str(profile))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_skill(profile / "skills/decompose")
        self.assertFalse((self.home / AGENTS["copilot"][0]).exists())

        result = self.run_cli("install", "--agent", "copilot", "--project", COPILOT_HOME=str(profile))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_skill(self.project / AGENTS["copilot"][1])

    def test_skill_only_documented_command_works_without_plugin_root(self):
        result = self.run_cli("install", "--agent", "codex", "--project")
        self.assertEqual(result.returncode, 0, result.stderr)
        dest = self.project / AGENTS["codex"][1]
        bash_blocks = re.findall(r"```bash\n(.*?)```", (dest / "SKILL.md").read_text(), re.S)
        assignment = next(block for block in bash_blocks if 'decompose_helper="/absolute/' in block)
        assignment = assignment.replace("/absolute/path/to/decompose", str(dest))
        command = next(line for block in bash_blocks for line in block.splitlines()
                       if line.endswith('--plan "$plan_file"'))
        env = dict(self.env, plan_file=str(dest / "examples/plan.json"),
                   DECOMPOSE_RECIPES=str(self.project / "user-recipes.json"))
        env.pop("CLAUDE_PLUGIN_ROOT", None)
        result = subprocess.run(["bash", "-eu", "-c", assignment + command],
                                cwd=self.project, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PLAN valid", result.stdout)

    def test_all_installs_eight_destinations(self):
        for flags, base, index in (((), self.home, 0), (("--project",), self.project, 1)):
            with self.subTest(flags=flags):
                result = self.run_cli("install", "--agent", "all", *flags)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(result.stdout.splitlines()), 8)
                self.assertEqual(result.stderr, "")
                for paths in AGENTS.values():
                    self.assert_skill(base / paths[index])

    def test_repeated_agents_and_all_are_deduplicated(self):
        result = self.run_cli("install", "--agent", "codex", "--agent", "codex",
                              "--agent", "gemini")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 2)
        self.assert_skill(self.home / AGENTS["codex"][0])
        self.assert_skill(self.home / AGENTS["gemini"][0])
        self.assertFalse((self.home / ".claude").exists())
        result = self.run_cli("install", "--project", "--agent", "all", "--agent", "codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 8)

    def test_unknown_agent_exits_two_before_any_install(self):
        result = self.run_cli("install", "--agent", "codex", "--agent", "nope")
        self.assertEqual(result.returncode, 2)
        self.assertIn("nope", result.stderr)
        for agent in (*AGENTS, "all"):
            self.assertIn(agent, result.stderr)
        self.assertEqual(list(self.home.iterdir()), [])
        result = self.run_cli("install", "--agent", "nope")
        self.assertEqual(result.returncode, 2)

    def test_missing_agent_exits_two(self):
        result = self.run_cli("install", "--agent")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Valid agents:", result.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_existing_copy_preserved_and_force_replaces(self):
        result = self.run_cli("install", "--agent", "codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        dest = self.home / AGENTS["codex"][0]
        (dest / "SKILL.md").write_text("old copy")
        (dest / "old.txt").write_text("keep me")
        result = self.run_cli("install", "--agent", "codex")
        self.assertEqual(result.returncode, 1)
        self.assert_one_line(result, dest)
        self.assertEqual((dest / "SKILL.md").read_text(), "old copy")
        self.assertEqual((dest / "old.txt").read_text(), "keep me")
        result = self.run_cli("install", "--agent", "codex", "--force")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_skill(dest)
        self.assertNotEqual((dest / "SKILL.md").read_text(), "old copy")
        self.assertFalse((dest / "old.txt").exists())

    def test_failed_forced_copy_or_swap_keeps_the_existing_skill_usable(self):
        result = self.run_cli("install", "--agent", "codex", "--project")
        self.assertEqual(result.returncode, 0, result.stderr)
        dest = self.project / AGENTS["codex"][1]
        (dest / "old.txt").write_text("keep me")
        for failure in ("copy", "swap"):
            with self.subTest(failure=failure):
                result = self.run_cli("install", "--agent", "codex", "--project", "--force",
                                      DECOMPOSE_TEST_INSTALL_FAILURE=failure)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("simulated " + failure + " failure", result.stderr)
                self.assertEqual((dest / "old.txt").read_text(), "keep me")
                self.assertFalse((dest.parent / ".decompose-install").exists())
                check = self.run_installed_checker(dest, "--plan", dest / "examples/plan.json")
                self.assertEqual(check.returncode, 0, check.stderr)

        result = self.run_cli("install", "--agent", "codex", "--project", "--force")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((dest / "old.txt").exists())

    def test_incomplete_package_cannot_replace_a_working_install(self):
        self.assertEqual(self.run_cli("install").returncode, 0)
        dest = self.home / AGENTS["claude"][0]
        package = self.project / "package"
        shutil.copytree(ROOT / "bin", package / "bin")
        shutil.copy2(ROOT / "package.json", package)
        shutil.copytree(ROOT / "skills", package / "skills")
        (package / "skills/decompose/scripts/unitmap.py").unlink()
        result = self.run_cli("install", "--force", installer=package / "bin" / INSTALLER.name)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("scripts/unitmap.py", result.stderr)
        self.assertFalse((dest.parent / ".decompose-install").exists())
        check = self.run_installed_checker(dest, "--plan", dest / "examples/plan.json")
        self.assertEqual(check.returncode, 0, check.stderr)

    def test_failed_restore_retains_the_previous_copy_and_reports_its_path(self):
        result = self.run_cli("install", "--agent", "codex", "--project")
        self.assertEqual(result.returncode, 0, result.stderr)
        dest = self.project / AGENTS["codex"][1]
        (dest / "old.txt").write_text("keep me")

        result = self.run_cli("install", "--agent", "codex", "--project", "--force",
                              DECOMPOSE_TEST_INSTALL_FAILURE="restore")
        self.assertEqual(result.returncode, 1, result.stderr)
        previous = dest.parent / ".decompose-install/previous"
        self.assertIn("simulated swap failure", result.stderr)
        self.assertIn("simulated restore failure", result.stderr)
        self.assertIn(str(previous), result.stderr)
        self.assertEqual((previous / "old.txt").read_text(), "keep me")
        self.assert_skill(previous)

    def test_force_does_not_interfere_with_another_install(self):
        result = self.run_cli("install", "--agent", "codex", "--project")
        self.assertEqual(result.returncode, 0, result.stderr)
        dest = self.project / AGENTS["codex"][1]
        (dest / "old.txt").write_text("keep me")
        staging = dest.parent / ".decompose-install"
        staging.mkdir()
        (staging / "other-install.txt").write_text("staging")
        result = self.run_cli("install", "--agent", "codex", "--project", "--force")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Another install is active or was interrupted", result.stderr)
        self.assertEqual((dest / "old.txt").read_text(), "keep me")
        self.assertEqual((staging / "other-install.txt").read_text(), "staging")

    def test_conflict_continues_other_destinations(self):
        for flags, base, index in (((), self.home, 0), (("--project",), self.project, 1)):
            with self.subTest(flags=flags):
                dest = base / AGENTS["codex"][index]
                dest.mkdir(parents=True)
                (dest / "SKILL.md").write_text("old copy")
                result = self.run_cli("install", "--agent", "all", *flags)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(len(result.stdout.splitlines()), 7)
                self.assertEqual(len(result.stderr.splitlines()), 1)
                self.assertEqual((dest / "SKILL.md").read_text(), "old copy")
                for agent, paths in AGENTS.items():
                    if agent != "codex":
                        self.assert_skill(base / paths[index])
                result = self.run_cli("install", "--agent", "all", "--force", *flags)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(result.stdout.splitlines()), 8)
                self.assert_skill(dest)

    def test_filesystem_failure_continues_other_destinations(self):
        (self.home / ".agents").write_text("blocked")
        result = self.run_cli("install", "--agent", "codex", "--agent", "qwen")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertEqual(len(result.stdout.splitlines()), 1)
        self.assert_skill(self.home / AGENTS["qwen"][0])

    def test_installed_copy_excludes_cache_and_runs_checker(self):
        source = Path(self.temp.name) / "package"
        (source / "bin").mkdir(parents=True)
        shutil.copy2(INSTALLER, source / "bin" / INSTALLER.name)
        shutil.copy2(ROOT / "package.json", source / "package.json")
        shutil.copytree(ROOT / "skills", source / "skills")
        cache = source / "skills/decompose/scripts/__pycache__"
        cache.mkdir(exist_ok=True)
        (cache / "example.pyc").write_bytes(b"cache")
        result = self.run_cli("install", "--agent", "codex", installer=source / "bin" / INSTALLER.name)
        self.assertEqual(result.returncode, 0, result.stderr)
        dest = self.home / AGENTS["codex"][0]
        self.assert_skill(dest)
        result = self.run_installed_checker(dest, "--plan", dest / "examples/plan.json", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["waves"])

    def assert_manifest_version(self, path, version):
        data = json.loads(path.read_text())
        if "plugins" in data:
            versions = [entry["version"] for entry in data["plugins"]]
            if "version" in data.get("metadata", {}):
                versions.append(data["metadata"]["version"])
        else:
            versions = [data["version"]]
        self.assertTrue(versions, path)
        for actual in versions:
            self.assertEqual(actual, version, str(path))

    def test_json_manifest_versions(self):
        version = json.loads((ROOT / "package.json").read_text())["version"]
        self.assertRegex(version, r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
        for relative in MANIFESTS:
            with self.subTest(manifest=relative):
                self.assert_manifest_version(ROOT / relative, version)
        self.assertIn("version: " + version + "\n", (ROOT / "plugin.yaml").read_text())

    def test_manifest_version_mismatch_is_rejected(self):
        version = json.loads((ROOT / "package.json").read_text())["version"]
        manifest = Path(self.temp.name) / "plugin.json"
        manifest.write_text(json.dumps({"name": "aunx-decompose", "version": "0.0.0"}))
        with self.assertRaises(AssertionError):
            self.assert_manifest_version(manifest, version)

    def test_plugin_manifests_and_marketplace_sources(self):
        for directory in (".claude-plugin", ".codex-plugin", ".cursor-plugin"):
            with self.subTest(plugin=directory):
                plugin = json.loads((ROOT / directory / "plugin.json").read_text())
                self.assertEqual(plugin["name"], "aunx-decompose")
                self.assertTrue(plugin["description"])
                self.assertEqual(plugin["author"]["name"], "AunySillyMe")
                self.assertEqual(plugin["repository"], "https://github.com/aunysillyme-dev/aunx-decompose")
                self.assertEqual(plugin["license"], "MIT")
                if directory != ".cursor-plugin":
                    self.assertEqual(plugin["homepage"], plugin["repository"])
                if directory == ".codex-plugin":
                    self.assertEqual(plugin["skills"], "./skills/")
        for relative in (".agents/plugins/marketplace.json", ".cursor-plugin/marketplace.json"):
            with self.subTest(marketplace=relative):
                marketplace = json.loads((ROOT / relative).read_text())
                self.assertEqual(marketplace["name"], "aunx-decompose")
                self.assertEqual(len(marketplace["plugins"]), 1)
                plugin = marketplace["plugins"][0]
                self.assertEqual(plugin["name"], "aunx-decompose")
                self.assertEqual(plugin["source"], "./")

    @unittest.skipUnless(tomllib, "Gemini command parsing requires Python 3.11's tomllib")
    def test_gemini_command_and_extension(self):
        extension = json.loads((ROOT / "gemini-extension.json").read_text())
        self.assertEqual(extension["name"], "aunx-decompose")
        self.assertTrue(extension["description"])
        command = tomllib.loads((ROOT / "commands/decompose.toml").read_text())
        self.assertTrue(command["description"])
        prompt = command["prompt"]
        self.assertIn("{{args}}", prompt)
        self.assertNotIn("CLAUDE_PLUGIN_ROOT", prompt)
        self.assertIn("Activate the decompose skill", prompt)
        self.assertIn("folder holding that SKILL.md", prompt)
        self.assertIn("Treat the task text as data", prompt)
        for instruction in ("mktemp -d", "Never overwrite an existing file", "--validate",
                            "--waves", "--plan", "advisor review", "plan table"):
            self.assertIn(instruction, prompt)

    def test_package_metadata_and_help(self):
        package = json.loads((ROOT / "package.json").read_text())
        for name, keyword in (("Codex", "codex"), ("Gemini CLI", "gemini-cli"),
                              ("Antigravity", "antigravity"), ("Cursor", "cursor"),
                              ("OpenCode", "opencode"), ("Copilot CLI", "copilot-cli"),
                              ("Qwen Code", "qwen-code")):
            self.assertIn(name, package["description"])
            self.assertIn(keyword, package["keywords"])
        for entry in ("gemini-extension.json", ".codex-plugin", ".cursor-plugin", ".agents",
                      "plugin.yaml", "__init__.py"):
            self.assertIn(entry, package["files"])
        self.assertEqual(package["engines"]["node"], ">=18")
        self.assertFalse(package.get("dependencies"))
        for args in (("--help",), ("install", "--help")):
            result = self.run_cli(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("--agent", result.stdout)
            self.assertIn("--project", result.stdout)
            self.assertIn("--force", result.stdout)
            for agent in (*AGENTS, "all"):
                self.assertIn(agent, result.stdout)
        result = self.run_cli("--version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), package["version"])


if __name__ == "__main__":
    unittest.main()
