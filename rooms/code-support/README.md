# Room: code-support

**For:** requirements, architecture, secure builds, DevOps, documentation, QA review.

**Inside:** `code-support-agents.md`, the spec for 7 agents: requirements/specs, architecture/design, development, security reviewer, devops, documentation, QA critic.

**Enter:** read `code-support-agents.md` (shared rules first). Flows (`build`, `design`, `audit`, `docs`, `pipeline`) are defined in `core/teams.py`; registry is `rooms/agents.json`. Models: `config.yaml` keys `team.*`.

**Heads up:** text-only agents. No scans, tests or deploys actually run; unverifiable claims are labelled UNVERIFIED. Output files land in `workspace/<run>/`.
