// Native Antigravity PreToolUse hook (registered in .agents/hooks.json):
// 1. Held-out isolation: denies file access or shell commands naming TP-202 or PW-001
//    (`tp[-_]?202` or `pw[-_]?0`, case-insensitive), except a single plain wrapper call
//    `bash scripts/heldout_run.sh <TAG> -- <command...>` with no chaining/pipes/redirections.
// 2. Secret files: denies read/edit/write on `.env` (except `.env.example`) and `.denylist.local`.
// 3. Git safety: denies `git push` to main/master, force-push, `--no-verify`, and `git reset --hard`.
// Tests: node .agents/hooks/traceq-guard.test.mjs
import path from "node:path";

const HELDOUT = /tp[-_]?202|pw[-_]?0/i;
const WRAPPER = /^(.*\/)?scripts\/heldout_run\.sh$/;

export function checkToolCall(toolName, args = {}) {
  if (toolName === "read_file" || toolName === "edit_file" || toolName === "write_file") {
    const targetPath = String(args.Path ?? args.path ?? "");
    if (!targetPath) return null;
    if (HELDOUT.test(targetPath)) {
      return "held-out alarm: direct file access to TP-202 or PW-001 is forbidden. "
        + "Run held-out commands only via `bash scripts/heldout_run.sh <TP-202|PW-001> -- <command...>`.";
    }
    const base = path.basename(targetPath).toLowerCase();
    if (base === ".denylist.local" || base === ".env" || (base.startsWith(".env.") && base !== ".env.example")) {
      return `secret guard: direct access to ${base} is forbidden (ADR 0001).`;
    }
    return null;
  }

  if (toolName === "run_command") {
    const cmd = String(args.CommandLine ?? args.command ?? "");
    if (!cmd) return null;

    if (HELDOUT.test(cmd)) {
      const tokens = wrapperTokens(cmd);
      if (tokens) {
        const words = tokens[0] === "rtk" ? tokens.slice(tokens[1] === "proxy" ? 2 : 1) : tokens;
        if (words[0] === "bash" && WRAPPER.test(words[1] ?? "")) return null;
      }
      return "held-out alarm: the command names a held-out item (TP-202 or PW-001). "
        + "Run it as a single call of `bash scripts/heldout_run.sh <TP-202|PW-001> -- <command...>`.";
    }

    if (/\bgit\s+(commit|push)\b[^\n;|&]*--no-verify\b/i.test(cmd)) {
      return "git guard: `--no-verify` is forbidden by AGENTS.md.";
    }
    if (/\bgit\s+reset\b[^\n;|&]*--hard\b/i.test(cmd)) {
      return "git guard: `git reset --hard` requires explicit owner approval.";
    }
    if (/\bgit\s+push\b/i.test(cmd)) {
      if (/\bgit\s+push\b[^\n;|&]*(\s--force\b|\s--force-with-lease\b|\s-f\b)/i.test(cmd)) {
        return "git guard: force-pushing is forbidden by AGENTS.md.";
      }
      if (/\bgit\s+push\b[^\n;|&]*(\s|:)(main|master)(\s|$|[;|&])/i.test(cmd)) {
        return "git guard: pushing directly to main/master is forbidden by AGENTS.md.";
      }
    }
    return null;
  }

  return null;
}

// Splits a command into words, or returns null when it holds shell syntax outside quotes that
// could chain, redirect, or substitute (so it is not a single plain command).
function wrapperTokens(cmd) {
  const tokens = [];
  let word = null;
  let quote = null;
  for (let i = 0; i < cmd.length; i++) {
    const c = cmd[i];
    if (quote === "'") {
      if (c === "'") quote = null; else word += c;
      continue;
    }
    if (quote === '"') {
      if (c === "`" || (c === "$" && cmd[i + 1] === "(")) return null;
      if (c === '"') quote = null; else word += c;
      continue;
    }
    if (c === " " || c === "\t") {
      if (word !== null) tokens.push(word);
      word = null;
      continue;
    }
    if (/[|;&<>()`\n\r\\]/.test(c) || (c === "$" && cmd[i + 1] === "(")) return null;
    if (c === "'" || c === '"') quote = c;
    else word = (word ?? "") + c;
    if (word === null) word = "";
  }
  if (quote) return null;
  if (word !== null) tokens.push(word);
  return tokens;
}

if (/traceq-guard\.mjs$/.test(process.argv[1] ?? "")) {
  let input = "";
  for await (const chunk of process.stdin) input += chunk;
  let toolName = "";
  let args = {};
  try {
    const event = JSON.parse(input);
    toolName = event.toolCall?.name ?? "";
    args = event.toolCall?.args ?? {};
  } catch {
    console.log(JSON.stringify({ decision: "allow" }));
    process.exit(0);
  }
  const reason = checkToolCall(toolName, args);
  if (reason) {
    console.log(JSON.stringify({ decision: "deny", reason }));
  } else {
    console.log(JSON.stringify({ decision: "allow" }));
  }
}
