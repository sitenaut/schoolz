---
name: ship-it
description: One-shot "commit, PR, merge, deploy" for schoolz through git and gh. Use when the user says "ship it", "commit, pr, merge, deploy", "merge and deploy", or invokes /ship-it. Runs the tests and build first, then commits, opens or reuses the PR, waits for its CI, merges, and confirms the deploy went live.
user-invocable: true
---

# Ship schoolz: commit -> PR -> merge -> deploy

Invoking this skill (or saying "ship it") is the user's explicit go-ahead for
the whole chain for **the work in hand**: the commit, the merge to `main`
(which is prod) and the deploy. The go-ahead does not carry over to the next
piece of work. Deploy mechanics live in
`.claude/skills/deploy-schoolz/SKILL.md`; read it if anything below is unclear.

It is called `ship-it`, not `ship`, because Claude Code's own `/ship` (push, PR,
review, watch; it never merges) took that name and shadowed this skill.

## 0. Every branch, commit and PR names its Claude session

Several Claude sessions work in this repo, often in the same checkout. Work
nobody can trace back gets stranded: a branch with no commits and fourteen
uncommitted files sat in the main checkout for days, half of it already
merged from another worktree and half not, until someone had to diff it file
by file to find out which.

- **Branch names start with the session**: `claude-<id8>/<topic>`, where
  `<id8>` is the first 8 characters after `session_` in this session's
  `Claude-Session` URL (`session_01CGnyqD...` gives `claude-01CGnyqD/...`).
  If the session has a name, it may follow: `claude-01CGnyqD-schoolz1/...`.
- **Every commit and PR body carries the `Claude-Session` line** from the
  system-reminder. If a session has none, write its id or name in its place.
  Never drop it.
- **Don't leave work uncommitted in a shared checkout.** Make a worktree on
  your own `claude-<id8>/...` branch for anything you change. Before a session
  ends, or before `/clear`, commit what you have there, even unfinished
  (`WIP:` in the subject), and say so in the reply.
- **Found unowned work?** Look up the `Claude-Session` lines in
  `git log --all` for the same change before redoing it, and compare each
  file with `origin/main` byte for byte: some of it may already be merged.

## 1. Check before committing

- `git status --short` and `git diff --stat`. Stage files **by name**, never
  `git add -A`. Leave out anything unrelated, scratch files, or anything that
  could hold a secret (`env/`, `.env*`).
- Run what the change touches, in Docker for the backend. CI lints too and
  fails the PR on it:
  - backend: `docker exec schoolz-api-local sh -c 'cd /app && python -m pytest -q'`,
    and `ruff check <each changed .py file>` in the same container (paths
    relative to `backend/`)
  - frontend: `cd frontend && npm run lint && npm run test && npm run build`
- Stop and report if anything new fails. Don't ship red.

## 2. Commit

Message in a HEREDOC, why over what, ending with the attribution lines from the
session's system-reminder (`Co-Authored-By` and `Claude-Session`). New commits
only, never amend, never `--no-verify`.

## 3. PR

`git push -u origin <branch>`, then `gh pr list --state open --head <branch>`.
Reuse an open PR, else `gh pr create --base main` with a Summary and Test plan
body ending with the attribution line. Check
`gh pr view <n> --json commits --jq '.commits | length'`; if the branch carries
more than the work in hand, say so before merging.

`main` takes a PR only once its `backend`, `frontend` and `images` checks pass.
Wait for them with one background command (`run_in_background: true`), not
chained sleeps:

```
until gh pr checks <n> --required >/dev/null 2>&1; [ $? -ne 8 ]; do sleep 15; done
gh pr checks <n> --required
```

(`gh pr checks` exits 8 while checks are pending.) Merge only when all pass. On
a failure read the log before guessing: `gh run view <id> --log-failed`.

## 4. Merge

`gh pr merge <n> --merge --delete-branch=false`. Leave the branch in place for now: it is deleted in step 7, only once prod is verified. Never delete `main` or the long-lived dev branch.

Run each `gh` command on its own line, not chained with other commands, so the
user's permission rules can match it. If the permission check still refuses
the merge, stop and give the user the exact command to run with the `!`
prefix; do not look for another route.

## 5. Deploy, and confirm what actually ran

The merge starts "Deploy" by itself: CI on the merged code, then whatever
changed since each app's running commit (a backend deploy migrates first, in
Fly's release step), with a smoke check and automatic rollback (see
`deploy-schoolz`).
Find it with `gh run list --workflow deploy.yml --branch main --limit 3`. The
Fly scraper isn't in it: it ships by hand with `scripts/deploy-scraper.sh`.

Wait quietly, one background command per run (never `gh run watch` under
Monitor, and no chained `sleep`):

```
until [ "$(gh run view <id> --json status -q .status)" = completed ]; do sleep 5; done
gh run view <id> --json conclusion -q .conclusion
```

Run it with `run_in_background: true`.

## 6. Verify and report

`curl -s -o /dev/null -w "%{http_code}\n"` the affected page on
`https://schoolz.sitenaut.com` (and `/health` on `https://schoolz-api.sitenaut.com`
for backend changes). Report in a line or two: PR number, which workflows ran and
their conclusion, and any manual follow-up (Supabase redirect URLs, prod data
backfills, scraper deploy).

On a failed run: `gh run view <id> --log-failed` before guessing.

## 7. Clean up the PR's branch

Only after step 6 shows the deploy succeeded **and** the page/health check passed
(a failed or unverified deploy keeps its branch, so the fix has somewhere to go),
and only for a branch this PR owns (not `main`, not the long-lived dev branch):

```
git push origin --delete <branch>
git checkout main && git pull --ff-only
git branch -d <branch>
```

Use `-d`, never `-D`: if git refuses, the branch has commits that never reached
`main`, so stop and report instead of forcing. Mention the cleanup in the report.
