# Project-Scoped Skills Sources (TraceQ)

All skills under `.claude/skills/` are vendored as **instructions-only Markdown** (zero executable scripts, zero network fetches) and exposed identically to Antigravity via `.agents/skills.json` (zero symlinks for Windows `core.symlinks = false` safety).

| Skill Directory | Upstream Repository | Pinned Commit SHA | License | Audit Notes |
|---|---|---|---|---|
| `vercel-react-best-practices` | `vercel-labs/agent-skills` (`skills/react-best-practices`) | `5a37a6329fbad3666c3207392a6a7c0110e92efb` | MIT | 76 Markdown/JSON/TXT files, 0 scripts |
| `vercel-composition-patterns` | `vercel-labs/agent-skills` (`skills/composition-patterns`) | `5a37a6329fbad3666c3207392a6a7c0110e92efb` | MIT | 14 Markdown/JSON/TXT files, 0 scripts |
| `web-design-guidelines` | `vercel-labs/agent-skills` (`skills/web-design-guidelines`, v1.1.0) | `5a37a6329fbad3666c3207392a6a7c0110e92efb` | MIT | Offline SHA-256 pinned `references/command.md`, 0 scripts, no network fetch |
| `supabase-postgres-best-practices` | `supabase/agent-skills` (`skills/supabase-postgres-best-practices`, v1.1.1) | `c9be0e931b7930f7d02126d04774d904c381e7d7` | MIT | 36 Markdown/JSON files, 0 scripts (ignore Supabase-specific RLS/PostgREST notes where inapplicable) |
