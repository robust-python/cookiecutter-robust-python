# CI/CD for generated projects

**Implemented design specification.** A maintainer prepares one version locally on a `release/*` or `hotfix/*` branch. A release review validates and builds the proposed commit without registry credentials. An annotated `v*` tag on the merged `main` commit starts a fresh build, runs isolated consumer smoke tests on every distribution, assembles one verified bundle, and publishes automatically on all three supported providers. Stable tags publish to PyPI and, when enabled, crates.io. Release candidate (`-rc`) tags run the same build and smoke-test pipeline without publishing to immutable registries.

This map covers files that Cookiecutter renders into a generated project. All paths are relative to that project unless stated otherwise. See [ADR 0003](../{{cookiecutter.project_name}}/docs/decisions/0003-provider-neutral-tag-releases.md) and [ADR 0004](../{{cookiecutter.project_name}}/docs/decisions/0004-automated-multi-provider-releases-and-ci-defaults.md) for the recorded rationale.

**Start with your project** · [GitHub](#6-github-actions) · [GitLab](#8-gitlab-ci) · [Bitbucket](#9-bitbucket-pipelines) · [Read the Docs](#10-read-the-docs) · [Dependency updates](#11-dependency-updates)

**Look up a detail** · [Inputs and pinning](#1-project-inputs-setup-and-pinning) · [Events](#2-events-and-source-commits) · [Runners](#3-runner-profiles) · [Matrices](#4-complete-matrix-values) · [Nox jobs](#5-everyday-jobs) · [Release flow](#7-release-flow) · [Files and retries](#12-artifact-transfer-and-recovery) · [Cruft changes](#13-what-changes-when-a-project-changes) · [Settled decisions](#14-settled-design-decisions)

## What runs for my project?

### Default (free-tier hosted) runner counts on GitHub

| Project | Ordinary review | Release or hotfix review, including ordinary jobs | Stable tag (`v1.2.3`) | RC tag (`v1.2.3-rc.1`) | Python files published |
| --- | ---: | ---: | ---: | ---: | --- |
| Pure Python | 17 | 20 | 5 | 4 | 1 wheel + 1 sdist |
| Maturin · abi3 · private core | 31 | 40 | 11 | 10 | 5 wheels + 1 sdist |
| Maturin · abi3 · public core | 31 | 42 | 14 | 12 | 5 wheels + 1 sdist |
| Maturin · CPython · private core | 31 | 60 | 31 | 30 | 25 wheels + 1 sdist |
| Maturin · CPython · public core | 31 | 62 | 34 | 32 | 25 wheels + 1 sdist |

Counts are **runner jobs or steps per event** with the default Python range (`3.10`–`3.14`). Each matrix row counts once. Exclude reusable workflow wrappers and external services. Local smoke tests run inside each producer's job. Each column stands alone. A tag does not repeat ordinary review jobs. A release or hotfix review includes them once.

### Provider comparison under free-tier defaults

| Provider | Active default runners | Commented opt-in runners | PyPI publication auth | crates.io publication auth | Release page |
| --- | --- | --- | --- | --- | --- |
| **GitHub** (public repos) | `linux-x64`, `linux-arm64`, `macos-x64`, `macos-arm64`, `windows-x64` | None (all 5 active) | OIDC Trusted Publishing (`pypi` environment) | OIDC Trusted Publishing (`crates-io` environment, after initial `0.0.0` bootstrap) | GitHub Release (`--prerelease` on `-rc`) with notes and Python files |
| **GitLab.com** | `linux-x64`, `linux-arm64`, `windows-x64` | `macos-arm64` (paid/OSS hosted), `macos-x64` (self-hosted) | OIDC Trusted Publishing on GitLab.com; masked+protected `UV_PUBLISH_TOKEN` fallback on self-managed | OIDC on GitLab.com when configured, or masked+protected crate-scoped `CARGO_REGISTRY_TOKEN` (`crates-io` environment) | GitLab Release with notes and registry links |
| **Bitbucket Cloud** | `linux-x64` | `linux-arm64` (paid cloud/self-hosted), `windows-x64`, `macos-arm64`, `macos-x64` (self-hosted) | Secured deployment variable `UV_PUBLISH_TOKEN` (`pypi` deployment) | Secured deployment variable `CARGO_REGISTRY_TOKEN` (`crates-io` deployment) | None native; pipeline retains `release-bundle` and `release-notes.md` as tag artifacts |

Free-tier defaults keep fresh repositories green on all three providers without requiring paid runner tiers or self-hosted infrastructure. Because GitLab.com Free and Bitbucket Free omit some native runners by default, their default job counts are smaller:

| Provider (free-tier defaults) | Pure Python (PR / Release PR / Stable tag) | Maturin abi3 private (PR / Release PR / Stable tag) | Maturin abi3 public (PR / Release PR / Stable tag) | Maturin CPython private (PR / Release PR / Stable tag) | Maturin CPython public (PR / Release PR / Stable tag) |
| --- | :---: | :---: | :---: | :---: | :---: |
| **GitHub** (5 platforms, 8 Rust core targets) | 17 / 20 / 5 | 31 / 40 / 11 | 31 / 42 / 14 | 31 / 60 / 31 | 31 / 62 / 34 |
| **GitLab.com** (3 platforms, 6 Rust core targets) | 16 / 19 / 5 | 27 / 34 / 9 | 27 / 36 / 12 | 27 / 46 / 21 | 27 / 48 / 24 |
| **Bitbucket Cloud** (1 platform, 4 Rust core targets) | 15 / 18 / 4 | 23 / 28 / 6 | 23 / 30 / 9 | 23 / 32 / 10 | 23 / 34 / 13 |

On GitLab Free or Bitbucket Free, a default Maturin release publishes wheels for the active platforms plus the verified source distribution. Users on platforms whose runners remain commented out install from that source distribution until a maintainer enables the commented runner blocks.

Keep Python and optional Rust operations separately editable. Let Nox own one locally reproducible operation at a time. Let each provider select events, assign runners, transfer files, and supply publication credentials or workload identity.

## 1. Project inputs, setup, and pinning

| Input | Source | Example or default | Used by |
| --- | --- | --- | --- |
| `project_name` | Cookiecutter → `pyproject.toml` | `robust-python-demo` | Python distribution lookup, project links, and upload |
| `package_name` | Cookiecutter → `src/<package_name>/` | `robust_python_demo` | Imports, coverage, tests, and documentation |
| `min_python_version`, `max_python_version` | Cookiecutter → `python_versions` in the pre-generation hook | `3.10` to `3.14` inclusive | Tests, typechecking, wheel builds, and consumers |
| Automation Python | Maximum configured Python | `3.14` | Interpreter that runs Nox, independently of the row under test |
| `add_rust_extension` | Cookiecutter | `false` | Selects setuptools or Maturin and adds the Rust workspace and jobs |
| `rust_python_abi` | `rust/python/Cargo.toml`, PyO3 features | `abi3` or `cpython` | `abi3-py310` by default for native builds, or a separate wheel for each Python |
| `rust_version` | `rust/Cargo.toml` workspace | `1.83` | Minimum compiler test. Other jobs use `stable` |
| `publish_rust_package` | `rust/core/Cargo.toml` | `false` | Adds public API comparison, crate packaging, and crates.io publication when Rust is enabled |
| `rust_project_name` / `rust_package_name` | Core package / library | `robust-python-demo-core` / `robust_python_demo_core` | Cargo selection and crate filename / Rust imports |
| Private binding | `rust/python/Cargo.toml` and `[tool.maturin]` | `robust-python-demo-python` → `robust_python_demo._native` | Native wheels only. The binding always has `publish = false` |
| `repository_provider`, `repository_host`, `repository_path` | Cookiecutter | `github`, `github.com`, `robust-python/robust-python-demo` | File selection, publisher registrations, and release links |
| Release version | `pyproject.toml` via `.cz.toml`, workspace version for Rust | Starts at `0.0.0`. Examples use `1.2.3` | Checks, notes, tag `v1.2.3`, package metadata, and registry URLs |

The maximum Python version defines the current test range. The template's `requires-python` still allows later Python 3 versions. Treat every matrix version as a quoted string, including `"3.10"`. For a range of 3.12–3.14, render `["3.12", "3.13", "3.14"]`, build `abi3` against `3.12`, and run automation on `3.14`.

### Before the first CI run

| Owner | Inputs | Output | Subsequent consumers |
| --- | --- | --- | --- |
| Initial project setup | `pyproject.toml` and dependency groups, `uv lock` | Commit `uv.lock` | Every Nox job and Read the Docs |
| Rust project setup | `rust/Cargo.toml`, `rust/core/Cargo.toml`, `rust/python/Cargo.toml`, `cargo generate-lockfile --manifest-path rust/Cargo.toml` | Commit `rust/Cargo.lock` | Locked Cargo operations, native builds, and Rust audit |
| Maintainer | Project branches, runner choices, registry auth | Protected `main`, `develop`, and `v*` tags; protected environments and OIDC publishers or scoped tokens; one-time `0.0.0` crates.io bootstrap if publishing a public Rust crate | Reviews and tag pipelines |

Neither lockfile ships in the template. Make both outputs explicit in project setup (`scripts/setup-venv.py`) and surface failures before the first push. Normal jobs consume committed locks and fail on missing or stale inputs. Only setup, deliberate dependency updates, and release preparation refresh them.

Start each Nox job with `uv run --locked --only-group automation nox -s <session>`. Define `automation` with Nox in `pyproject.toml`. This uses [uv group selection](https://docs.astral.sh/uv/concepts/projects/sync/#syncing-development-dependencies) to avoid installing the application just to start Nox. Isolated Python sessions (`typecheck-python`, `test-python`, `coverage`, `audit-python`, `build-docs`, `serve-docs`, `pre-commit`, `test-rust*`, and `release-*`) sync their selected locked groups into `.nox/<session>` without touching root `.venv`. Standalone CLI sessions (`format-python`, `lint-python`, `security-python`, `tox`) use `python=False` with `uvx`. Keep consumer smoke installs independent of the developer lock.

### Version-pinning and lockfile policy

| Layer | Policy | Effect on downstream users and local parity |
| --- | --- | --- |
| `pyproject.toml` runtime and dev specs | Loose lower bounds (`>=`); no exact `==` pins | Downstream installers (`pip`, `uv add`) see only the loose `[project].dependencies` ranges. `uv.lock` never restricts package consumers |
| Locked Python tooling and dependencies (`basedpyright`, `pytest`, `nox`, `maturin`, `twine`, `pip-audit`, `sphinx`, `commitizen`) | Resolved in committed `uv.lock`; updated via Dependabot (`uv`) or `uv lock --upgrade` | Isolated Nox sessions locally and in CI use identical locked versions without mutating root `.venv` |
| Standalone Python CLI sessions (`format-python` via `uvx ruff`, `lint-python` via `uvx ruff`, `security-python` via `uvx bandit`, optional `tox` via `uvx tox`) | `uvx` (`python=False`); `ruff` and `bandit` also stay in `dev` for editor/`uv sync --all-groups` use | Zero per-session venv setup locally. Trade-off: `uvx` resolves current PyPI releases and bypasses `uv.lock` and `[tool.uv] exclude-newer` |
| Rust workspace dependencies | Resolved in committed `rust/Cargo.lock`; passed `--locked`; updated via Dependabot (`cargo`) | Deterministic workspace builds and tests. Cargo ignores library `Cargo.lock` for downstream crate consumers |
| Isolated Python build backend (`[build-system]`) | Loose compatible bounds (`maturin>=1.9.4,<2.0`, `setuptools>=61.0`); direct wheel builds use locked `maturin` from `dev`; sdist smoke check uses normal isolation | Direct release wheels stay locked; sdist smoke tests verify external consumer builds |
| Ambient tools (`uv`, `git`, `gh`, `cargo-audit`, `cargo-semver-checks`) | Unpinned locally; CI uses current `setup-uv@v6` and compatible Cargo tool releases | Avoids local upgrade friction. `cargo-semver-checks` must track `stable` rustdoc JSON; `cargo-audit` needs current advisory data |
| Rust toolchain and components | Floating `stable` for normal jobs + explicit `rust_version` (`1.83`) for MSRV tests; `rustfmt` and `clippy` ship with the toolchain | Catches regressions against current `stable` and preserves the declared MSRV contract |
| CI actions and runner images | Readable GitHub Action version tags (`@v7`) kept current by Dependabot; named runner images (`ubuntu-24.04`, `macos-15`, `windows-2022`) | Keeps workflows readable while avoiding unannounced `-latest` runner migrations |

## 2. Events and source commits

| Event | Selection | Work |
| --- | --- | --- |
| Ordinary review | Pull request or merge request | All [everyday jobs](#5-everyday-jobs) for the variant and provider |
| Branch push | `main` or `develop` | Everyday jobs on the pushed commit |
| Manual development | Selected revision | A selected GitHub topic workflow or the other providers' development pipeline |
| Release or hotfix review | `release/*` or `hotfix/*` into `main` | Ordinary review plus release check, builds, smoke tests, bundle, notes, and any public Rust checks |
| Tag push | `v*` | Check the annotated tag and its commit, then run the [release flow](#7-release-flow) |
| Scheduled audit | Monday 06:00 UTC | `audit-python` and, for Rust, `audit-rust` |
| Dependency updates | Monday 07:00 UTC | GitHub Dependabot version updates targeting `develop` |

Ordinary reviews can exercise the provider's merge result. Release metadata, notes, and builds must all see the **same source commit**. Release checks fetch full history, tags, and `origin/main`. A checkout in one job cannot change the workspace of another.

| Source | GitHub | GitLab | Bitbucket |
| --- | --- | --- | --- |
| Release or hotfix review | `github.event.pull_request.head.sha` | `CI_COMMIT_SHA` in a detached MR pipeline, `CI_MERGE_REQUEST_SOURCE_BRANCH_SHA` in merged results | Source `BITBUCKET_COMMIT` selected in each release step |
| Tag commit | `github.sha` | `CI_COMMIT_SHA` | `BITBUCKET_COMMIT` |
| Tag name | `github.ref_name` | `CI_COMMIT_TAG` | `BITBUCKET_TAG` |
| Full history | `fetch-depth: 0` | `GIT_DEPTH: "0"` | `clone.depth: full` |

GitHub's [PR event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request) defaults to a synthetic merge. GitLab's [source SHA variable](https://docs.gitlab.com/ci/variables/predefined_variables/#predefined-variables-for-merge-request-pipelines) is empty for detached merge requests. Bitbucket's [PR checkout](https://support.atlassian.com/bitbucket-cloud/docs/pipeline-start-conditions/) can include the destination merge. Carry the chosen SHA through every release job and compare it with the checked-out commit.

### Tag routing rules

| Tag pattern | Allowed? | Build, smoke test, and bundle | Registry publication (PyPI / crates.io) | Provider release page |
| --- | :---: | :---: | :---: | --- |
| Stable (`vX.Y.Z`) | Yes | Yes | Yes (automatic) | Yes on GitHub and GitLab; retained tag artifacts on Bitbucket |
| Release candidate (`vX.Y.Z-rc.N`) | Yes | Yes | Skipped | GitHub `--prerelease` / GitLab Release; retained tag artifacts on Bitbucket |
| Lightweight, version mismatch, non-`main` commit, or other `v*` spelling | No | Stopped in `release-check-tag` | No | No |

Manual runs and schedules never select a publisher. Proposed schedules use `main` on GitLab and Bitbucket. GitHub [schedules follow the default branch](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule), assumed here to be `main`.

Start with no path filters. Run independent jobs concurrently and allow sibling matrix rows to finish after a failure (`fail-fast: false`). Cancel superseded reviews when useful. Keep a running publication alive.

## 3. Runner profiles

Each profile in the matrix tables selects one row below. Render active rows directly and render paid-only or self-hosted rows as clearly labeled commented opt-in blocks.

| Profile | Host OS / architecture | GitHub (default: active) | GitLab.com | Bitbucket Cloud | Shell |
| --- | --- | --- | --- | --- | --- |
| `linux-x64` | Linux / x86-64 | `ubuntu-24.04` (**active**) | `saas-linux-small-amd64`, `debian:bookworm-slim` (**active**) | Cloud Linux Docker, `debian:bookworm-slim` (**active**) | POSIX shell, Bash installed |
| `linux-arm64` | Linux / ARM64 | `ubuntu-24.04-arm` (**active**) | `saas-linux-small-arm64`, ARM64 `debian:bookworm-slim` (**active**) | Cloud `runtime.cloud.arch: arm` (paid) or `[self.hosted, linux.arm64]`, `debian:bookworm-slim` (**opt-in**) | POSIX shell |
| `windows-x64` | Windows / x86-64 | `windows-2022` (**active**) | `saas-windows-medium-amd64`, Windows 2022 VM, no `image` (**active**) | Self-hosted `[self.hosted, windows, x64]` (**opt-in**) | PowerShell |
| `macos-arm64` | macOS / ARM64 | `macos-15` (**active**) | `saas-macos-medium-m1`, VM image `macos-26-xcode-26` (paid/OSS hosted, **opt-in**) | Self-hosted `[self.hosted, macos, arm64]` (**opt-in**) | Bash |
| `macos-x64` | macOS / Intel | `macos-15-intel` (**active**) | Self-hosted tag `macos-x86-64`, no `image` (**opt-in**) | Self-hosted `[self.hosted, macos, x64]` (**opt-in**) | Bash |

Windows 32-bit Rust core compilation uses the `windows-x64` host with x86 MSVC build tools and the `i686-pc-windows-msvc` target.

The GitHub labels above come from its [runner reference](https://docs.github.com/en/enterprise-cloud%40latest/actions/reference/runners/github-hosted-runners). GitLab documents [Linux ARM64 runners](https://docs.gitlab.com/ci/runners/hosted_runners/linux/), [Windows runners](https://docs.gitlab.com/ci/runners/hosted_runners/windows/), and [macOS runner/image availability](https://docs.gitlab.com/ci/runners/hosted_runners/macos/). Bitbucket documents [hosted ARM Linux](https://support.atlassian.com/bitbucket-cloud/docs/global-options/#Architecture) and [self-hosted Windows and macOS runners](https://support.atlassian.com/bitbucket-cloud/kb/bitbucket-runners-comparison/).

Every Nox job installs `uv` and the automation Python. Jobs that install a Maturin project also establish Rust, compiler/linker tools, and the selected interpreter in that job. Python upload jobs need only the launcher and publishing tools. Rust compiler jobs use the named toolchain and target.

Build Linux wheels with Maturin's Zig integration and audit for `manylinux2014` (glibc 2.17). The same policy applies on each vendor, independent of its runner image. Core `musl` compilation is a separate matrix and does not imply `musllinux` Python wheels. [Maturin distribution guidance](https://www.maturin.rs/distribution.html)

## 4. Complete matrix values

Use the rows as an explicit inclusion list. The labels S, P, T, R, C, W, and A are local to this document. Use the case ID for reports or artifacts and the dotted version for interpreter selection. All Python rows use standard CPython with the GIL. Rust jobs use Cargo's default features.

For a range of **n** interpreters and **h** active native wheel platforms: P has **n + 2** rows on GitHub (**n + 1** on GitLab Free, **n** on Bitbucket Free), T has **n**, W3 has **h** builds, WP has **h × n** builds, and W0 has 1 build.

### S · ordinary single-version jobs

| Profile | Python | Rust when needed |
| --- | --- | --- |
| `linux-x64` | `3.14` | `stable` |

Use S for linting, coverage combining, source scans, audits, documentation, metadata checks, sdist builds, bundle assembly, crate packaging, and registry uploads. Install Rust only where needed.

### P · Python tests

| Case ID | Profile | Python | GitHub | GitLab Free | Bitbucket Free |
| --- | --- | --- | :---: | :---: | :---: |
| `linux-x64-py310` | `linux-x64` | `3.10` | Active | Active | Active |
| `linux-x64-py311` | `linux-x64` | `3.11` | Active | Active | Active |
| `linux-x64-py312` | `linux-x64` | `3.12` | Active | Active | Active |
| `linux-x64-py313` | `linux-x64` | `3.13` | Active | Active | Active |
| `linux-x64-py314` | `linux-x64` | `3.14` | Active | Active | Active |
| `windows-x64-py314` | `windows-x64` | `3.14` | Active | Active | Opt-in |
| `macos-arm64-py314` | `macos-arm64` | `3.14` | Active | Opt-in | Opt-in |

Maturin projects use `stable` Rust in every row. Pure-Python projects omit Rust. Every row uploads `coverage.data` for the combined `coverage` job.

### T · Python typechecking (5 jobs on all providers)

| Profile | Python values (each is a separate job) |
| --- | --- |
| `linux-x64` | `3.10`, `3.11`, `3.12`, `3.13`, `3.14` |

Session selection and Basedpyright's target version both use the selected value. Use the selected interpreter's import environment, including the native binding when present.

### R · Rust workspace tests (stable + minimum compiler)

| Case ID | Profile | Rust | Python for binding tests | GitHub | GitLab Free | Bitbucket Free |
| --- | --- | --- | --- | :---: | :---: | :---: |
| `linux-x64-stable` | `linux-x64` | `stable` | `3.14` | Active | Active | Active |
| `windows-x64-stable` | `windows-x64` | `stable` | `3.14` | Active | Active | Opt-in |
| `macos-arm64-stable` | `macos-arm64` | `stable` | `3.14` | Active | Opt-in | Opt-in |
| `linux-x64-msrv` | `linux-x64` | `1.83` | `3.14` | Active | Active | Active |

All rows test both core and private binding crates with default features and `--locked`. The minimum row selects Rust `1.83` and uses the same workspace lock. Set `PYO3_PYTHON` to the selected interpreter and prepend the interpreter's base prefix to `PATH` on Windows so the matching Python DLL loads.

### Rust core targets

**Matrix C · up to 8 targets.** Use one explicit `build-rust` matrix for ordinary PRs, release/hotfix PRs, pushes to `main` and `develop`, and manual Rust builds. Release and hotfix reviews run it once through ordinary checks. There is no separate extended job, scheduled compilation run, or extra Cookiecutter flag.

Each row runs `build-rust -- --target <triple>` with stable Rust, the locked workspace, the release profile, and default features, building `rust/core/Cargo.toml`.

| Cargo target | GitHub | GitLab.com Free | Bitbucket Cloud Free | Target tools |
| --- | --- | --- | --- | --- |
| `x86_64-unknown-linux-gnu` | `linux-x64` (**active**) | `linux-x64` (**active**) | `linux-x64` (**active**) | GNU x64 |
| `x86_64-unknown-linux-musl` | `linux-x64` (**active**) | `linux-x64` (**active**) | `linux-x64` (**active**) | musl x64 |
| `aarch64-unknown-linux-gnu` | `linux-arm64` (**active**) | `linux-arm64` (**active**) | `linux-x64` cross (**active**) | GNU ARM64 |
| `aarch64-unknown-linux-musl` | `linux-arm64` (**active**) | `linux-arm64` (**active**) | `linux-x64` cross (**active**) | musl ARM64 |
| `x86_64-pc-windows-msvc` | `windows-x64` (**active**) | `windows-x64` (**active**) | `windows-x64` (**opt-in**) | MSVC x64 |
| `i686-pc-windows-msvc` | `windows-x64` (**active**) | `windows-x64` (**active**) | `windows-x64` (**opt-in**) | MSVC x86 |
| `x86_64-apple-darwin` | `macos-x64` (**active**) | `macos-arm64` cross (**opt-in**) | `macos-arm64` cross (**opt-in**) | Xcode and macOS SDK for Intel |
| `aarch64-apple-darwin` | `macos-arm64` (**active**) | `macos-arm64` (**opt-in**) | `macos-arm64` (**opt-in**) | Xcode and macOS SDK for ARM64 |

Bitbucket cross-compiles ARM64 Linux on `linux-x64` so all four Linux targets run on Free-tier runners. When a Bitbucket maintainer enables `linux-arm64`, both ARM64 rows can switch to native compilation. See the Rust guides for [cross-compilation](https://rust-lang.github.io/rustup/cross-compilation.html), [macOS](https://doc.rust-lang.org/rustc/platform-support/apple-darwin.html#cross-compilation-toolchains-and-c-code), and [Windows](https://doc.rust-lang.org/rustc/platform-support/windows-msvc.html#cross-compilation-toolchains-and-c-code).

### W0 · pure-Python release wheel (1 job on all providers)

| Case ID | Profile | Python | Backend | Output kind |
| --- | --- | --- | --- | --- |
| `python-any-py314` | `linux-x64` | `3.14` | setuptools | Universal wheel for the default pure-Python project |

### W3 · Maturin abi3 release wheels

| Case ID | Profile | Cargo target | Build Python | Local smoke Pythons | GitHub | GitLab Free | Bitbucket Free |
| --- | --- | --- | --- | --- | :---: | :---: | :---: |
| `linux-x64-abi3` | `linux-x64` | `x86_64-unknown-linux-gnu` | `3.10` | `3.10`, `3.14` | Active | Active | Active |
| `linux-arm64-abi3` | `linux-arm64` | `aarch64-unknown-linux-gnu` | `3.10` | `3.10`, `3.14` | Active | Active | Opt-in |
| `windows-x64-abi3` | `windows-x64` | `x86_64-pc-windows-msvc` | `3.10` | `3.10`, `3.14` | Active | Active | Opt-in |
| `macos-arm64-abi3` | `macos-arm64` | `aarch64-apple-darwin` | `3.10` | `3.10`, `3.14` | Active | Opt-in | Opt-in |
| `macos-x64-abi3` | `macos-x64` | `x86_64-apple-darwin` | `3.10` | `3.10`, `3.14` | Active | Opt-in | Opt-in |

### WP · Maturin CPython release wheels

Render one row per active platform × configured Python version (`3.10`, `3.11`, `3.12`, `3.13`, `3.14`):

| Platform family | Profile | Cargo target | Active on | Rows (default `n = 5`) | Case ID pattern |
| --- | --- | --- | --- | ---: | --- |
| Linux x64 | `linux-x64` | `x86_64-unknown-linux-gnu` | GitHub, GitLab Free, Bitbucket Free | 5 | `linux-x64-py310` … `linux-x64-py314` |
| Linux ARM64 | `linux-arm64` | `aarch64-unknown-linux-gnu` | GitHub, GitLab Free (Bitbucket opt-in) | 5 | `linux-arm64-py310` … `linux-arm64-py314` |
| Windows x64 | `windows-x64` | `x86_64-pc-windows-msvc` | GitHub, GitLab Free (Bitbucket opt-in) | 5 | `windows-x64-py310` … `windows-x64-py314` |
| macOS ARM64 | `macos-arm64` | `aarch64-apple-darwin` | GitHub (GitLab, Bitbucket opt-in) | 5 | `macos-arm64-py310` … `macos-arm64-py314` |
| macOS Intel | `macos-x64` | `x86_64-apple-darwin` | GitHub (GitLab, Bitbucket opt-in) | 5 | `macos-x64-py310` … `macos-x64-py314` |

Render W0 (single combined build+bundle job for pure Python) or one of W3/WP (multi-OS matrix for Maturin). Each producer runs an isolated consumer smoke test (`uv run --isolated --no-project --reinstall-package <project> --with <artifact> python -I -c "import ..."`) locally on its compatible runner before uploading its distribution. W3 checks both the distinct minimum and maximum configured interpreters (deduplicated to one check when `min == max`). W0 and WP each run one check on their target interpreter. The sdist smoke test runs on Linux x64 with the minimum configured Python and, for Maturin, stable Rust.

## 5. Everyday jobs

All jobs start from the chosen checkout and the locked launcher. CI invokes leaf sessions explicitly. Nox tags (`-t format`, `-t lint`, `-t type`, `-t quality`, `-t test coverage`, `-t security`, `-t build`) and parametrized session names (`-s test-python`, `-s typecheck-python`) provide local shortcuts.

| Job | Matrix | Nox selection after `-s` | Inputs and observable result |
| --- | --- | --- | --- |
| `lint-python` | S | `format-python -- --check` then `lint-python` | Python sources, scripts, tests, `.ruff.toml` → Ruff diagnostics. Leave files untouched |
| `typecheck-python` | T | `typecheck-python-<version>` | `pyrightconfig.json`, sources, stubs, tests, and imports → Basedpyright diagnostics for that exact version |
| `test-python` | P | `test-python-<version> -- --report-dir tests/results/python/<case>` | Installed package, `tests/`, and `.coveragerc` with `--cov-fail-under=0` → `junit.xml`, `coverage.xml`, `coverage.data` |
| `coverage` | S (after P) | `coverage -- --data-dir tests/results/python` | All `coverage.data` files from P + `.coveragerc` → combined `coverage combine`, `coverage report` enforcing `.coveragerc`'s `fail_under` (`100` by default), plus combined `coverage.xml` and `coverage-html/` |
| `security-python-source` | S | `security-python` | `src/<package_name>/` and `bandit.yml` → Bandit diagnostics |
| `audit-python` | S | `audit-python` | Locked application and tooling dependencies (`dev`, `automation`, `docs` groups) → `pip-audit` findings |
| `build-docs` | S | `build-docs` | `docs/conf.py`, docs sources, `docs` group, and importable package → `docs/_build/html/` as `docs-html` |
| `lint-rust` | S | `format-rust -- --check` then `lint-rust` | Rust workspace and binding interpreter → `rustfmt --check` and Clippy (`--locked --workspace --all-targets -- -D warnings`) |
| `test-rust` | R stable | `test-rust` | Locked core and binding, selected Python → Cargo test results on active platforms |
| `test-rust-msrv` | R minimum | `test-rust-msrv` | Same tests on the minimum supported Rust version (`rust_version`) |
| `audit-rust` | S | `audit-rust` | `rust/Cargo.lock` and RustSec database → `cargo audit` findings |
| `build-rust` | C | `build-rust -- --target <triple>` | Core source, lock, target, and linker → `rust/target/<triple>/release/` in that job |

Each `test-python` row writes `junit.xml`, `coverage.xml`, and `coverage.data` inside `tests/results/python/<case>/`, setting `COVERAGE_FILE` to that `coverage.data` path and starting clean per row. A visible filename avoids [GitHub's hidden-file exclusion](https://github.com/actions/upload-artifact#uploading-hidden-files). Preserve reports after a test failure without turning the job green.

Enforcing coverage in the combined `coverage` job (rather than per matrix row) allows OS-specific and Python-version-specific branches (`if sys.platform == "win32":`, `if sys.version_info >= (3, 11):`) to reach 100% combined coverage without failing individual rows. `.coveragerc` retains `[paths]` normalization so Windows, macOS, and Linux paths combine cleanly.

`typecheck-rust` exposes `cargo check` locally and participates in the `type` and `quality` tags (`nox -t type`, `nox -t quality`). CI relies on Clippy in `lint-rust` rather than running a duplicate Rust check job.

## 6. GitHub Actions

Under `.github/workflows/`, generate the eight common workflows and the four Rust workflows when `add_rust_extension` is `true`. Development means `pull_request`, `push` to `main` or `develop`, and `workflow_dispatch`.

| Workflow file | When | Jobs and matrix | Saved outputs |
| --- | --- | --- | --- |
| `lint-python.yml` | Development | `lint-python` (S) | Status |
| `typecheck-python.yml` | Development | `typecheck-python` (T) | Status per interpreter |
| `test-python.yml` | Development | `test-python` (P) → `coverage` (S) | `tests-python-<case>`, `coverage-report` |
| `security-python.yml` | Development and weekly | `security-python-source` (S, development only), `audit-python` (S) | Two independent statuses on development runs |
| `build-docs.yml` | Development | `build-docs` (S) | `docs-html` |
| `lint-rust.yml` | Development with Rust | `lint-rust` (S) | Status |
| `test-rust.yml` | Development with Rust | `test-rust` (3) and `test-rust-msrv` (1) | Four statuses |
| `security-rust.yml` | Development and weekly with Rust | `audit-rust` (S) | Status |
| `build-rust.yml` | Development with Rust | `build-rust` (C, all 8 targets) | Status per target |
| `release-check.yml` | PR into `main` from `release/*` or `hotfix/*` | `release-check`, `build` call, `release-notes`, public `check-rust-semver` | Review bundle, individual artifacts, notes, and statuses |
| `release-build.yml` | `workflow_call` only | `build-python-sdist`, `build-python-wheel` (W), public `package-rust`, `release-bundle` | [Build outputs](#7-release-flow) |
| `release-publish.yml` | Tag push matching `v*` | `release-check-tag`, `build` call, `release-notes`, public `check-rust-semver`, stable-only `publish-python`, stable-only public `publish-rust`, `release-page` | Registry releases (stable) and GitHub Release (`--prerelease` on `-rc`) |

Use `pull_request.branches: [main]` and check `startsWith(github.head_ref, 'release/') || startsWith(github.head_ref, 'hotfix/')` on jobs in `release-check.yml`. Review and tag callers pass two required inputs to `release-build.yml`:

| Input | Review caller | Tag caller |
| --- | --- | --- |
| `ref` | `github.event.pull_request.head.sha` | `github.sha` |
| `artifact-prefix` | `review` | `release` |

`release-build.yml` needs no secrets or registry access. Keep all publication jobs in `release-publish.yml`, and register that filename with PyPI and (when enabled) crates.io.

| Jobs | Environment | Permissions and setup |
| --- | --- | --- |
| All ordinary, check, and build jobs | None | `contents: read` |
| `publish-python` (stable tags only) | `pypi` | `contents: read` and `id-token: write`; `uv publish --trusted-publishing always` |
| Public `publish-rust` (stable tags only) | `crates-io` | `contents: read` and `id-token: write`; [crates.io authentication action](https://github.com/rust-lang/crates-io-auth-action) |
| `release-page` (stable and `-rc` tags) | None | `contents: write` to create the GitHub Release (`--prerelease` for `-rc`) with `release-notes.md` and `release-bundle/python/*` |

On stable tags, `release-page` waits for `publish-python` (and `publish-rust` when enabled) to succeed. On `-rc` tags, `publish-python` and `publish-rust` are skipped, and `release-page` runs as soon as `build`, `release-notes`, and any public `check-rust-semver` succeed (using `if: always() && !failure() && !cancelled()` or explicit dependency check so skipped publishers do not block an RC prerelease page).

Use a per-PR concurrency group with `cancel-in-progress: true` for reviews. Use a per-tag group `release-publish-${{ github.ref_name }}` with `cancel-in-progress: false` for publication.

## 7. Release flow

### What happens before and after CI

| Owner | Operation | Reads | Writes or hands off |
| --- | --- | --- | --- |
| Maintainer | `release-preview` on `develop` (or on `hotfix/*` after committing the hotfix) | Clean checkout, full history, existing release tags, `.cz.toml` | Proposed version and notes for inspection |
| Maintainer | Run `release-prepare` on up-to-date `develop` (or on `hotfix/*` after committing the hotfix on a branch from `main`) | Clean tree, up-to-date `origin` refs when configured, `main` backmerged into `develop`, and chosen increment/`--prerelease rc`/version | Creates `release/<version>` from `develop` (or commits on `hotfix/*`), updates Python metadata, `uv.lock`, `CHANGELOG.md`, and (for Maturin) `rust/Cargo.toml` and `rust/Cargo.lock`, stages only those files, and commits `chore(release): v<version>` |
| Maintainer | Review the release commit, push the branch, and open a PR/MR into `main` | Committed release files and successful `release-check` | Exact source commit for the review build |
| Maintainer after merge | `release-tag` on the merged `main` commit after ordinary checks pass | Prepared version, merged `main`, and full history | Annotated local `v<version>` (or `v<version>-rc.N`). Pushing this tag starts `release-publish` |
| Maintainer after publication | Open a `main` → `develop` backmerge | Released tag and merged version files | Tag reachable from `develop` before the next release |

Commitizen calculates the version once inside `scripts/release.py prepare`, updates Python metadata/lockfile/changelog (and refreshes `rust/Cargo.lock` + verifies `cargo metadata` on Maturin projects), and stages and commits only those release-owned files as `chore(release): v<version>` without `--no-verify` or pushing. Any partial update on failure stays available for inspection without destructive rollbacks. CI never bumps a version or creates another tag.

### Review and tag builds

`release-check` runs for a release or hotfix review. On a tag push, `release-check -- --tag <tag>` adds annotated-tag, tag-format (`vX.Y.Z` or `vX.Y.Z-rc.N`), target-SHA, version-agreement, and `origin/main`-ancestry validation in the same session. Build everything from the chosen SHA. A review bundle is for inspection; tag runs always build fresh from the merged and tagged commit.

```mermaid
flowchart TD
  E["Release/hotfix review or v* tag"] --> C["Check selected commit and version"]
  C --> S["Build and smoke-test sdist"]
  C --> W["Build and smoke-test each active wheel"]
  C --> N["Render release notes"]
  C --> V["Check public Rust API (public core)"]
  C --> R["Package Rust core (public core)"]
  S --> B["Assemble release bundle"]
  W --> B
  B --> D["Ready for review, RC prerelease, or publication"]
  N --> D
  V --> D
  R --> D
```

The two public Rust nodes disappear for pure Python and private cores.

| Job and matrix | Required predecessor | Local operation and inputs | Result |
| --- | --- | --- | --- |
| `release-check` · S | Review event | `release-check` validates `.cz.toml`, `pyproject.toml`, `CHANGELOG.md`, locks, and applicable Cargo metadata | Consistent committed version or a failure naming the mismatch |
| `release-check-tag` · S | Tag event | `release-check -- --tag <tag>` also validates annotated tag, `vX.Y.Z` or `vX.Y.Z-rc.N` spelling, target SHA, version match, and `origin/main` ancestry | Accepted tag (and stable vs RC classification) or stop |
| `release-notes` · S | Selected check | `release-notes -- <version> release-notes.md` extracts notes for the prepared version | `release-notes.md` as `<prefix>-notes` |
| `check-rust-semver` · S | Selected check, public only | `check-rust-semver` compares the core API against the latest published stable release | Compatibility status. A confirmed first release with no stable baseline skips comparison. Registry transport or schema errors fail |
| `package-rust` · S | Selected check, public only | `package-rust` runs `cargo package --locked` on `rust/core/Cargo.toml` | `rust/target/package/<rust_project_name>-<version>.crate` as `<prefix>-crate` |
| `build-python-sdist` · S | Selected check | `build-python-sdist -- --out-dir dist/sdist` builds and smoke-tests the sdist on the minimum Python | One `dist/sdist/*.tar.gz` as `<prefix>-sdist` |
| `build-python-wheel` · W0, W3, or WP | Selected check | `build-python-wheel -- --python <version> --out-dir dist/wheels/<wheel-case>` plus `--target <triple>` for Maturin builds and smoke-tests the wheel on its target Python(s) | One `dist/wheels/<wheel-case>/*.whl` as `<prefix>-wheel-<wheel-case>` |
| `release-bundle` · S | Sdist and all active W rows (or combined with build for pure Python) | `release-bundle` collects sdist + built wheels, verifies unique names and version match, runs `twine check --strict`, writes unchanged files + checksums | `release-bundle/python/` and `release-bundle/SHA256SUMS` as `<prefix>-bundle` |

### Local file operations

1. **Build and smoke-test distributions.** Start each producer with an empty output directory. Use `setuptools` through `uv build` for pure Python and locked `maturin` (with `--zig` and `manylinux2014` on Linux) for native wheels. Install into an isolated temporary `uv` environment outside the checkout via `uv run --isolated --no-project --reinstall-package <project_name> --with <artifact>` (building the sdist in isolation when testing `.tar.gz`), then import `<package_name>` and, when present, `<package_name>._native` under `python -I`.
2. **Assemble the verified bundle.** `release-bundle` collects the sdist and all built wheels under `dist/wheels`, rejects missing or duplicate files, verifies project and version agreement against Commitizen, and runs `twine check --strict`. Copy the unchanged files into `release-bundle/python/` and record SHA-256 digests in `release-bundle/SHA256SUMS`. Keep checksums, notes, and `.crate` archives outside `release-bundle/python/`.
3. **Optional TestPyPI rehearsal.** TestPyPI is not a mandatory CI gate (per [ADR 0003](../{{cookiecutter.project_name}}/docs/decisions/0003-provider-neutral-tag-releases.md)). Maintainers who want an explicit index rehearsal can run `nox -s publish-python -- --index testpypi release-bundle/python/*` locally.

### Publication from a tag

```mermaid
flowchart TD
  B["Tag build, smoke tests, bundle, notes, and applicable Rust checks passed"] --> G{"Stable tag or -rc tag?"}
  G -- "Stable (vX.Y.Z)" --> P["Publish release-bundle/python/* to PyPI"]
  G -- "Stable (vX.Y.Z) + public Rust" --> R["Publish Rust core to crates.io"]
  P --> F["Create provider release page (GitHub / GitLab)"]
  R --> F
  G -- "RC (vX.Y.Z-rc.N)" --> RC["Create prerelease page (GitHub / GitLab) or retain tag artifacts (Bitbucket)"]
```

| Job | Runs on | Requires | Inputs and operation | Output |
| --- | --- | --- | --- | --- |
| `publish-python` · S | Stable `vX.Y.Z` only | Tag build/bundle, notes, and any public Rust checks | `publish-python -- --index pypi release-bundle/python/*` | `https://pypi.org/project/<project_name>/<version>/` |
| `publish-rust` · S | Stable `vX.Y.Z` only, public core | Same prerequisites | `publish-rust` invokes `cargo publish --locked` from the clean tagged checkout | `https://crates.io/crates/<rust_project_name>/<version>` |
| `release-page` · S | Stable and `-rc` tags (GitHub, GitLab) | Stable: all configured publishers + notes. RC: bundle + notes (+ semver if public) | Existing tag, `release-notes.md`, registry links, and (GitHub) `release-bundle/python/*` | GitHub Release (`--prerelease` on `-rc`) or GitLab Release |

Production publishers run independently after build validation passes because the Python binding uses its workspace core by path. [Cargo publishes from source](https://doc.rust-lang.org/cargo/commands/cargo-publish.html); the retained `.crate` verifies packaging and supports inspection.

| Destination | Upload endpoint | GitHub auth | GitLab auth | Bitbucket auth |
| --- | --- | --- | --- | --- |
| PyPI | `https://upload.pypi.org/legacy/` | OIDC (`pypi` environment, `--trusted-publishing always`) | OIDC on GitLab.com (`PYPI_ID_TOKEN`, `aud: pypi`) or masked+protected `UV_PUBLISH_TOKEN` (`pypi` environment, `--trusted-publishing automatic`) | Secured `UV_PUBLISH_TOKEN` (`pypi` deployment environment) |
| crates.io (public core) | `crates-io` registry | OIDC (`crates-io` environment, `crates-io-auth-action@v1`) | GitLab.com OIDC when configured or masked+protected crate-scoped `CARGO_REGISTRY_TOKEN` (`crates-io` environment) | Secured crate-scoped `CARGO_REGISTRY_TOKEN` (`crates-io` deployment environment) |
| TestPyPI (optional local rehearsal) | `https://test.pypi.org/legacy/` | Local `UV_PUBLISH_TOKEN` | Local `UV_PUBLISH_TOKEN` | Local `UV_PUBLISH_TOKEN` |

**First public crate bootstrap (one-time setup).** Unlike PyPI's pending trusted publishers, crates.io requires a crate to exist before configuring Trusted Publishing. Before tagging the first release (`v0.1.0`) of a project with `publish_rust_package = true`, the maintainer runs a documented one-time local `0.0.0` bootstrap publish with a short-lived crates.io token, immediately revokes that token, and configures Trusted Publishing (or a crate-scoped token on Bitbucket/self-managed GitLab). Every real release (`v0.1.0` onward) then runs the standard CI path with no special-case workflow logic.

### Trace one wheel

For `v1.2.3` with the default GitHub `abi3` project, `macos-arm64-abi3` builds one wheel on Apple Silicon with Python `3.10`. Let `<wheel>` be the filename emitted by Maturin.

| Step | Selected input | What the next step receives |
| --- | --- | --- |
| Produce | Tagged SHA, `aarch64-apple-darwin`, `3.10` | `dist/wheels/macos-arm64-abi3/<wheel>` in `release-wheel-macos-arm64-abi3`, smoke-tested in isolated `3.10` and `3.14` environments |
| Collect | That file plus the four other active wheel cases and the sdist | `release-bundle/python/<wheel>` and its SHA-256 entry in `release-bundle/SHA256SUMS` |
| Publish | All six files from `release-bundle/python/` | `https://pypi.org/project/<project_name>/1.2.3/` |
| Release page | Same `release-bundle/python/` and `release-notes.md` | GitHub Release `v1.2.3` with notes and all six Python distribution files attached |

## 8. GitLab CI

`.gitlab-ci.yml` owns `workflow:rules`, the stage list, and local includes under `.gitlab/ci/`. Keep jobs in one pipeline and select Rust includes at render time.

| File | Jobs or definitions | Stage and notes |
| --- | --- | --- |
| `.gitlab-ci.yml` | Route MRs, branch pushes, schedules, manual runs, and pushed `v*` tags | `PIPELINE_TASK` selects `development` or `security` for manual or scheduled runs only |
| `.gitlab/ci/runners.yml` | Hidden templates `.linux-x64`, `.linux-arm64`, `.windows-x64` active; `.macos-arm64` (paid/OSS) and `.macos-x64` (self-hosted) commented opt-in | No shared Docker image on Windows or macOS VM runners |
| `.gitlab/ci/lint-python.yml` | `lint-python` (S) | `check` |
| `.gitlab/ci/typecheck-python.yml` | `typecheck-python` (T) | `check` |
| `.gitlab/ci/test-python.yml` | `test-python-linux` (5), `test-python-windows` (1), commented `test-python-macos`, then `coverage` (S) | `check` → `report`. Register JUnit and combined Cobertura reports |
| `.gitlab/ci/security-python.yml` | `security-python-source` and `audit-python` (S) | `check`. Only `audit-python` runs on the security schedule |
| `.gitlab/ci/build-docs.yml` | `build-docs` (S) | `check`. Retain `docs-html` |
| `.gitlab/ci/lint-rust.yml` | `lint-rust` (S) | `check`, Rust only |
| `.gitlab/ci/test-rust.yml` | `test-rust-linux`, `test-rust-windows`, `test-rust-msrv`, commented `test-rust-macos` | `check`, Rust only |
| `.gitlab/ci/security-rust.yml` | `audit-rust` (S) | `check`, Rust only, including the audit schedule |
| `.gitlab/ci/build-rust.yml` | `build-rust` (6 active Linux/Windows targets; 2 commented Darwin targets) | `check`, Rust only |
| `.gitlab/ci/release-check.yml` | `release-check` (MR from `release/*` or `hotfix/*` → `main`) or `release-check-tag` (`v*`), public `check-rust-semver` | `check` for metadata/tag validation, `build` for public API check |
| `.gitlab/ci/release-build.yml` | `build-python-sdist`, active `build-python-wheel` jobs (commented macOS opt-ins), public `package-rust`, `release-notes`, `release-bundle` | `build` → `bundle` |
| `.gitlab/ci/release-publish.yml` | Stable-only `publish-python` and public `publish-rust`; stable + RC `release-page` | `publish` → `release`, only on pushed `v*` tags |

Use `CI_PIPELINE_SOURCE == "merge_request_event"` with `$CI_MERGE_REQUEST_TARGET_BRANCH_NAME == "main"` and `$CI_MERGE_REQUEST_SOURCE_BRANCH_NAME =~ /^(release|hotfix)\//` for release reviews. Use `CI_COMMIT_TAG =~ /^v/` on push events for tag pipelines (never on schedules). Configure the weekly security schedule in project settings on `main` with `PIPELINE_TASK=security`.

### Publication configuration on GitLab

Tag publication runs automatically on `v*` tags without a separate `GITLAB_RELEASE_ENABLED` gate:

- **PyPI (`publish-python`):** Runs on stable `v*` tags under `environment: pypi` with a per-tag `resource_group` and `id_tokens: PYPI_ID_TOKEN: aud: pypi`. `uv publish` (default `--trusted-publishing automatic`) exchanges `PYPI_ID_TOKEN` on GitLab.com automatically when `UV_PUBLISH_TOKEN` is unset, and uses a masked+protected `UV_PUBLISH_TOKEN` automatically on self-managed GitLab.
- **crates.io (`publish-rust`, public core only):** Runs on stable `v*` tags under `environment: crates-io` with a per-tag `resource_group`. Uses GitLab.com OIDC Trusted Publishing when configured, or a masked+protected crate-scoped `CARGO_REGISTRY_TOKEN` (supported on both GitLab.com and self-managed GitLab).
- **GitLab Release (`release-page`):** Runs on both stable and `-rc` tags using GitLab's native `release:` block with `release-notes.md` and registry links.
- **Native runner opt-in:** Projects needing prebuilt macOS wheels uncomment `.macos-arm64` / `.macos-x64`, the matching wheel jobs, and their entries in `release-bundle`'s expected case list.

## 9. Bitbucket Pipelines

Render one `bitbucket-pipelines.yml` with reusable step definitions. A release or hotfix PR starts the ordinary PR pipeline and a separate read-only `release-review` pipeline.

| Block | Selection | Steps and outputs |
| --- | --- | --- |
| `definitions.caches` | Python and Rust downloads | Key caches by lockfile, OS, architecture, and toolchain. Never transport releases through a cache |
| `definitions.steps` for Python | All projects | `lint-python`, `typecheck-python-<version>`, `test-python-<case>` (5 active Linux + commented macOS/Windows), `coverage`, `security-python-source`, `audit-python`, `build-docs` |
| `definitions.steps` for Rust | Rust only | `lint-rust`, `test-rust-linux` (+ commented macOS/Windows), `test-rust-msrv`, `audit-rust`, and `build-rust-<target>` (4 active Linux targets + commented Windows/Darwin) |
| `definitions.steps` for releases | Review and tag | `release-check`, `release-check-tag`, `build-python-sdist`, active `build-python-wheel-<case>` (+ commented opt-ins), `release-notes`, `release-bundle`, stable `publish-python` (`deployment: pypi`), public `check-rust-semver`, `package-rust`, stable public `publish-rust` (`deployment: crates-io`) |
| `pipelines.pull-requests.'release/*'` and `'hotfix/*'` | Release/hotfix PRs (release steps check `$BITBUCKET_PR_DESTINATION_BRANCH == "main"`) | Ordinary steps → `coverage` → `release-check` → parallel producers, notes, and public API check → `release-bundle` |
| `pipelines.pull-requests.'**'` | All other eligible PRs | Parallel ordinary steps → `coverage` |
| `pipelines.custom.release-review` | Manual inspection | `release-check` → parallel producers, notes, and public API check → `release-bundle` |
| `pipelines.branches.main` and `pipelines.branches.develop` | Branch push | Parallel ordinary steps → `coverage` |
| `pipelines.tags.'v*-rc*'` and `'v*'` | Pushed tag | `release-check-tag` → parallel producers, notes, and public API check → `release-bundle` → stable-only `publish-python` (and optional `publish-rust` in parallel) |
| `pipelines.custom.development` | Manual | Same ordinary steps → `coverage` |
| `pipelines.custom.security` | Manual or scheduled | `audit-python` (and optional `audit-rust` in parallel) |

Bitbucket Cloud matches the first matching `pull-requests` and `tags` glob (`'release/*'` / `'hotfix/*'` before `'**'`; `'v*-rc*'` before `'v*'`), and release steps inside PR pipelines skip cleanly when `$BITBUCKET_PR_DESTINATION_BRANCH` is not `main`. Configure the weekly schedule against `custom: security` on `main` in the Monday 06:00 UTC window.

### Publication configuration on Bitbucket

Bitbucket Cloud is not accepted as an OIDC Trusted Publisher by PyPI or crates.io. Automated publication therefore uses protected Bitbucket Deployment environments so registry credentials never appear in pull-request pipelines:

- **PyPI (`publish-python`):** Runs under `deployment: pypi` on stable `v*` tags using a secured, project-scoped `UV_PUBLISH_TOKEN`.
- **crates.io (`publish-rust`, public core only):** Runs under `deployment: crates-io` on stable `v*` tags using a secured, crate-scoped `CARGO_REGISTRY_TOKEN`.
- **Release candidates (`v*-rc*`):** `publish-python` and `publish-rust` detect the RC tag and exit cleanly without uploading (or use a separate `tags` glob: `'v*-rc*'` without publish steps and `'v*'` for stable tags — check Bitbucket glob precedence during implementation so `-rc` tags never reach deployment steps at all).
- **Step budget:** Under Free-tier defaults, even a CPython public-core tag pipeline uses only 13 steps; with all five platforms uncommented, it uses 33 steps — well below Bitbucket's [100-step pipeline limit](https://support.atlassian.com/bitbucket-cloud/docs/parallel-step-options/).

## 10. Read the Docs

Keep `.readthedocs.yml` for all three providers. A connected project gets one HTML build per documentation version. The ordinary CI `build-docs` job stays useful even without a Read the Docs account.

| Service step | Input | Operation and result |
| --- | --- | --- |
| Checkout | Service-selected revision | `latest` tracks `main`, `stable` tracks the newest enabled stable release, PR previews depend on service settings |
| `build.os` and `build.tools` | `ubuntu-24.04` and Python `3.14` (`max_python_version`) | Install `uv`, plus stable Rust and native prerequisites for Maturin |
| `build.jobs` | `pyproject.toml`, `uv.lock`, `automation` and `docs` groups | Prepare the locked launcher and importable project |
| `build.jobs.build.html` | `docs/` and `docs/conf.py` | `build-docs -- --out-dir "$READTHEDOCS_OUTPUT/html"` produces `$READTHEDOCS_OUTPUT/html/index.html` and assets |
| Hosting | HTML output | Public project/version URL assigned by the service |

The normal local destination remains `docs/_build/html/`. Share one `docs` dependency group and one Sphinx build with warnings treated as errors. Retire `docs/requirements.txt` when switching to [Read the Docs build jobs](https://docs.readthedocs.com/platform/stable/config-file/v2.html#build-jobs).

## 11. Dependency updates

GitHub renders `.github/dependabot.yml`. Configure weekly version-update PRs for Monday 07:00 UTC targeting `develop`, without auto-merge. Ordinary checks run on each PR.

| Ecosystem | Directory | Inputs → result | Included for |
| --- | --- | --- | --- |
| `github-actions` | `/` | Workflow action references → version updates | All GitHub projects |
| `uv` | `/` | `pyproject.toml` and `uv.lock` → dependency and lock updates | All GitHub projects |
| `cargo` | `/rust` | Workspace manifests and `rust/Cargo.lock` → Cargo updates | GitHub with Rust |
| `pre-commit` | `/` | `.pre-commit-config.yaml` → hook revisions | All GitHub projects |

Remove old `pip` Dependabot entries once root `uv` groups own all Python tools. GitLab and Bitbucket keep the weekly audit schedule.

## 12. Artifact transfer and recovery

| Artifact or local result | Path after download or creation | Consumers | Requested lifetime |
| --- | --- | --- | --- |
| `tests-python-<case>` | `tests/results/python/<case>/{junit.xml,coverage.xml,coverage.data}` | Combined `coverage` job, CI test views | 7 days |
| `coverage-report` | `coverage.xml`, `coverage-html/` | Maintainers, GitLab Cobertura view | 7 days |
| `docs-html` | `docs/_build/html/` | Preview download | 7 days |
| `<prefix>-sdist` | `dist/sdist/*.tar.gz` | Bundle assembly, inspection | 14 days |
| `<prefix>-wheel-<wheel-case>` | `dist/wheels/<wheel-case>/*.whl` | Bundle assembly, inspection | 14 days |
| `<prefix>-bundle` | `release-bundle/python/*` and `release-bundle/SHA256SUMS` | `publish-python`, GitHub `release-page`, recovery/inspection | 14 days |
| `<prefix>-crate` | `rust/target/package/<rust_project_name>-<version>.crate` | Inspection of verified Cargo archive | 14 days |
| `<prefix>-notes` | `release-notes.md` | Provider release page, inspection | 14 days |
| Compiled core | `rust/target/<target>/release/` | Cargo build result | Current job or matching cache |
| Environments | `.venv/`, `.nox/` | Current job only | Never required by a later job |

**GitHub.** Upload each case under its own artifact name. Download the sdist into `dist/sdist/` and each wheel artifact into `dist/wheels/<wheel-case>/` before running `release-bundle`. Never flatten unrelated `release-*` artifacts by wildcard. Upload `release-bundle/` once and download it by exact name in `publish-python` and `release-page`.

**GitLab.** Retain project-relative paths and name each producer explicitly in `needs` on `release-bundle`. Downstream `publish-python` depends only on `release-bundle`, staying well below GitLab's `needs` limit even for 25 CPython wheels.

**Bitbucket.** Keep paths distinct across parallel producers. Pass `release-bundle/` to `publish-python`. Note Bitbucket's [14-day retention and 1 GB artifact limit](https://support.atlassian.com/bitbucket-cloud/docs/use-artifacts-in-steps/).

### When a release stops

| Last completed operation | What to retain | Recovery boundary |
| --- | --- | --- |
| Review or build, no upload | Commit, logs, and failed case | Fix source or environment. A source change needs a fresh review and a new version/tag if a tag was already pushed |
| Some PyPI files uploaded | Original tag SHA, run ID, full `release-bundle`, and `SHA256SUMS` | Compare existing registry filenames and hashes against `SHA256SUMS`. Resume with identical bytes and send only missing files. Stop on a mismatch or lost evidence. Never apply unconditional `--skip-existing` |
| One production registry succeeded | Same inputs and confirmed registry result | Complete only the missing publication from the same tag (`publish-python` using the saved bundle, or `publish-rust` from the tagged commit). Do not repeat a successful publication |
| Release page creation failed | Published versions, `release-notes.md`, and `release-bundle` | Create the release page for the existing tag without republishing packages |

The checksum list supports comparison and recovery. It is not signed provenance or an SBOM.

## 13. What changes when a project changes?

| Change | Edit or render | Keep independent |
| --- | --- | --- |
| Pure Python → Maturin | Add Rust job files, `rust/Cargo.lock`, and toolchain setup; select W3 or WP | Existing Python lint, test expectations, docs, and upload rules |
| Private → public core | Add `check-rust-semver`, `package-rust`, `publish-rust`, and `crates-io` environment/bootstrap | Native wheel cases and Python packaging commands |
| `abi3` → CPython | Change PyO3 features, W cases, and expected bundle cases together | Ordinary Python and Rust tests, registry destinations |
| Change Python bounds | Regenerate P, T, tooling version, binding floor, W, and sdist smoke Python | Platform choices and Rust core triples |
| Enable or drop a platform | Uncomment or remove its runner rows in P, R, C, W, and expected bundle cases | Other hosts; Rust core and Python wheel coverage remain separate choices |
| Change provider | Keep only the selected provider's files and setup instructions | Local Nox sessions, release version, relative artifact paths, and Read the Docs |

### Existing files and surfaces to reconcile during implementation

| Existing surface | Treatment |
| --- | --- |
| `AGENTS.md` in the **template repository** | Update the stale mandatory-TestPyPI and no-token-fallback clauses to match the settled decisions below |
| `hooks/post_gen_project.py` in the **template repository** | Remove unselected provider directories including `.gitlab/`. Extend Rust-only removal to `security-rust.yml` and the four Rust GitLab includes |
| `.github/workflows/release-publish-v2.yml` | Remove during implementation so only `release-publish.yml` owns tag publication |
| `.github/workflows/.python-version` | Replace with the rendered automation Python version |
| `.safety-policy.yml` | **Remove** — unused legacy PyUp Safety config superseded by `pip-audit` and `bandit` |
| `codecov.yml` | **Retain unchanged** for now; coverage badge decision is deferred |
| `.gitlab-ci.yml` existing `pages`, `build-python`, and `GITLAB_RELEASE_ENABLED` | Drop the Pages mirror (Read the Docs is the default; users wanting Pages can reuse `docs-html`), drop routine `main` distribution builds, and remove `GITLAB_RELEASE_ENABLED` so tag pushes publish automatically |
| `bitbucket-pipelines.yml` existing `default` | Limit routine pushes to `main` and `develop`; retain manual `development` runs |
| `noxfile.py` | Consolidate duplicate `build-python` and `build-rust` definitions, split sdist/wheel/crate builds, restore Rust MSRV and Windows DLL handling, implement `release-prepare`, `release-check` (with optional `--tag`), `release-bundle`, and combined `coverage`, and delegate release helpers to slim stdlib scripts |
| Current `tests-python`, `tests-rust`, `typecheck`, `security-*`, `release-start`/`rc`/`final` | Migrate to singular test sessions, `typecheck-python`/`typecheck-rust`, separated source/audit sessions, `release-preview`/`release-prepare`/`release-check`/`release-tag`/`release-notes`/`publish-python`, and `release-notes.md` |
| Generated `README.md`, `docs/releasing.md`, `ADR 0003`, and workflow tests | Update to record token fallback for non-OIDC providers, automated GitLab/Bitbucket tag publication, RC prerelease-page behavior, `hotfix/*` support, free-tier runner defaults, and `0.0.0` crates.io bootstrap |

## 14. Settled design decisions

| # | Decision | Settled direction |
| --- | --- | --- |
| 1 | **Rust core compilation matrix** | Run all active Rust core targets on ordinary PRs, release/hotfix PRs, `main`/`develop` pushes, and manual dispatches in one explicit `build-rust` matrix (8 on GitHub, 6 on GitLab Free, 4 on Bitbucket Free, with remaining targets in commented opt-in blocks). No extra Cookiecutter flag or scheduled build |
| 2 | **Full Python wheel matrix timing** | Run full wheel build + isolated smoke-test matrices strictly on `release/*` / `hotfix/*` PRs, `v*` tags, and manual dispatch. Ordinary PRs keep full multi-version Python tests, typechecks, and Rust checks |
| 3 | **Default cross-platform runners** | Enable only **free-tier hosted runners** by default on each provider (all 5 on GitHub; Linux x64/ARM64 + Windows x64 on GitLab.com; Linux x64 on Bitbucket Cloud). Render paid-tier hosted and self-hosted runners as ready-to-uncomment opt-in blocks |
| 4 | **Artifact transfer (`release-bundle`)** | Keep one `release-bundle` job validating the exact expected active wheel case list + sdist, running `twine check --strict`, and emitting unchanged files in `release-bundle/python/` plus `SHA256SUMS` |
| 5 | **Publication authority, TestPyPI, and provider parity** | Keep [ADR 0003](../{{cookiecutter.project_name}}/docs/decisions/0003-provider-neutral-tag-releases.md)'s decision: **TestPyPI is an optional local rehearsal**, not a mandatory tag-pipeline gate. Automate tag publication on **all three providers** — use OIDC Trusted Publishing where supported, and fall back to protected, scoped deployment tokens (`UV_PUBLISH_TOKEN`, `CARGO_REGISTRY_TOKEN`) where OIDC is unsupported rather than forcing manual releases. Use a documented one-time local `0.0.0` bootstrap for a project's first public crates.io release |
| 6 | **`hotfix/*` and release candidates (`-rc`)** | Support `hotfix/*` → `main` identically to `release/*` → `main` across all providers and Nox. On `vX.Y.Z-rc.N` tags, run the full build, smoke-test, and bundle flow and create a prerelease page (GitHub `--prerelease` / GitLab Release) or retain tag artifacts (Bitbucket) while skipping immutable PyPI/crates.io uploads |
| 7 | **Version-pinning and lockfiles** | Keep loose `>=` bounds in `pyproject.toml` (never constraining downstream consumers), lock dev/CI tools in `uv.lock` and workspace crates in `rust/Cargo.lock`, keep ambient tools (`uv`, `rustc` `stable` + MSRV, `cargo-audit`, `cargo-semver-checks`) unpinned locally, and use readable Action version tags + Dependabot + named runner images |
| 8 | **Coverage and legacy config files** | Enforce `.coveragerc`'s threshold on **combined coverage** in a dedicated `coverage` job after `test-python`. Remove `.safety-policy.yml`. Retain `codecov.yml` untouched for now |

### Implemented resolution details

- **GitLab `publish-rust`:** Defaults to a masked+protected, crate-scoped `CARGO_REGISTRY_TOKEN` in the `crates-io` environment (supporting both GitLab.com and self-managed GitLab), with GitLab.com OIDC documented as an opt-in alternative in `docs/releasing.md`.
- **Bitbucket `pipelines.tags` precedence:** Lists `'v*-rc*'` (no publish steps) ahead of `'v*'` (stable publish steps) so `-rc` tags never reach deployment steps.
- **Release helpers:** Implemented as compact stdlib-only scripts (`scripts/release.py`, `scripts/release-artifacts.py`, and `scripts/check-rust-semver.py` when publishing a public Rust crate, removed by `hooks/post_gen_project.py` otherwise) with zero third-party CLI dependencies (`typer` removed from `dev`). Sessions requiring `cz`, `twine`, or `maturin` run in isolated Nox venvs (`python=DEFAULT_PYTHON_VERSION`, synced with locked `dev`) so root `.venv` is never mutated, while pure-Python `build-python*`, `package-rust`, `check-rust-semver`, ambient sessions (`setup-*`, `doctor`, `build-container`, Cargo sessions), and standalone `uvx` CLI sessions (`format-python`, `lint-python`, `security-python`, `tox`) use `python=False`.
- **Release notes:** `release-notes` reads the single validated Commitizen-generated `## v<version> (` section from committed `CHANGELOG.md` so review PRs and tagged releases produce identical notes without triggering Commitizen's `--incremental` `NoRevisionError` on untagged commits.
- **Default tooling Python (`max_python_version`):** Single-version tooling sessions (`DEFAULT_PYTHON_VERSION`, `setup-venv.py`, `audit-python`, `build-docs`, `.readthedocs.yml`, and CI automation setups) use `max_python_version` so dev and docs dependencies (`docutils`, `filelock`, `soupsieve`) receive upstream security fixes and pass `pip-audit`, while `requires-python`, matrix tests/typechecks, `build-python-sdist`, and `abi3` wheel builds continue verifying `min_python_version` floor compatibility.
