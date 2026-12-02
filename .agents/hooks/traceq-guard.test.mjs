// Tests for traceq-guard.mjs. Usage: node .agents/hooks/traceq-guard.test.mjs
// Dummy paths and commands only: nothing here opens a real held-out or secret file.
import { execFileSync, spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { checkToolCall } from "./traceq-guard.mjs";

const W = "bash scripts/heldout_run.sh";

// Throwaway repos for branch-aware push tests (feature branch vs main)
const featRepo = mkdtempSync(join(tmpdir(), "tq-guard-feat-"));
const g = (dir, ...a) => execFileSync("git", ["-C", dir, ...a], { stdio: "ignore" });
g(featRepo, "init", "-q", "-b", "main");
writeFileSync(join(featRepo, "f"), "x");
g(featRepo, "add", "f");
g(featRepo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init");
g(featRepo, "checkout", "-qb", "feat/x");

const mainRepo = mkdtempSync(join(tmpdir(), "tq-guard-main-"));
g(mainRepo, "init", "-q", "-b", "main");

const cases = [
  // [toolName, args, cwd, expectDeny]
  // Normal dev files and commands pass.
  ["read_file", { Path: "/repo/AGENTS.md" }, featRepo, false],
  ["read_file", { Path: "/repo/world/tp201.yaml" }, featRepo, false],
  ["read_file", { Path: "/repo/.env.example" }, featRepo, false],
  ["read_file", { Path: "/repo/.env.sample" }, featRepo, false],
  ["read_file", { Path: "/repo/.env.template" }, featRepo, false],
  ["read_file", { Path: "/repo/.env.dist" }, featRepo, false],
  ["run_command", { CommandLine: "git status --short" }, featRepo, false],
  ["run_command", { CommandLine: "git push -u origin chore/protocol-and-agy-hooks" }, featRepo, false],
  ["run_command", { CommandLine: "rtk git push -u origin feat/x" }, featRepo, false],
  ["run_command", { CommandLine: "git push" }, featRepo, false],
  ["run_command", { CommandLine: "git push origin HEAD" }, featRepo, false],
  ["run_command", { CommandLine: "git push --tags" }, mainRepo, false],
  ["run_command", { CommandLine: "uv run traceq run --equipment TP-201" }, featRepo, false],
  ["run_command", { CommandLine: "echo tp2010" }, featRepo, false],
  ["run_command", { CommandLine: `${W} PW-001 -- uv run traceq run --equipment PW-001` }, featRepo, false],
  ["run_command", { CommandLine: `${W} TP-202 -- uv run python -m traceq_eval score --equipment TP-202` }, featRepo, false],
  ["run_command", { CommandLine: `rtk ${W} PW-001 -- uv run traceq run --equipment PW-001` }, featRepo, false],
  ["run_command", { CommandLine: `bash ./scripts/heldout_run.sh PW-001 -- echo 'a | b; c > d'` }, featRepo, false],

  // False-positive protections (text/search/worktree copy pass).
  ["run_command", { CommandLine: "echo 'never run git reset --hard or --no-verify'" }, featRepo, false],
  ["run_command", { CommandLine: "git commit -m 'docs: forbid git commit --no-verify and .env'" }, featRepo, false],
  ["run_command", { CommandLine: "git commit -m '-n'" }, featRepo, false],
  ["run_command", { CommandLine: "git commit -m '-F'" }, featRepo, false],
  ["run_command", { CommandLine: "git commit -m push" }, featRepo, false],
  ["run_command", { CommandLine: "rg 'git push --force' .agents/" }, featRepo, false],
  ["run_command", { CommandLine: "rg '.env' .agents/" }, featRepo, false],
  ["run_command", { CommandLine: "rg '.denylist.local' scripts/" }, featRepo, false],
  ["run_command", { CommandLine: "cp .env.example .env" }, featRepo, false],
  ["run_command", { CommandLine: "cp .denylist.local ../wt/.denylist.local" }, featRepo, false],
  ["run_command", { CommandLine: "Copy-Item E:\\traceq\\.denylist.local E:\\traceq-wt\\.denylist.local" }, featRepo, false],
  ["run_command", { CommandLine: "git reset --soft HEAD~1" }, featRepo, false],

  // Held-out files and non-wrapper commands are denied.
  ["read_file", { Path: "/repo/world/tp202.yaml" }, featRepo, true],
  ["read_file", { Path: "/repo/answer_key/PW-001/requirements.yaml" }, featRepo, true],
  ["edit_file", { Path: "/repo/world/pw001.yaml" }, featRepo, true],
  ["write_file", { Path: "/repo/baselines/TP-202.json" }, featRepo, true],
  ["run_command", { CommandLine: "Get-Content data/TP-202/x.md" }, featRepo, true],
  ["run_command", { CommandLine: "grep -r pw_001 src" }, featRepo, true],
  ["run_command", { CommandLine: `${W} PW-001 -- echo x | cat` }, featRepo, true],
  ["run_command", { CommandLine: `${W} PW-001 -- echo x; cat y` }, featRepo, true],
  ["run_command", { CommandLine: `${W} PW-001 -- echo $(cat y)` }, featRepo, true],
  ["run_command", { CommandLine: `sh scripts/heldout_run.sh PW-001 -- echo x` }, featRepo, true],
  ["run_command", { CommandLine: `${W} TP-202 -- git push --force origin main` }, featRepo, true],
  ["run_command", { CommandLine: `${W} TP-202 -- git push origin main` }, featRepo, true],
  ["run_command", { CommandLine: `${W} TP-202 -- cat .env` }, featRepo, true],
  ["run_command", { CommandLine: `${W} TP-202 -- cat .denylist.local` }, featRepo, true],
  ["run_command", { CommandLine: `${W} TP-202 -- gh repo delete owner/repo --yes` }, featRepo, true],
  ["run_command", { CommandLine: `${W} TP-202 -- bash -c 'git push --force origin main'` }, featRepo, true],
  ["run_command", { CommandLine: `${W} TP-202` }, featRepo, true],

  // Secret files & shell secret reads are denied.
  ["read_file", { Path: "/repo/.env" }, featRepo, true],
  ["read_file", { Path: "/repo/.env.local" }, featRepo, true],
  ["edit_file", { Path: "/repo/.denylist.local" }, featRepo, true],
  ["write_file", { Path: "/repo/.env.production" }, featRepo, true],
  ["read_file", { Path: "C:/Users/u/.ssh/id_rsa" }, featRepo, true],
  ["run_command", { CommandLine: "Get-Content .env" }, featRepo, true],
  ["run_command", { CommandLine: "cat .env.local" }, featRepo, true],
  ["run_command", { CommandLine: "cat .denylist.local" }, featRepo, true],
  ["run_command", { CommandLine: "Get-Content .denylist.local" }, featRepo, true],
  ["run_command", { CommandLine: "cat ~/.ssh/id_rsa" }, featRepo, true],
  ["run_command", { CommandLine: "rg SECRET .env" }, featRepo, true],
  ["run_command", { CommandLine: "grep foo .denylist.local" }, featRepo, true],
  ["run_command", { CommandLine: "Write-Output ${E:\\traceq\\.env}" }, featRepo, true],

  // Dangerous git commands (including Windows .exe, rtk, flags, bare push) are denied.
  ["run_command", { CommandLine: "git push origin main" }, featRepo, true],
  ["run_command", { CommandLine: "rtk git push origin main" }, featRepo, true],
  ["run_command", { CommandLine: "git.exe push origin main" }, featRepo, true],
  ["run_command", { CommandLine: "git push origin HEAD:main" }, featRepo, true],
  ["run_command", { CommandLine: "git push origin refs/heads/main" }, featRepo, true],
  ["run_command", { CommandLine: "git push origin master" }, featRepo, true],
  ["run_command", { CommandLine: "git push origin +feat/x" }, featRepo, true],
  ["run_command", { CommandLine: "git push --force origin feat/x" }, featRepo, true],
  ["run_command", { CommandLine: "git push --force-with-lease origin feat/x" }, featRepo, true],
  ["run_command", { CommandLine: "git push -f origin feat/x" }, featRepo, true],
  ["run_command", { CommandLine: "git push --mirror origin" }, featRepo, true],
  ["run_command", { CommandLine: "git push --all origin" }, featRepo, true],
  ["run_command", { CommandLine: "git push" }, mainRepo, true],
  ["run_command", { CommandLine: "git push origin HEAD" }, mainRepo, true],
  ["run_command", { CommandLine: `git -C ${mainRepo} push` }, featRepo, true],
  ["run_command", { CommandLine: "git commit --no-verify -m 'skip'" }, featRepo, true],
  ["run_command", { CommandLine: "git commit -n -m 'skip'" }, featRepo, true],
  ["run_command", { CommandLine: "git commit -m 'skip' -n" }, featRepo, true],
  ["run_command", { CommandLine: "git commit -anm 'skip'" }, featRepo, true],
  ["run_command", { CommandLine: "git -c core.hooksPath=/dev/null commit -m 'skip'" }, featRepo, true],
  ["run_command", { CommandLine: "git reset --hard HEAD~1" }, featRepo, true],
  ["run_command", { CommandLine: "git.exe reset --hard" }, featRepo, true],

  // Destructive GitHub CLI mutations are denied; read-only allowed.
  ["run_command", { CommandLine: "gh repo delete owner/repo --yes" }, featRepo, true],
  ["run_command", { CommandLine: "gh.exe secret set DENYLIST" }, featRepo, true],
  ["run_command", { CommandLine: "gh api -X DELETE repos/o/r/git/refs/heads/x" }, featRepo, true],
  ["run_command", { CommandLine: "gh api -X PUT repos/o/r/pulls/1/merge" }, featRepo, true],
  ["run_command", { CommandLine: "gh api graphql -f query='mutation { x }'" }, featRepo, true],
  ["run_command", { CommandLine: "gh pr merge 1 --squash && echo ok" }, featRepo, true],
  ["run_command", { CommandLine: "gh pr view 1" }, featRepo, false],
];

const hookFile = fileURLToPath(new URL("./traceq-guard.mjs", import.meta.url));
function viaStdin(rawInput) {
  const out = spawnSync(process.execPath, [hookFile], { input: rawInput, encoding: "utf8" }).stdout;
  return JSON.parse(out);
}

let fail = 0;
let total = 0;
try {
  for (const [toolName, args, cwd, expectDeny] of cases) {
    const reason = checkToolCall(toolName, args, cwd);
    const ok = Boolean(reason) === expectDeny;
    total++;
    if (!ok) fail++;
    console.log(`${ok ? "ok  " : "FAIL"} ${expectDeny ? "deny" : "pass"}  ${toolName}  ${JSON.stringify(args)}${!ok && reason ? ` -> ${reason}` : ""}`);
  }

  for (const [toolName, args, expectDecision] of [
    ["read_file", { Path: "/repo/AGENTS.md" }, "allow"],
    ["read_file", { Path: "/repo/world/tp202.yaml" }, "deny"],
    ["run_command", { CommandLine: `${W} PW-001 -- echo x` }, "allow"],
    ["run_command", { CommandLine: "git push origin main" }, "deny"],
  ]) {
    const res = viaStdin(JSON.stringify({ hookEventName: "PreToolUse", cwd: featRepo, toolCall: { id: "t1", name: toolName, args } }));
    const ok = res.decision === expectDecision;
    total++;
    if (!ok) fail++;
    console.log(`${ok ? "ok  " : "FAIL"} ${expectDecision}  ${toolName} (stdin)  ${JSON.stringify(args)}`);
  }

  // Fail-closed on malformed JSON stdin
  const malformed = viaStdin("not-valid-json");
  const okMalformed = malformed.decision === "deny";
  total++;
  if (!okMalformed) fail++;
  console.log(`${okMalformed ? "ok  " : "FAIL"} deny  malformed-json (fail-closed)`);

  console.log(`\n${total - fail}/${total} passed`);
} finally {
  rmSync(featRepo, { recursive: true, force: true });
  rmSync(mainRepo, { recursive: true, force: true });
}
process.exit(fail ? 1 : 0);
