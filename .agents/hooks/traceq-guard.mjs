// Native Antigravity PreToolUse hook (registered in .agents/hooks.json):
// 1. Held-out isolation: denies file access or shell commands naming TP-202 or PW-001
//    (`tp[-_]?202` or `pw[-_]?0`, case-insensitive), except a single plain wrapper call
//    `bash scripts/heldout_run.sh <TAG> -- <command...>` with no chaining/pipes/redirections.
// 2. Secret files & credential stores: denies read/edit/write AND shell access to `.env*`
//    (except `.env.{example,sample,template,dist}`), `.denylist.local` (except worktree `cp`/`Copy-Item`),
//    and common credential stores (`~/.ssh`, `~/.aws`, `~/.npmrc`, etc.).
// 3. Git & GitHub CLI safety: denies `git push` to main/master (including bare push, HEAD, -C, +refspec),
//    force-push/--mirror/--all, `git commit -n/--no-verify`, `-c core.hooksPath=...`, `git reset --hard`,
//    destructive `gh repo`/`gh secret`/`gh api` mutations, and code PR merges into default branch.
// 4. Fail-closed on malformed JSON hook payloads.
// Tests: node .agents/hooks/traceq-guard.test.mjs
import { execFileSync } from "node:child_process";
import path from "node:path";

const HELDOUT = /tp[-_]?202|pw[-_]?0/i;
const WRAPPER = /^(.*\/)?scripts\/heldout_run\.sh$/;
const OPS = new Set(["&&", "||", ";", "|", "&", "\n"]);
const ALLOWED_ENV_SUFFIX = /^(example|sample|template|dist)$/i;
const ENV_SHELL_RE = /(?:^|[\s'"`=:\/\\<>|;&(){}\[\],])\.env(?:\.([\w.*?-]+))?(?=$|[\s'"`|;&)<>}\],*?])/gi;
const ENV_TEMPLATE_RE = /(?:^|[\s'"\/\\])\.env\.(example|sample|template|dist)(?=$|[\s'"])/i;
const DENYLIST_LOCAL_RE = /(?:^|[\s'"`=:\/\\<>|;&(){}\[\],])\.denylist\.local(?=$|[\s'"`|;&)<>}\],*?])/i;
const CRED_RE = /(?:^|[\s'"`=:\/\\<>|;&(){}\[\],])(?:\.(?:ssh|aws|azure|railway)(?=$|[\/\\\s'"`|;&)<>}\],*?])|\.codex[\/\\]auth\.json|\.npmrc|\.docker[\/\\]config\.json|\.credentials\.json|(?:GitHub CLI|gh)[\/\\]hosts\.yml)/i;
const PROVIDER_PATH_RE = /\$\{\w+:/;
const PROTECTED = /^(refs\/heads\/)?(main|master)$/;
const NESTED_SHELLS = new Set(["bash", "sh", "zsh", "dash", "pwsh", "powershell", "cmd"]);

const GIT_GLOBAL_VALUE = new Set(["-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env"]);
const GIT_PUSH_VALUE = new Set(["--repo", "-o", "--push-option", "--receive-pack", "--exec", "--recurse-submodules"]);
const GIT_COMMIT_VALUE = new Set([
  "-m", "--message", "-F", "--file", "-c", "--reedit-message", "-C", "--reuse-message",
  "--fixup", "--squash", "--author", "--date", "-t", "--template", "-S", "--gpg-sign",
  "--trailer", "--cleanup", "--pathspec-from-file",
]);
const GH_MERGE_VALUE = new Set([
  "-R", "--repo", "-b", "--body", "-F", "--body-file", "-t", "--subject",
  "--match-head-commit", "-A", "--author-email",
]);
const SEARCH_VALUE = new Set([
  "-e", "--regexp", "-f", "--file", "-g", "--glob", "--iglob", "-t", "--type", "-T", "--type-not",
  "-m", "--max-count", "-A", "--after-context", "-B", "--before-context", "-C", "--context",
  "--max-depth", "--encoding", "--color", "--sort", "--sortr", "--pre", "--pre-glob",
]);

function tokenize(cmd) {
  const re = /\$\(|&&|\|\||[;|&\n()`]|"(?:[^"\\]|\\.)*"|'[^']*'|[^\s;|&()`"']+(?:"(?:[^"\\]|\\.)*"|'[^']*'|[^\s;|&()`"']+)*/g;
  const out = [];
  for (const m of cmd.matchAll(re)) {
    const t = m[0];
    if (t === "$(" || t === "(" || t === ")" || t === "`") out.push(";");
    else if (OPS.has(t)) out.push(t);
    else out.push(t.replace(/^"(.*)"$/s, "$1").replace(/^'(.*)'$/s, "$1").replace(/"|'/g, ""));
  }
  return out;
}

function segments(cmd) {
  const segs = [[]];
  for (const t of tokenize(cmd)) {
    if (OPS.has(t)) segs.push([]);
    else segs.at(-1).push(t);
  }
  return segs.filter((s) => s.length);
}

function normalizeBin(token) {
  return String(token || "").replace(/^.*[\\/]/, "").replace(/\.exe$/i, "").toLowerCase();
}

function stripLeading(seg) {
  let i = 0;
  while (i < seg.length) {
    const t = seg[i];
    const b = normalizeBin(t);
    if (/^\w+=/.test(t) || b === "rtk" || t === "proxy") i++;
    else break;
  }
  return seg.slice(i);
}

function positionals(args, valueFlags) {
  const pos = [];
  const flags = [];
  const values = [];
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (a === "--") {
      pos.push(...args.slice(i + 1));
      break;
    }
    if (a.startsWith("-") && a !== "-") {
      const eq = a.indexOf("=");
      if (eq > 0 && valueFlags.has(a.slice(0, eq))) {
        const flag = a.slice(0, eq);
        flags.push(flag);
        values.push({ flag, value: a.slice(eq + 1) });
      } else {
        flags.push(a);
        if (valueFlags.has(a) && i + 1 < args.length) {
          values.push({ flag: a, value: args[++i] });
        }
      }
    } else {
      pos.push(a);
    }
  }
  return { pos, flags, values };
}

function parseGitCommand(args) {
  let i = 0;
  let dirOverride = null;
  let changedDir = false;
  while (i < args.length) {
    const a = args[i];
    if (!a.startsWith("-")) break;
    if (GIT_GLOBAL_VALUE.has(a) && i + 1 < args.length) {
      const val = args[++i];
      if (a === "-C") {
        dirOverride = val;
        changedDir = true;
      }
      if ((a === "-c" || a === "--config-env") && /^core\.hookspath\s*=/i.test(val)) {
        return { error: `git guard: ${a} ${val} (overriding core.hooksPath) is forbidden.` };
      }
    } else if (/^(--config-env|-c)=?core\.hookspath=/i.test(a)) {
      return { error: `git guard: ${a} (overriding core.hooksPath) is forbidden.` };
    } else if (a.startsWith("-C") && a.length > 2) {
      dirOverride = a.slice(2);
      changedDir = true;
    }
    i++;
  }
  return { sub: (args[i] ?? "").toLowerCase(), subArgs: args.slice(i + 1), dirOverride, changedDir, error: null };
}

function currentBranch(dir) {
  try {
    return execFileSync("git", ["-C", dir, "symbolic-ref", "--short", "HEAD"], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    }).trim();
  } catch {
    return "";
  }
}

function checkPush(subArgs, dir, changedDir) {
  const { pos, flags } = positionals(subArgs, GIT_PUSH_VALUE);
  if (flags.includes("--no-verify")) return "git guard: `git push --no-verify` is forbidden by AGENTS.md.";
  const bad = flags.find((f) => /^(-f|--force.*|--mirror|--all|--prune|-[a-z]*f[a-z]*)$/.test(f) && f !== "--follow-tags");
  if (bad) return `git guard: \`git push ${bad}\` is forbidden by AGENTS.md.`;
  const del = flags.includes("--delete") || flags.includes("-d");
  const refspecs = pos.slice(1);
  if (refspecs.length === 0) {
    if (flags.includes("--tags")) return null;
    if (changedDir) return "git guard: name the branch explicitly (bare git push after cd/-C cannot be verified).";
    const b = currentBranch(dir);
    if (!b || b === "HEAD" || PROTECTED.test(b)) {
      return `git guard: bare git push on '${b || "unknown"}' is forbidden; push a feature branch by name.`;
    }
    return null;
  }
  for (const spec of refspecs) {
    if (spec.startsWith("+")) return `git guard: force refspec '${spec}' is forbidden by AGENTS.md.`;
    const [src, dst] = spec.includes(":") ? spec.split(":", 2) : [spec, spec];
    let target = dst;
    if (target === "HEAD" || (!spec.includes(":") && src === "HEAD")) {
      if (changedDir) return "git guard: name the branch explicitly (HEAD after cd/-C cannot be verified).";
      target = currentBranch(dir);
      if (!target) return "git guard: push of HEAD on an unknown branch is forbidden; name the branch.";
    }
    if (PROTECTED.test(target) || (del && PROTECTED.test(src))) {
      return `git guard: pushing directly to ${target || src} is forbidden by AGENTS.md.`;
    }
  }
  return null;
}

function checkCommit(subArgs) {
  const { flags } = positionals(subArgs, GIT_COMMIT_VALUE);
  const bad = flags.find((f) => /^(--no-verify|-n|-[a-zA-Z]*n[a-zA-Z]*)$/.test(f));
  if (bad) return `git guard: \`git commit ${bad}\` (--no-verify) is forbidden by AGENTS.md.`;
  return null;
}

function checkReset(subArgs) {
  if (subArgs.includes("--hard")) return "git guard: `git reset --hard` requires explicit owner approval.";
  return null;
}

function ghExec(args, dir) {
  return execFileSync("gh", args, { encoding: "utf8", cwd: dir, stdio: ["ignore", "pipe", "ignore"] }).trim();
}

function checkMerge(args, ctx) {
  if (ctx.compound) return "gh guard: run `gh pr merge` as a single plain command.";
  const { pos, values } = positionals(args, GH_MERGE_VALUE);
  const ref = pos[0];
  if (!ref) return "gh guard: pass the PR number explicitly.";
  const repoVal = values.find((v) => v.flag === "-R" || v.flag === "--repo")?.value;
  const repo = repoVal ? ["--repo", repoVal] : [];
  let head, base, def;
  try {
    [head, base] = ghExec(
      ["pr", "view", ref, ...repo, "--json", "headRefName,baseRefName", "-q", '.headRefName + " " + .baseRefName'],
      ctx.cwd,
    ).split(" ");
    const repoArg = repoVal ? [repoVal] : [];
    def = ghExec(["repo", "view", ...repoArg, "--json", "defaultBranchRef", "-q", ".defaultBranchRef.name"], ctx.cwd);
  } catch {
    return "gh guard: could not verify PR via gh (run with BypassSandbox: true or ask owner to merge).";
  }
  if (/^(docs|chore)\//.test(head)) return null;
  if (base && def && base !== def) return null;
  return `gh guard: ${head} -> ${base} is a code PR into ${def}; only the owner merges code PRs to ${def}.`;
}

const API_SENSITIVE = /(^|\/)(protection|rulesets?|collaborators|keys|hooks|secrets|variables|environments|merge|transfer|invitations|pages|actions\/permissions|rename|topics|vulnerability-alerts|automated-security-fixes)(\/|$)/;

function checkApi(args) {
  const { pos, flags, values } = positionals(
    args,
    new Set([
      "-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field",
      "--input", "-q", "--jq", "-t", "--template", "--hostname", "--cache", "-p", "--preview",
    ]),
  );
  const methodVal = values.find((v) => v.flag === "-X" || v.flag === "--method")?.value;
  const hasBody = flags.some((f) => ["-f", "--raw-field", "-F", "--field", "--input"].includes(f));
  const method = (methodVal || (hasBody ? "POST" : "GET")).toUpperCase();
  const endpoint = (pos[0] ?? "").replace(/^\//, "");
  if (endpoint === "graphql") {
    const body = values.map((v) => v.value).join(" ");
    return /\bmutation\b/.test(body) ? "gh guard: GraphQL mutations through `gh api` are forbidden." : null;
  }
  if (method === "GET") return null;
  if (method === "DELETE") return "gh guard: DELETE through `gh api` is forbidden.";
  if (/^repos\/[^/]+\/[^/]+\/?$/.test(endpoint) || /^(orgs|user)\b/.test(endpoint)) {
    return `gh guard: ${method} ${endpoint} changes repo or account settings.`;
  }
  if (API_SENSITIVE.test(endpoint)) return `gh guard: ${method} ${endpoint} touches a protected setting.`;
  return null;
}

function checkSecretString(text) {
  const cred = text.match(CRED_RE);
  if (cred) return `secret guard: command references credential store (${cred[0].trim()}).`;
  if (DENYLIST_LOCAL_RE.test(text)) {
    return "secret guard: shell access to .denylist.local is forbidden (only non-reading `cp`/`Copy-Item` into a worktree is allowed).";
  }
  for (const m of text.matchAll(ENV_SHELL_RE)) {
    if (m[1] && ALLOWED_ENV_SUFFIX.test(m[1])) continue;
    return `secret guard: command references secret .env file (${m[0].trim()}) (ADR 0001).`;
  }
  return null;
}

function checkSearchTargets(args) {
  const targets = [];
  const pos = [];
  let hasExplicitPattern = false;
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (a === "--") {
      pos.push(...args.slice(i + 1));
      break;
    }
    if (a === "-e" || a === "--regexp") {
      hasExplicitPattern = true;
      i++;
      continue;
    }
    if (a === "-f" || a === "--file") {
      hasExplicitPattern = true;
      if (i + 1 < args.length) targets.push(args[++i]);
      continue;
    }
    if (a.startsWith("-")) {
      if (SEARCH_VALUE.has(a) && i + 1 < args.length) i++;
      continue;
    }
    pos.push(a);
  }
  targets.push(...(hasExplicitPattern ? pos : pos.slice(1)));
  for (const t of targets) {
    const hit = checkSecretString(` ${t}`);
    if (hit) return hit;
  }
  return null;
}

function checkSecretInSegment(rawSeg, seg) {
  const bin = normalizeBin(seg[0]);
  if (/^(echo|printf|write-output|write-host)$/.test(bin) && !PROVIDER_PATH_RE.test(rawSeg)) {
    return null;
  }
  // Allow non-reading file copy of `.env.<template>` -> `.env` and `.denylist.local` into a new worktree
  if (/^(cp|copy|copy-item)$/.test(bin)) {
    const nonFlags = seg.slice(1).filter((a) => !a.startsWith("-"));
    const src = nonFlags[0] ?? "";
    const dst = nonFlags[1] ?? "";
    if (ENV_TEMPLATE_RE.test(` ${src}`)) return null;
    if (DENYLIST_LOCAL_RE.test(` ${src}`) && dst && !CRED_RE.test(` ${dst}`)) return null;
  }
  if (bin === "git") {
    const parsed = parseGitCommand(seg.slice(1));
    if (parsed.sub === "commit") {
      const { flags } = positionals(parsed.subArgs, GIT_COMMIT_VALUE);
      const readsFile = flags.some((f) => /^(--file|--template|-[a-zA-Z]*[Ft][a-zA-Z]*)$/.test(f));
      if (!readsFile) return null;
    }
    if (parsed.sub === "grep") {
      return checkSearchTargets(parsed.subArgs);
    }
  }
  if (/^(rg|grep|egrep|fgrep|findstr)$/.test(bin)) {
    return checkSearchTargets(seg.slice(1));
  }
  return checkSecretString(rawSeg);
}

export function checkToolCall(toolName, args = {}, cwd = process.cwd()) {
  if (toolName === "read_file" || toolName === "edit_file" || toolName === "write_file") {
    const targetPath = String(args.Path ?? args.path ?? args.AbsolutePath ?? args.TargetFile ?? "");
    if (!targetPath) return null;
    if (HELDOUT.test(targetPath)) {
      return "held-out alarm: direct file access to TP-202 or PW-001 is forbidden. "
        + "Run held-out commands only via `bash scripts/heldout_run.sh <TP-202|PW-001> -- <command...>`.";
    }
    const cred = (` ${targetPath}`).match(CRED_RE);
    if (cred) return `secret guard: direct access to credential store (${cred[0].trim()}) is forbidden.`;
    const base = path.basename(targetPath).toLowerCase();
    if (base === ".denylist.local") {
      return `secret guard: direct access to ${base} is forbidden (ADR 0001).`;
    }
    if (base === ".env" || base.startsWith(".env.")) {
      const suffix = base.startsWith(".env.") ? base.slice(5) : "";
      if (!suffix || !ALLOWED_ENV_SUFFIX.test(suffix)) {
        return `secret guard: direct access to ${base} is forbidden (ADR 0001).`;
      }
    }
    return null;
  }

  if (toolName === "run_command") {
    const cmd = String(args.CommandLine ?? args.command ?? "");
    if (!cmd) return null;

    let wrappedInner = null;
    if (HELDOUT.test(cmd)) {
      const tokens = wrapperTokens(cmd);
      if (tokens) {
        const words = normalizeBin(tokens[0]) === "rtk" ? tokens.slice(tokens[1] === "proxy" ? 2 : 1) : tokens;
        if (normalizeBin(words[0]) === "bash" && WRAPPER.test(words[1] ?? "") && words[3] === "--" && words.length >= 5) {
          wrappedInner = stripLeading(words.slice(4));
        }
      }
      if (!wrappedInner || wrappedInner.length === 0) {
        return "held-out alarm: the command names a held-out item (TP-202 or PW-001). "
          + "Run it as a single call of `bash scripts/heldout_run.sh <TP-202|PW-001> -- <command...>`.";
      }
      if (NESTED_SHELLS.has(normalizeBin(wrappedInner[0]))) {
        return `held-out alarm: nested shell '${wrappedInner[0]}' inside heldout_run.sh is forbidden; pass the command directly after --.`;
      }
    }

    const rawSegs = wrappedInner
      ? [wrappedInner.join(" ")]
      : cmd.split(/&&|\|\||[;|\n]|\$\(|`|\(|\)/).map((x) => x.trim()).filter(Boolean);
    const segs = wrappedInner ? [wrappedInner] : segments(cmd).map(stripLeading).filter((s) => s.length);
    const ctx = { cwd, changedDir: false, compound: segs.length > 1 || /\$\(|`/.test(cmd) };

    for (let idx = 0; idx < segs.length; idx++) {
      const seg = segs[idx];
      const rawSeg = rawSegs[idx] ?? seg.join(" ");
      const secretErr = checkSecretInSegment(rawSeg, seg);
      if (secretErr) return secretErr;
    }
    if (rawSegs.length !== segs.length) {
      for (const rawSeg of rawSegs) {
        const subSegs = segments(rawSeg).map(stripLeading).filter((s) => s.length);
        if (subSegs.length === 1) {
          const secretErr = checkSecretInSegment(rawSeg, subSegs[0]);
          if (secretErr) return secretErr;
        }
      }
    }

    for (const s of segs) {
      const bin = normalizeBin(s[0]);
      if (/^(cd|set-location|pushd|sl)$/.test(bin)) ctx.changedDir = true;
      if (bin === "git") {
        const parsed = parseGitCommand(s.slice(1));
        if (parsed.error) return parsed.error;
        if (parsed.sub === "commit") {
          const r = checkCommit(parsed.subArgs);
          if (r) return r;
        } else if (parsed.sub === "push") {
          const r = checkPush(parsed.subArgs, parsed.dirOverride ?? ctx.cwd, ctx.changedDir || parsed.changedDir);
          if (r) return r;
        } else if (parsed.sub === "reset") {
          const r = checkReset(parsed.subArgs);
          if (r) return r;
        }
      }
      if (bin === "gh") {
        const [sub, verb] = [(s[1] ?? "").toLowerCase(), (s[2] ?? "").toLowerCase()];
        if (sub === "pr" && verb === "merge") {
          const r = checkMerge(s.slice(3), ctx);
          if (r) return r;
        } else if (sub === "api") {
          const r = checkApi(s.slice(2));
          if (r) return r;
        } else if (sub === "repo" && /^(edit|delete|rename|archive|unarchive)$/.test(verb)) {
          return `gh guard: \`gh repo ${verb}\` is forbidden.`;
        } else if ((sub === "secret" || sub === "variable") && /^(set|delete|remove)$/.test(verb)) {
          return `gh guard: \`gh ${sub} ${verb}\` is forbidden.`;
        }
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

if (/traceq-guard\.mjs$/i.test(process.argv[1] ?? "")) {
  let input = "";
  for await (const chunk of process.stdin) input += chunk;
  let toolName = "";
  let args = {};
  let cwd = process.cwd();
  try {
    const event = JSON.parse(input);
    toolName = event.toolCall?.name ?? "";
    args = event.toolCall?.args ?? {};
    cwd = event.cwd || process.cwd();
  } catch {
    console.log(JSON.stringify({ decision: "deny", reason: "traceq-guard: malformed hook payload (fail-closed)." }));
    process.exit(0);
  }
  const reason = checkToolCall(toolName, args, cwd);
  if (reason) {
    console.log(JSON.stringify({ decision: "deny", reason }));
  } else {
    console.log(JSON.stringify({ decision: "allow" }));
  }
}
