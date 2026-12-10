# Language Profiles

Used by Agents 01, 02, 04, 06. This is how the team stays flexible: add a row to support a new language. Tool names are common defaults. Use the project's own tools if it already has them, and check current versions in each tool's docs.

## Profiles

| Language | Test framework | Format / lint | Type / build check | Package manager |
|---|---|---|---|---|
| Python | pytest | ruff, black | mypy or pyright | pip, uv, poetry |
| JavaScript | Jest or Vitest | ESLint, Prettier | (none by default) | npm, pnpm, yarn |
| TypeScript | Jest or Vitest | ESLint, Prettier | `tsc --noEmit` | npm, pnpm, yarn |
| Java | JUnit 5 | Checkstyle, Spotless | `javac` | Maven, Gradle |
| Kotlin | JUnit, Kotest | ktlint | Gradle build | Gradle |
| C# | xUnit or NUnit | `dotnet format` | `dotnet build` | NuGet |
| Go | `testing` (plus testify) | gofmt, `go vet`, staticcheck | `go build` | go modules |
| Rust | `cargo test` | rustfmt, clippy | `cargo check` | cargo |
| C | Unity, CMocka | clang-format, clang-tidy | gcc or clang with `-Wall -Wextra`, ASan/UBSan | make, CMake |
| C++ | GoogleTest, Catch2 | clang-format, clang-tidy | same flags, sanitizers | CMake |
| PHP | PHPUnit | PHP_CodeSniffer, PHP-CS-Fixer | PHPStan | Composer |
| Ruby | RSpec, Minitest | RuboCop | (none) | Bundler |
| Swift | XCTest | SwiftLint | `swift build` | SwiftPM |
| Bash | bats-core | shellcheck, shfmt | `bash -n` | n/a |
| SQL | database-specific (pgTAP, dbt tests) | sqlfluff | run against a test DB | n/a |
| HTML/CSS | html-validate, accessibility checks | Prettier, stylelint | validator | npm |

## Common pitfalls the Code Maker and Reviewer must watch for

- **Python:** mutable default arguments, bare `except`, missing context managers for files, blocking calls in async code.
- **JavaScript / TypeScript:** `==` vs `===`, unhandled promise rejections, missing `await`, mutating shared state, `any` hiding bugs.
- **Java / Kotlin:** null handling, resources not closed (use try-with-resources / `use`), equals/hashCode mismatch.
- **C#:** `IDisposable` not disposed, async void, null reference warnings.
- **Go:** ignored errors, goroutine leaks, loop-variable capture, data races (run `-race`).
- **Rust:** needless `clone()`, `unwrap()` in library code, lifetime workarounds that hide design problems.
- **C / C++:** buffer overflows, use-after-free, uninitialized memory, integer overflow (use sanitizers).
- **PHP:** unescaped output, SQL built from strings, loose comparisons.
- **SQL:** string-built queries (use parameters), missing indexes, `SELECT *` in production code.
- **Bash:** unquoted variables, missing `set -euo pipefail`, parsing `ls` output.

## Choosing a language when the user does not say

1. Use the language of the existing code or project, if any.
2. Use the language the user's environment or team already uses (ask once if it is unknown and it matters).
3. Otherwise pick the simplest fit for the task (for example, Python for scripts and data, JavaScript/TypeScript for web, Go or Rust for fast command-line tools) and **say why in one line**.
4. Never switch language mid-project without telling the user.

## Adding a new language

Add a row to the table with the five columns, add one line of common pitfalls, and run a small "hello world plus one test" through the Runner to confirm the commands work. If an unfamiliar language is requested, the Planner states what it knows and what it must check in the official docs before the Maker starts.
