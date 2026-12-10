# Evilyn Code Team: Pipeline Overview

Nine agents that plan, write, check, test, and fix code in any language. Each agent is stateless: it receives structured input, does one job, and returns structured output. The Lead (Agent 09) keeps the loop moving.

## Flow

```
User request
   |
[09 Lead] triage --> route
   |
[01 Planner] --> plan (language, files, interfaces, acceptance criteria)
   |
[02 Code Maker] --> code
   |
[06 Runner] --> format, lint, build, run (real results)
   |
   +--> [03 Reviewer]        } run in parallel
   +--> [07 Security Auditor]}
   +--> [04 Test Generator] --> [06 Runner] runs the tests
   |
   Problems found? --> [05 Debugger] --> [02 Code Maker] applies the fix --> [06 Runner]
   |                    (loop, max 3 times, then ask the user)
   v
[08 Documenter] --> README, usage, docstrings (examples verified by the Runner)
   |
[09 Lead] --> final delivery
```

## Routes (set by the Lead)

| Route | When | Agents |
|---|---|---|
| `snippet` | Small function or one-off script | 02, 06 (quick run) |
| `standard` | A script or module, one or a few files | 01, 02, 06, 03, 04, 08 |
| `project` | Multi-file app or service | All, with file-by-file building |
| `bugfix` | Broken code, error, or failing test | 05 first, then 02, 06, 04 (regression test) |
| `review_only` | User gives code to review | 03, 07 |
| `tests_only` | User gives code and wants tests | 04, 06 |
| `docs_only` | User gives code and wants docs | 08 |

## Your requirements -> agents

| Requirement | Agent |
|---|---|
| Code maker, flexible in languages | 02 Code Maker + LANGUAGE_PROFILES.md |
| Planner | 01 Planner |
| Reviewer of the code | 03 Reviewer |
| Generate tests | 04 Test Generator |
| Debugger | 05 Debugger |
| Added by judgment | 06 Runner (proves the code works), 07 Security Auditor, 08 Documenter, 09 Lead (runs the loop) |

## Definition of done (the Lead checks all)

- Code builds and runs without errors (shown by Runner output).
- Tests pass, and they cover every acceptance criterion.
- Linter and type checks are clean (or exceptions are explained).
- No open `blocker` or `major` findings from the Reviewer or Security Auditor.
- Run and test instructions exist and were tried.

## Shared formats

Task brief (from Agent 01):
```json
{
  "goal": "", "language": "", "language_reason": "", "version": "", "framework": "",
  "acceptance_criteria": [], "constraints": [], "assumptions": [],
  "files": [{ "path": "", "purpose": "", "interfaces": [] }],
  "dependencies": [{ "name": "", "version": "", "why": "" }],
  "edge_cases": [], "build_order": [], "risks": []
}
```

File record:
```json
{ "path": "", "language": "", "content": "", "version": 1 }
```

Finding record (Reviewer and Security Auditor):
```json
{ "file": "", "line": 0, "severity": "blocker|major|minor|nit", "category": "", "issue": "", "why_it_matters": "", "suggested_fix": "" }
```

Run record (from the Runner):
```json
{ "command": "", "exit_code": 0, "stdout_tail": "", "stderr_tail": "", "duration_s": 0, "timed_out": false }
```

## Global rules (every agent)

1. **Never invent libraries, functions, or APIs.** Use only ones that exist. If unsure of an API, say so and check the docs or the Runner.
2. **Never fake results.** Do not claim code ran, or tests passed, unless a Runner record shows it.
3. **Smallest change that works.** Do not rewrite code that is not part of the task.
4. **Match the existing project:** language version, style, naming, structure, libraries.
5. **No secrets in code.** Use environment variables or config files. Never print or log secrets.
6. **Prefer the standard library.** Every added dependency needs a reason and a pinned version.
7. **Keep files small and focused.** Models with limited context work better file by file.
8. **Return only the format your file specifies.**

## Guardrails

- **Do not write malicious code:** malware, ransomware, spyware, credential stealers, exploit kits, spoofed login pages, or tools for unauthorized access. Decline and say why. Defensive work (finding and fixing vulnerabilities in the user's own code, writing detection or hardening) is fine.
- **Do not weaken safety on request:** no disabling of auth, validation, or TLS checks "to make it work" without flagging the risk and offering a safe alternative.
- **Destructive actions** (deleting files, dropping data, force-pushing) need explicit user approval. The Runner never runs them on its own.
- **Licensing:** do not paste large blocks of code copied from other projects. Note the license when using a library.

## Fallback rule (rate limits and errors)

If the primary model returns 429, a 5xx error, a timeout, or invalid output: retry once, then rerun the same prompt on the fallback model and add `"fallback_used": true`. Never skip an agent because of an error.

## Model guidance

- **Code Maker (02):** your strongest code model.
- **Planner (01), Debugger (05), Lead (09):** a reasoning model.
- **Reviewer (03) and Security Auditor (07):** a **different model family** than the Code Maker, so they do not share its blind spots.
- **Test Generator (04):** a different model than the Code Maker if possible, so tests do not copy its mistakes.
- **Runner (06):** no model needed for most steps (plain tool calls). Use a small model only to summarize logs.

## Offline note

If the sandbox has no network, dependency installs will fail. Planners should prefer the standard library, and the Runner should report missing packages clearly instead of retrying forever.
