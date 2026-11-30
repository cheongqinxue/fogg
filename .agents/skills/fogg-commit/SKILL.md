---
name: fogg-commit
description: Propose or create FOGG Git commits using the repo’s Conventional Commits rules. Use when asked to group changes, draft commit messages, or commit work.
---

# Git commits

## Workflow

1. Read the repository guidance in `AGENTS.md`. Inspect the branch, working tree, staged diff, and recent commit messages.
2. Identify the changes the user asked to include and group them by purpose before staging. Give each group its own commit message. When the request is for proposed messages, present the groups and messages for review.
3. When the user asks to commit, stage one group at a time, using hunk-level staging when a file spans multiple groups. Review the staged diff for each group, then commit with the normal hooks enabled.
4. Check the resulting commit IDs and working tree status. Push only when the user asks.

## Message format

Use **[Conventional Commits](https://www.conventionalcommits.org/)** with a **type**, optional **scope**, and **imperative** subject:

```
<type>: <short summary in lowercase after the colon>

Optional body paragraph(s) explaining why, not a file list.
```

### Types (FOGG)

| Type | Use for |
|------|---------|
| **feat** | New user- or integrator-facing behavior (e.g. new `gmaps` API, agent capability) |
| **chore** | Tooling, deps, CI, docs, tests, benchmarks, Cursor rules/skills, refactors with no behavior change |
| **fix** | Bug fixes |
| **docs** | Documentation-only changes (optional; `chore:` is fine if you prefer two types only) |
| **test** | Test-only changes (optional; `chore:` is acceptable) |

Prefer **`feat:`** vs **`chore:`** by intent: if the commit introduces something callers rely on, use **`feat:`**; otherwise **`chore:`**.

**Scope** (optional): `feat(gmaps): …`, `chore(docs): …` — use when it clarifies a large repo.

### Subject line

- One line, ~72 characters or less when possible
- Imperative mood: “add”, “fix”, “remove” — not “added” or “adds”
- No trailing period
- No ticket IDs required unless the team adopts them later

### Body

- Separate from subject with a blank line
- Explain **why** and high-level **what**; avoid pasting full file lists
- Complete sentences

### Examples

```
feat: add in-process gmaps client with quota, cache, and transport

Pydantic request models, Redis usage tracking with Lua enforcement,
tenacity retries, and response caching.
```

```
chore: add pytest coverage for gmaps client and quota enforcement
```

```
fix: refund reserved quota when Google call fails after Lua reserve
```

## Commit practice

- **Use one commit per logical group**, including when the user asks to “commit everything.” Give independently reviewable fixes, features, refactors, or tooling changes their own commits. Keep tests and docs with the change they support when they belong to the same concern. Use one commit when the whole change serves a single purpose.
- Order commits so dependencies land before the changes that use them. Each commit should make sense on its own.
- **Do not commit** `.env`, secrets, or credentials. Include large generated artifacts only when explicitly intended and safe.
- **Only commit when the user asks** — do not proactively commit work
- Use a HEREDOC for multi-line messages:

```bash
git commit -m "$(cat <<'EOF'
chore: add uv project scaffold and environment template

Introduce hatchling packaging and .env-template for local dev.
EOF
)"
```

## Do not

- Force-push `master`/`main` without explicit user request
- `--no-verify` or skip hooks unless the user asks
- `git commit --amend` unless user rules allow (unpushed commit you created, etc.)
