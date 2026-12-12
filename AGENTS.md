# Development instructions

- Read `docs/development-state.md` first, then the active numbered step in
  `docs/development-plan.md`. Do not rediscover completed work from chat history.
- Check branch, Git status and recent commits. Treat uncommitted checkpoint claims
  as work in progress; preserve unrelated user changes.
- Follow `CONTRIBUTING.md`: domain contracts, application use cases, adapter I/O,
  thin entrypoints. Compatibility facades are not implementation locations.
- Keep one roadmap behavior per commit, including tests and checkpoint updates.
- Run `.venv/Scripts/python.exe scripts/check_development.py` on Windows
  (`.venv/bin/python` elsewhere) before each implementation commit.
- The checker captures full logs outside Git and prints concise results.
- Update the checkpoint after meaningful progress and before long checks.
- Keep the checkpoint under 80 lines. Record next action, changed areas,
  validation evidence and blockers. History belongs in Git, not an endless log.
- Resume only the unfinished step. Repeat checks when code changes or evidence
  is missing, not merely because a new session started.
- Use synthetic providers and temporary state in tests. Never write to the
  user's live catalog or contact live accounts from offline checks.
- Keep personal configuration, emails, credentials and audit logs out of Git.
- Retain V1 compatibility; new capabilities belong to V2.
