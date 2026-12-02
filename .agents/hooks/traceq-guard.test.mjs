// Tests for traceq-guard.mjs. Usage: node .agents/hooks/traceq-guard.test.mjs
// Dummy paths and commands only: nothing here opens a real held-out or secret file.
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { checkToolCall } from "./traceq-guard.mjs";

const W = "bash scripts/heldout_run.sh";
const cases = [
  // [toolName, args, expectDeny]
  // Normal dev files and commands pass.
  ["read_file", { Path: "/repo/AGENTS.md" }, false],
  ["read_file", { Path: "/repo/world/tp201.yaml" }, false],
  ["read_file", { Path: "/repo/.env.example" }, false],
  ["run_command", { CommandLine: "git status --short" }, false],
  ["run_command", { CommandLine: "git push -u origin chore/protocol-and-agy-hooks" }, false],
  ["run_command", { CommandLine: "uv run traceq run --equipment TP-201" }, false],
  ["run_command", { CommandLine: "echo tp2010" }, false],
  ["run_command", { CommandLine: `${W} PW-001 -- uv run traceq run --equipment PW-001` }, false],
  ["run_command", { CommandLine: `${W} TP-202 -- uv run python -m traceq_eval score --equipment TP-202` }, false],
  ["run_command", { CommandLine: `bash ./scripts/heldout_run.sh PW-001 -- echo 'a | b; c > d'` }, false],

  // Held-out files and non-wrapper commands are denied.
  ["read_file", { Path: "/repo/world/tp202.yaml" }, true],
  ["read_file", { Path: "/repo/answer_key/PW-001/requirements.yaml" }, true],
  ["edit_file", { Path: "/repo/world/pw001.yaml" }, true],
  ["write_file", { Path: "/repo/baselines/TP-202.json" }, true],
  ["run_command", { CommandLine: "Get-Content data/TP-202/x.md" }, true],
  ["run_command", { CommandLine: "grep -r pw_001 src" }, true],
  ["run_command", { CommandLine: `${W} PW-001 -- echo x | cat` }, true],
  ["run_command", { CommandLine: `${W} PW-001 -- echo x; cat y` }, true],
  ["run_command", { CommandLine: `${W} PW-001 -- echo $(cat y)` }, true],
  ["run_command", { CommandLine: `sh scripts/heldout_run.sh PW-001 -- echo x` }, true],

  // Secret files are denied.
  ["read_file", { Path: "/repo/.env" }, true],
  ["read_file", { Path: "/repo/.env.local" }, true],
  ["edit_file", { Path: "/repo/.denylist.local" }, true],
  ["write_file", { Path: "/repo/.env.production" }, true],

  // Dangerous git commands are denied.
  ["run_command", { CommandLine: "git push origin main" }, true],
  ["run_command", { CommandLine: "git push origin HEAD:main" }, true],
  ["run_command", { CommandLine: "git push origin master" }, true],
  ["run_command", { CommandLine: "git push --force origin feat/x" }, true],
  ["run_command", { CommandLine: "git push -f origin feat/x" }, true],
  ["run_command", { CommandLine: "git commit --no-verify -m 'skip'" }, true],
  ["run_command", { CommandLine: "git reset --hard HEAD~1" }, true],
];

function viaStdin(toolName, args) {
  const event = JSON.stringify({ hookEventName: "PreToolUse", toolCall: { id: "t1", name: toolName, args } });
  const out = spawnSync(process.execPath, [fileURLToPath(new URL("./traceq-guard.mjs", import.meta.url))],
    { input: event, encoding: "utf8" }).stdout;
  return JSON.parse(out);
}

let fail = 0;
let total = 0;
for (const [toolName, args, expectDeny] of cases) {
  const reason = checkToolCall(toolName, args);
  const ok = Boolean(reason) === expectDeny;
  total++;
  if (!ok) fail++;
  console.log(`${ok ? "ok  " : "FAIL"} ${expectDeny ? "deny" : "pass"}  ${toolName}  ${JSON.stringify(args)}`);
}

for (const [toolName, args, expectDecision] of [
  ["read_file", { Path: "/repo/AGENTS.md" }, "allow"],
  ["read_file", { Path: "/repo/world/tp202.yaml" }, "deny"],
  ["run_command", { CommandLine: `${W} PW-001 -- echo x` }, "allow"],
  ["run_command", { CommandLine: "git push origin main" }, "deny"],
]) {
  const res = viaStdin(toolName, args);
  const ok = res.decision === expectDecision;
  total++;
  if (!ok) fail++;
  console.log(`${ok ? "ok  " : "FAIL"} ${expectDecision}  ${toolName} (stdin)  ${JSON.stringify(args)}`);
}

console.log(`\n${total - fail}/${total} passed`);
process.exit(fail ? 1 : 0);
