# Repository instructions

## Purpose

This repository maintains a Cookiecutter template for long-lived Python projects. It is not a single Python application.

Optimize changes for these goals:

- generated projects remain maintainable after years of independent development;
- important development and release behavior is reproducible locally;
- CI services orchestrate locally callable commands instead of owning business logic;
- pure-Python and Maturin projects receive equivalent behavior where practical;
- contributors can render, test, and update the template without access to organization credentials.

Use the current code, tests, documentation, and ADRs as evidence.

## Know which repository surface you are changing

There are three distinct surfaces:

1. The repository root contains the code that maintains and tests the template.
2. `{{cookiecutter.project_name}}/` contains files that Cookiecutter renders into a generated project.
3. The Python and Maturin demo repositories are external acceptance fixtures updated from this template.

Do not assume that similarly named files have the same owner or release process. For example:

- `/noxfile.py` controls this template repository.
- `/{{cookiecutter.project_name}}/noxfile.py` is rendered into generated projects.
- `/.github/workflows/` controls this template repository.
- `/{{cookiecutter.project_name}}/.github/workflows/` is rendered into generated GitHub projects.
- `/scripts/` maintains this template and its demos.
- `/{{cookiecutter.project_name}}/scripts/` becomes part of a generated project.

Before editing release, CI, packaging, or Nox behavior, state which surface owns the behavior. Do not modify the template repository's own release process when the requested change concerns generated projects, or the reverse.

## Template design rules

### Keep rendered variants coherent

Treat each supported option as an interface, not as text substitution. A change to an option can affect:

- `cookiecutter.json` defaults and derived values;
- `hooks/pre_gen_project.py` validation;
- `hooks/post_gen_project.py` conditional removal;
- rendered source, packaging, documentation, and CI files;
- Cruft updates for existing projects;
- test contexts and demo repositories.

When a change applies conditionally, test both the included and excluded result. If you add a conditionally rendered path, update the post-generation removal rules when required.

Preserve the intentional naming model:

| Meaning                                | Python         | Rust                |
| -------------------------------------- | -------------- | ------------------- |
| External distribution or Cargo package | `project_name` | `rust_project_name` |
| Language import identifier             | `package_name` | `rust_package_name` |

`rust_project_name` uses Cargo's hyphenated package spelling. `rust_package_name` uses the normalized underscore identifier. The private PyO3 binding exposes the Python `package_name`.

### Respect Jinja source files

Some files contain Jinja expressions and are not valid Python, TOML, YAML, or shell files until Cookiecutter renders them. In particular, treat files under `{{cookiecutter.project_name}}/` and `hooks/pre_gen_project.py` as template source.

Do not run a formatter, parser, or automated rewrite over Jinja-bearing source unless the tool is known to preserve the template syntax. Prefer these checks:

1. Render the relevant project variants into pytest-managed temporary directories.
2. Run language tools against the rendered files.
3. Add source-level assertions only for template behavior that cannot be observed reliably after rendering.

Inspect the working tree after any fixing or formatting command. Never include unrelated rewrites in the change.

### Preserve local reproducibility

Put substantive behavior in a named Python, Rust, or Nox interface that a developer can run locally. Workflow YAML can provide event data, permissions, environments, matrices, artifacts, and direct one-line tool invocations.

Do not put release decisions, parsing, registry-state handling, branching, or recovery logic in multiline workflow shell. Small runner-specific setup commands are acceptable when they do not define application behavior.

Keep automated tag-triggered publication working across GitHub, GitLab, and Bitbucket: use OIDC Trusted Publishing where supported and protected, scoped deployment tokens where OIDC is unavailable. Default each provider to its free-tier hosted runners with commented opt-in blocks for paid and self-hosted runners.

### Protect repository and registry boundaries

- Do not add a personal access token or GitHub App for cross-repository demo mutation.
- Prefer trusted publishing and protected environments for registry writes; use protected, scoped deployment tokens only where a provider or registry does not accept OIDC.
- Give workflow jobs the minimum required permissions.
- Reference third-party GitHub Actions by readable version tags and keep them current with Dependabot.
- Keep TestPyPI as an optional local rehearsal for generated projects (per ADR 0003 and ADR 0004), not a mandatory tag gate.
- Treat `release-bundle/SHA256SUMS` as integrity evidence, not as signed provenance or an SBOM.
- Do not push demo changes, tags, releases, branches, packages, or pull requests unless the user explicitly requests that external action.

Local release preparation must preserve concurrent work and generated evidence on failure. Do not add broad rollback commands such as `git reset --hard`, `git clean`, or automatic branch deletion. Stage only files owned by the operation.

## Development workflow

### Establish the contract first

For a non-trivial change:

1. Identify the affected repository surface and rendered variants.
2. Read the current implementation, tests, relevant documentation, and ADRs.
3. Resolve behavior-changing ambiguity before implementation.
4. Define the observable contract and failure behavior.
5. Implement the smallest coherent change.
6. Add or update tests that pin the contract.
7. Review the completed source and tests for hidden tradeoffs and unsupported claims.
8. Run the narrow checks first, then the broad gates that the environment permits.

Treat a temporary design compromise as a stepping stone only when its target design and completion condition are recorded in `docs/decisions/stepping-stones.md`. Otherwise, evaluate it as an intended end state.

### Python changes

For committed Python, follow the repository's configured Ruff and basedpyright rules. Make errors explicit at boundaries. Convert untyped input into validated values early. Prefer small named interfaces over explanatory comments.

For non-trivial Python behavior:

- review the design before implementation;
- let tests shape the public contract;
- route test friction back into the production design;
- perform a qualitative review after source and tests are complete;
- run basedpyright, Ruff, and the relevant pytest suite.

Do not add a dependency to avoid a small implementation task without auditing its metadata, security, maintenance, dependency footprint, and project fit. Record a decision when reasonable alternatives exist.

### Tests and temporary state

Tests must be hermetic:

- use pytest temporary directories for rendered projects and Cookiecutter state;
- pass an explicit Cookiecutter configuration file;
- do not write replay data, generated projects, caches, or credentials into the repository or user home;
- do not call live package registries or create live GitHub state in automated tests;
- prefer real temporary Git repositories for Git behavior instead of mocking command text.

When relevant, cover this variant set:

- pure Python;
- Maturin with `abi3`;
- Maturin with per-version CPython wheels;
- published and unpublished Rust core crates;
- GitHub, GitLab, and Bitbucket rendering;
- default and customized Python and Rust names;
- both the presence and absence of conditional files.

Only run expensive build or platform checks that the host can execute correctly. Do not claim that a local host tested a foreign native wheel. CI must smoke-test each native wheel on a compatible runner and verify hashes for all registry round-trip artifacts.

### Useful local commands

Use `uv` with the committed lock file for repository commands:

```text
uv sync --all-groups
uv run --locked nox -l
uv run --locked pytest <focused test paths>
uv run --locked nox -s test
uv run --locked nox -s docs
uv run --locked nox -s generate-demo
uv run --locked nox -s lint-from-demo
uv run --locked nox -s update-demo
```

Start with focused tests. The complete render suite is setup-heavy and can take a long time. Report timeouts separately from test failures.

The root `lint` session currently applies fixing and formatting operations. Because unrendered Jinja source exists in this repository, do not treat that session as a safe read-only check. Run it only when its mutation scope is understood, and inspect every resulting diff.

For ordinary non-template Python files, targeted commands are appropriate:

```text
uvx ruff check <paths>
uvx ruff format --check <paths>
uv run --locked basedpyright <paths>
```

Do not pass unrendered Jinja-bearing Python files to these commands.

## Demo repositories

The demos prove that real projects can consume and update the template. They are not scratch directories.

- The default `update-demo` Nox session targets both the Python and Maturin demos.
- Use a specific parameter only when the task intentionally applies to one demo.
- Confirm each demo worktree is clean before an update.
- Review Cruft conflicts and generated deletions deliberately.
- Run each demo's configured checks after an update.
- Keep demo commits logically aligned with the template change when practical.
- Never force-push or silently replace demo history.
- Never push a demo update unless the user requests it.

If the demo repositories are unavailable or outside the writable workspace, complete template validation locally and report the unverified acceptance step.

## Documentation and decisions

Update documentation in the same change when behavior, setup, support, or recovery changes. Do not advertise planned functionality as current behavior.

Use a MADR v4 ADR in `docs/decisions/NNNN-title-with-dashes.md` for a non-trivial decision when a competent maintainer could reasonably choose another design. Generated-project decisions belong under `{{cookiecutter.project_name}}/docs/decisions/`. Template-repository decisions belong in the root documentation tree.

Document costs and limitations, including:

- provider-specific regressions;
- CI runner availability and cost;
- required repository and environment settings;
- artifact retention and rerun boundaries;
- partial publication states;
- security properties that are not provided.

## Git and completion

Preserve all user-owned changes, including unrelated untracked files. Use exact path staging. Do not use destructive Git commands to simplify cleanup. Do not push unless requested.

Use Conventional Commits. A completed change should include, as applicable:

- the correct root or rendered implementation;
- validation and removal behavior for new options;
- focused contract tests;
- relevant rendered-variant tests;
- documentation and ADR updates;
- a clean diff check;
- an explicit report of checks that passed, failed, timed out, or could not run.

Do not describe a change as fully verified when demos, native targets, registries, or hosted workflow behavior were not exercised.
