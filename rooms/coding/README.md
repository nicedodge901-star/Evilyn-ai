# Room: coding

**For:** writing, fixing or reviewing code.

**Inside:** the Code Team pipeline (`00_README_pipeline.md`) and 9 agent specs: planner, code maker, reviewer, test generator, debugger, runner, security auditor, documenter, lead. `LANGUAGE_PROFILES.md` is read together with agents 01 and 02.

**Enter:** read `00_README_pipeline.md`, then only the agent you need. Code is wired in `core/pipelines.py` (`code`) and loaded by `core/agents.py` (pack `coder`). Models per agent: `config.yaml` keys `coder.*`.

**Heads up:** the runner agent (06) is a spec only. This build never executes code; generated files are saved to `workspace/` untested.
