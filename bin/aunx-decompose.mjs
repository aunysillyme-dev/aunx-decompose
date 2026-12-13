#!/usr/bin/env node
// Install the Decompose skill into agent skills folders, or run its checker.
import { cpSync, lstatSync, mkdirSync, readFileSync, renameSync, rmSync } from 'node:fs';
import { homedir } from 'node:os';
import { basename, dirname, join, resolve } from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const skill = join(root, 'skills', 'decompose');
const requiredFiles = [
  'SKILL.md', 'recipes.json', 'scripts/decompose.py', 'scripts/unitmap.py',
  'examples/plan.json', 'examples/patch.json', 'references/picking.md',
];
const { version } = JSON.parse(readFileSync(join(root, 'package.json'), 'utf8'));
const agents = {
  claude: ['.claude/skills', '.claude/skills'],
  codex: ['.agents/skills', '.agents/skills'],
  gemini: ['.gemini/skills', '.gemini/skills'],
  antigravity: ['.gemini/config/skills', '.agent/skills'],
  cursor: ['.cursor/skills', '.cursor/skills'],
  opencode: ['.config/opencode/skills', '.opencode/skills'],
  copilot: ['.copilot/skills', '.github/skills'],
  qwen: ['.qwen/skills', '.qwen/skills'],
};
const validAgents = [...Object.keys(agents), 'all'].join(', ');
const help = `aunx-decompose ${version}

Usage:
  npx aunx-decompose install [--agent <name>]... [--project] [--force]
      Copy the skill to each agent's user skills folder, or project skills
      folder with --project. Agents: ${validAgents}.
      Defaults to claude (~/.claude/skills/decompose or ./.claude/skills/decompose).
      Repeat --agent to select several agents; all selects all eight.
      --force replaces an existing copy at each destination.
      Existing copies are left unchanged otherwise; other installs continue.
      Copilot user installs honor COPILOT_HOME.
  npx aunx-decompose check <args>
      Run the checker (Python 3.8+), for example: check --plan plan.json
  npx aunx-decompose --version | --help`;

function installSkill(dest, force) {
  const parent = dirname(dest);
  const staging = join(parent, '.decompose-install');
  const replacement = join(staging, 'replacement');
  const previous = join(staging, 'previous');
  mkdirSync(parent, { recursive: true });
  try {
    mkdirSync(staging);
  } catch (error) {
    if (error.code === 'EEXIST') {
      throw new Error(`Another install is active or was interrupted. Check ${staging} before retrying.`);
    }
    throw error;
  }

  let preservePrevious = false;
  let installError;
  try {
    const installed = lstatSync(dest, { throwIfNoEntry: false });
    if (installed && !force) return false;

    cpSync(skill, replacement, { recursive: true, filter: (src) => basename(src) !== '__pycache__' });
    for (const file of requiredFiles) {
      const entry = lstatSync(join(replacement, file), { throwIfNoEntry: false });
      if (!entry?.isFile() || !entry.size) {
        throw new Error(`Incomplete skill package: missing or empty ${file}`);
      }
    }
    if (installed) renameSync(dest, previous);
    try {
      renameSync(replacement, dest);
    } catch (error) {
      if (installed) {
        try {
          renameSync(previous, dest);
        } catch (restoreError) {
          preservePrevious = true;
          throw new Error(`${error.message}. Could not restore the previous copy: ${restoreError.message}. The previous copy is at ${previous}.`);
        }
      }
      throw error;
    }
    return true;
  } catch (error) {
    installError = error;
    throw error;
  } finally {
    if (!preservePrevious) {
      try {
        rmSync(staging, { recursive: true, force: true });
      } catch (error) {
        const earlier = installError ? `${installError.message}. ` : '';
        throw new Error(`${earlier}Could not clean up ${staging}: ${error.message}`);
      }
    }
  }
}

function install(args) {
  const selected = new Set();
  let project = false;
  let force = false;
  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    if (arg === '--project') {
      project = true;
    } else if (arg === '--force') {
      force = true;
    } else if (arg === '--agent') {
      const name = args[++i];
      if (name !== 'all' && !Object.hasOwn(agents, name)) {
        console.error(`Unknown agent: ${name ?? '(missing)'}. Valid agents: ${validAgents}`);
        process.exitCode = 2;
        return;
      }
      for (const agent of name === 'all' ? Object.keys(agents) : [name]) {
        selected.add(agent);
      }
    } else {
      console.error(`Unknown install option: ${arg}\n\n${help}`);
      process.exitCode = 2;
      return;
    }
  }
  if (!selected.size) selected.add('claude');
  for (const agent of selected) {
    const skillsDir = !project && agent === 'copilot' && process.env.COPILOT_HOME
      ? resolve(process.env.COPILOT_HOME, 'skills')
      : join(project ? process.cwd() : homedir(), agents[agent][project ? 1 : 0]);
    const dest = join(skillsDir, 'decompose');
    try {
      if (installSkill(dest, force)) {
        console.log(`Installed Decompose ${version} to ${dest}`);
      } else {
        console.error(`${dest} already exists. Rerun with --force to replace it.`);
        process.exitCode = 1;
      }
    } catch (error) {
      console.error(`Could not install to ${dest}: ${error.message}`);
      process.exitCode = 1;
    }
  }
}

const [cmd, ...rest] = process.argv.slice(2);

if (!cmd || cmd === '--help' || cmd === '-h') {
  console.log(help);
} else if (cmd === '--version' || cmd === '-v') {
  console.log(version);
} else if (cmd === 'install') {
  if (rest.includes('--help') || rest.includes('-h')) {
    console.log(help);
  } else {
    install(rest);
  }
} else if (cmd === 'check') {
  const python = process.platform === 'win32' ? 'python' : 'python3';
  const run = spawnSync(python, [join(skill, 'scripts', 'decompose.py'), ...rest], { stdio: 'inherit' });
  if (run.error) {
    console.error(`Could not run ${python}: ${run.error.message}`);
    process.exitCode = 1;
  } else {
    process.exitCode = run.status ?? 1;
  }
} else {
  console.error(`Unknown command: ${cmd}\n\n${help}`);
  process.exitCode = 2;
}
