// PreToolUse hook for Bash and PowerShell (registered in .claude/settings.json, so it covers the main
// session and every subagent):
// 1. Held-out isolation: denies any command naming TP-202 or PW-001 (`tp[-_]?202` or `pw[-_]?0`),
//    except a single plain Bash call of `bash scripts/heldout_run.sh <TAG> -- <command...>`.
// 2. Denylist protection: denies reading `.denylist.local` in shell commands, while allowing
//    non-reading worktree copies (`cp`/`copy`/`Copy-Item .denylist.local <dest>`), plain text
//    (`echo`/`git commit -m`), and regex search patterns (`rg .denylist.local scripts/`).
// 3. Fail-closed on malformed JSON payloads.
// Tests: node .claude/hooks/heldout-bash.test.mjs
const HELDOUT = /tp[-_]?202|pw[-_]?0/i;
const WRAPPER = /^(.*\/)?scripts\/heldout_run\.sh$/;
const DENYLIST_LOCAL = /(?:^|[\s'"`=:\/\\<>|;&(){}\[\],])\.denylist\.local(?=$|[\s'"`|;&)<>}\],*?])/i;
const PROVIDER_PATH = /\$\{\w+:/;
const SEARCH_VALUE = new Set(["-e", "--regexp", "-f", "--file", "-g", "--glob", "--iglob", "-t", "--type", "-m", "--max-count"]);
const WRAPPED_FORBIDDEN = new Set(["bash", "sh", "zsh", "dash", "pwsh", "powershell", "cmd", "git", "gh"]);

function normalizeBin(token) {
  return String(token || "").replace(/^.*[\\/]/, "").replace(/\.exe$/i, "").toLowerCase();
}

function tokenizeSimple(seg) {
  const out = [];
  for (const m of seg.matchAll(/"(?:[^"\\]|\\.)*"|'[^']*'|[^\s"']+/g)) {
    out.push(m[0].replace(/^"(.*)"$/s, "$1").replace(/^'(.*)'$/s, "$1"));
  }
  return out;
}

function checkDenylistLocal(cmd) {
  if (!DENYLIST_LOCAL.test(cmd)) return null;
  const segs = cmd.split(/&&|\|\||[;|\n]|\$\(|`|\(|\)/).map((x) => x.trim()).filter(Boolean);
  for (const seg of segs) {
    if (!DENYLIST_LOCAL.test(seg)) continue;
    const toks = tokenizeSimple(seg);
    let idx = 0;
    while (idx < toks.length && (/^\w+=/.test(toks[idx]) || /^(rtk|proxy)$/i.test(toks[idx]))) idx++;
    const bin = normalizeBin(toks[idx]);
    if (/^(echo|printf|write-output|write-host)$/.test(bin) && !PROVIDER_PATH.test(seg)) continue;
    if (bin === "git" && (toks[idx + 1] ?? "").toLowerCase() === "commit" && !/\s(?:-[a-z]*[Ft]|--file\b|--template\b)/.test(seg)) continue;
    if (/^(cp|copy|copy-item)$/.test(bin)) {
      const nonFlags = toks.slice(idx + 1).filter((a) => !a.startsWith("-"));
      if (nonFlags.length >= 2 && DENYLIST_LOCAL.test(` ${nonFlags[0]}`)) continue;
    }
    if (/^(rg|grep|egrep|fgrep|findstr)$/.test(bin)) {
      const args = toks.slice(idx + 1);
      const targets = [];
      const pos = [];
      let hasExplicitPattern = false;
      for (let i = 0; i < args.length; i++) {
        const a = args[i];
        if (a === "--") { pos.push(...args.slice(i + 1)); break; }
        if (a === "-e" || a === "--regexp") { hasExplicitPattern = true; i++; continue; }
        if (a === "-f" || a === "--file") { hasExplicitPattern = true; if (i + 1 < args.length) targets.push(args[++i]); continue; }
        if (a.startsWith("-")) { if (SEARCH_VALUE.has(a) && i + 1 < args.length) i++; continue; }
        pos.push(a);
      }
      targets.push(...(hasExplicitPattern ? pos : pos.slice(1)));
      if (!targets.some((t) => DENYLIST_LOCAL.test(` ${t}`))) continue;
    }
    return "shell access to .denylist.local is forbidden (ADR 0001; only non-reading `cp`/`Copy-Item` into a worktree is allowed).";
  }
  return null;
}

export function check(cmd, tool = "Bash") {
  if (HELDOUT.test(cmd)) {
    if (tool !== "Bash") {
      return `the ${tool} command names a held-out item (TP-202 or PW-001). Use the Bash tool with a single `
        + "call of `bash scripts/heldout_run.sh <TP-202|PW-001> -- <command...>`, which writes the output to "
        + "heldout-out/<TAG>/ and prints only the exit code and the log path.";
    }
    const tokens = wrapperTokens(cmd);
    let inner = null;
    if (tokens) {
      const words = normalizeBin(tokens[0]) === "rtk" ? tokens.slice(tokens[1] === "proxy" ? 2 : 1) : tokens;
      if (normalizeBin(words[0]) === "bash" && WRAPPER.test(words[1] ?? "") && words[3] === "--" && words.length >= 5) {
        inner = words.slice(4);
      }
    }
    if (!inner) {
      return "the command names a held-out item (TP-202 or PW-001). Run it as a single call of "
        + "`bash scripts/heldout_run.sh <TP-202|PW-001> -- <command...>`, which writes the output to "
        + "heldout-out/<TAG>/ and prints only the exit code and the log path.";
    }
    let idx = 0;
    while (idx < inner.length && (/^\w+=/.test(inner[idx]) || /^(rtk|proxy)$/i.test(inner[idx]))) idx++;
    const innerBin = normalizeBin(inner[idx]);
    if (!innerBin || WRAPPED_FORBIDDEN.has(innerBin)) {
      return `wrapper heldout_run.sh may not execute '${inner[idx] ?? ""}' after --.`;
    }
    return checkDenylistLocal(inner.join(" "));
  }
  return checkDenylistLocal(cmd);
}

// Splits a command into words, or returns null when it holds shell syntax outside quotes that
// could chain, redirect or substitute (so it is not a single plain command).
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

if (/heldout-bash\.mjs$/i.test(process.argv[1] ?? "")) {
  let input = "";
  for await (const chunk of process.stdin) input += chunk;
  let cmd = "";
  let tool = "Bash";
  try {
    const event = JSON.parse(input);
    cmd = event.tool_input?.command ?? "";
    tool = event.tool_name ?? "Bash";
  } catch {
    console.log(JSON.stringify({ hookSpecificOutput: { hookEventName: "PreToolUse", permissionDecision: "deny",
      permissionDecisionReason: "heldout-bash: malformed hook payload (fail-closed)." } }));
    process.exit(0);
  }
  const reason = check(cmd, tool);
  if (reason) {
    console.log(JSON.stringify({ hookSpecificOutput: { hookEventName: "PreToolUse", permissionDecision: "deny",
      permissionDecisionReason: `held-out alarm: ${reason}` } }));
  }
}
