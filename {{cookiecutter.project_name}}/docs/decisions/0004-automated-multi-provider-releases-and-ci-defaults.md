# Automated multi-provider releases and CI defaults

- Status: accepted
- Date: {% now 'utc', '%Y-%m-%d' %}
- Decision makers: project maintainers
- Consulted: contributors
- Informed: package users
- Amends: [ADR 0003](0003-provider-neutral-tag-releases.md)

## Context and problem statement

[ADR 0003](0003-provider-neutral-tag-releases.md) established Commitizen, Nox, and annotated `v*` tags as the provider-neutral release foundation, but left three practical gaps for generated projects:

1. **Manual publication on unsupported OIDC providers.** Refusing protected deployment tokens on Bitbucket Pipelines (and disabling GitLab publication behind `GITLAB_RELEASE_ENABLED` or when publishing a Rust crate) forced maintainers to publish manually, undermining CI/CD automation.
2. **Runner defaults across provider tiers.** Enabling paid-only or self-hosted runners by default broke fresh free-tier GitLab and Bitbucket repositories until maintainers edited their CI files.
3. **CI ergonomics and release completeness.** Individual matrix jobs failed per-row 100% coverage thresholds as soon as OS- or Python-version-specific branches existed, release builds lacked a single verified bundle with completeness and checksum checks, and `hotfix/*` branches and `-rc` tags lacked explicit CI routing.

## Decision drivers

- Automate tag-triggered publication on GitHub, GitLab, and Bitbucket rather than forcing manual uploads.
- Prefer short-lived OIDC Trusted Publishing wherever the provider and registry support it; allow scoped, protected deployment tokens where OIDC is unavailable.
- Keep fresh generated projects green on free-tier hosted runners on every supported provider while keeping paid-tier and self-hosted runners one uncomment away.
- Keep Python and optional Rust workflows and Nox sessions independently editable for Cruft updates.
- Keep `pyproject.toml` dependency bounds loose for downstream consumers while locking dev and CI environments via `uv.lock` and `rust/Cargo.lock`.
- Enforce cross-platform coverage on combined matrix results instead of failing individual rows on unreachable platform branches.

## Considered options

- Keep ADR 0003's OIDC-only restriction and manual release handoffs on Bitbucket and parts of GitLab.
- Automate tag publication on all three providers (OIDC where supported, scoped deployment token fallback elsewhere), default to free-tier hosted runners with commented opt-ins, add `release-bundle` + combined `coverage`, and define explicit `hotfix/*` and `-rc` routing.
- Reintroduce TestPyPI as a mandatory CI gate before production publication.

## Decision outcome

Chosen option: **Automate tag publication on all three providers with free-tier runner defaults, `release-bundle`, combined coverage, and explicit `hotfix/*` / `-rc` routing**.

### Key decisions

1. **Automated publication on all three providers (OIDC first, scoped token fallback).**
   - **GitHub Actions:** Uses OIDC Trusted Publishing for PyPI (`pypi` environment) and, when enabled, crates.io (`crates-io` environment).
   - **GitLab CI:** Publishes automatically on stable `v*` tags without a `GITLAB_RELEASE_ENABLED` gate. `publish-python` uses `uv publish --trusted-publishing automatic` with `id_tokens` (OIDC on GitLab.com, automatic fallback to masked+protected `UV_PUBLISH_TOKEN` on self-managed GitLab). Optional `publish-rust` uses a masked+protected, crate-scoped `CARGO_REGISTRY_TOKEN` in the `crates-io` environment (supporting both GitLab.com and self-managed GitLab).
   - **Bitbucket Pipelines:** Publishes automatically on stable `v*` tags using protected Bitbucket Deployments (`pypi` with secured `UV_PUBLISH_TOKEN`, optional `crates-io` with secured `CARGO_REGISTRY_TOKEN`).
   - **First crates.io publication:** Document a one-time local `0.0.0` bootstrap with a short-lived token (immediately revoked after configuring Trusted Publishing or a crate-scoped token), avoiding permanent special-case workflow logic.
   - **TestPyPI:** Remains an optional local rehearsal (`nox -s publish-python -- --index testpypi ...`), preserving ADR 0003 and uniform three-provider pipelines.

2. **Free-tier hosted runners active by default; paid and self-hosted runners commented opt-in.**
   - **GitHub (public repos):** All 5 platforms (`linux-x64`, `linux-arm64`, `macos-x64`, `macos-arm64`, `windows-x64`) and all 8 Rust core targets active by default.
   - **GitLab.com:** `linux-x64`, `linux-arm64`, and `windows-x64` active by default (6 of 8 Rust core targets); `macos-arm64` (paid/OSS hosted) and `macos-x64` (self-hosted) rendered as commented opt-in blocks.
   - **Bitbucket Cloud:** `linux-x64` active by default (4 of 8 Linux Rust core targets via native/cross compilation); `linux-arm64` (paid cloud/self-hosted) and Windows/macOS (self-hosted) rendered as commented opt-in blocks.

3. **Release matrix timing, `hotfix/*`, `-rc` tags, release notes, and `release-bundle`.**
   - Full Python wheel build and isolated smoke-test matrices run on `release/*` and `hotfix/*` reviews, `v*` tags, and manual dispatch; ordinary PRs keep full multi-version Python tests, typechecks, and active Rust core builds.
   - `release-prepare` validates a clean working tree, branch context (`develop` for releases or `hotfix/*` with commits ahead of `main` for hotfixes), `origin` freshness when configured, and `main` ancestry; resolves the next version once via `scripts/release.py prepare`; creates `release/<version>` when run from `develop`; updates Commitizen-managed version files (including `rust/Cargo.toml:version` on Maturin projects via `.cz.toml`), `uv.lock`, `CHANGELOG.md`, and (for Maturin) `rust/Cargo.lock`; and stages and commits only those release-owned files as `chore(release): v<version>` without pushing or running destructive rollbacks on failure.
   - `release-check` validates Commitizen metadata, `CHANGELOG.md`, and lockfiles, and accepts `--tag <tag>` to also validate annotated tag format, `HEAD` target, and `origin/main` ancestry in one session.
   - `release-notes` extracts the single validated Commitizen-generated `## v<version> (` section from committed `CHANGELOG.md` (amending ADR 0003's `cz changelog` invocation). This works identically on untagged `release/*` / `hotfix/*` PR reviews (where `cz changelog --incremental` fails with `NoRevisionError`) and tagged releases, while preserving reviewed edits made to `CHANGELOG.md`.
   - `release-bundle` collects the built sdist and all built wheels, verifies unique filenames plus project name and PEP 440 version agreement, runs `twine check --strict`, copies unchanged files into `release-bundle/python/`, and records SHA-256 digests in `release-bundle/SHA256SUMS`. Pure-Python CI builds, smoke-tests, and bundles both distributions in a single job, while Maturin projects keep separate multi-OS wheel matrix jobs before `release-bundle`.
   - `vX.Y.Z-rc.N` tags run the full build, smoke-test, and bundle flow and create a GitHub `--prerelease` / GitLab Release (or retain Bitbucket tag artifacts) while skipping PyPI and crates.io uploads.
   - Multi-step release helpers live in compact stdlib-only scripts with top-level rendered constants (`scripts/release.py`, `scripts/release-artifacts.py`, and `scripts/check-rust-semver.py` when publishing a public Rust crate) while thin tag and publication wrappers (`release-tag`, `publish-python`, `publish-rust`) run directly in `noxfile.py` (amending ADR 0003's `scripts/release_tools` package and `pyrightconfig.json` scope).

4. **Combined coverage and lockfile policy.**
   - `test-python` collects per-case `coverage.data` with `--cov-fail-under=0`; a dependent `coverage` job combines all matrix data files and enforces `.coveragerc`'s threshold on the combined result.
   - `pyproject.toml` keeps loose `>=` ranges so downstream consumers are never constrained; `uv.lock` and `rust/Cargo.lock` lock isolated Nox sessions (tests, typechecks, coverage, `pip-audit`, docs, pre-commit, and release operations) and Rust workspace crates; standalone static Python CLIs (`format-python`, `lint-python`, `security-python`, `tox`) run via `uvx` without per-session virtual environments (trade-off: `uvx` resolves current PyPI tool releases rather than `uv.lock`), while ambient tools (`uv`, `rustc` `stable` + MSRV, `cargo-audit`, `cargo-semver-checks`) stay unpinned locally.
   - Unused `.safety-policy.yml` is removed (superseded by `pip-audit` and `bandit`); `codecov.yml` stays unchanged pending a future badge decision.

### Consequences

- Good, because pushing a stable `v*` tag publishes automatically across GitHub, GitLab, and Bitbucket without forcing manual uploads.
- Good, because fresh repositories on free-tier GitHub, GitLab.com, and Bitbucket Cloud pass CI immediately without waiting for paid or self-hosted runners.
- Good, because `release-bundle` detects missing, duplicate, or mismatched artifacts before any registry upload and supplies `SHA256SUMS` for recovery inspection.
- Good, because combined coverage allows OS-specific and Python-version-specific code paths without disabling coverage enforcement.
- Good, because `hotfix/*` and `-rc` tags follow explicit, safe rules instead of failing or accidentally publishing prereleases to production indexes.
- Bad, because Bitbucket (and self-managed GitLab / GitLab `publish-rust` defaults) require maintainers to create, scope, protect, and rotate registry tokens.
- Bad, because GitLab Free and Bitbucket Free Maturin projects publish wheels only for active platforms plus the verified sdist until maintainers uncomment paid or self-hosted runner blocks; consumers on omitted platforms build from the sdist.
- Bad, because Bitbucket Cloud has no native Release page object and relies on the annotated tag, committed changelog, and 14-day tag pipeline artifacts.
- Neutral, because `SHA256SUMS` provides integrity verification for recovery, not signed provenance or an SBOM.

## More information

See [Releasing](../releasing.md) for provider setup, runner opt-in instructions, and recovery procedures.
