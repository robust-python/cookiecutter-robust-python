# Releasing

This project uses Commitizen as the version and changelog authority. Nox exposes the same validation, build, bundling, and publication commands locally and in CI. An annotated `v*` tag on a merged `main` commit triggers automated release publication across GitHub, GitLab, and Bitbucket.

Stable tags (`vX.Y.Z`) publish to PyPI{% if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %} and crates.io{% endif %}. Release candidate tags (`vX.Y.Z-rc.N`) run the full build, smoke-test, and bundle pipeline without publishing to immutable registries.

## Local interfaces

Run these commands through the locked automation launcher on every provider:

```console
uv run --locked --only-group automation nox -s release-preview
uv run --locked --only-group automation nox -s release-prepare [-- <major|minor|patch|version>] [--prerelease rc]
uv run --locked --only-group automation nox -s release-check [-- --tag <tag>]
uv run --locked --only-group automation nox -s release-tag
uv run --locked --only-group automation nox -s release-notes -- <version-or-tag> release-notes.md
uv run --locked --only-group automation nox -s build-python
uv run --locked --only-group automation nox -s build-python-sdist -- --out-dir dist/sdist
uv run --locked --only-group automation nox -s build-python-wheel -- --out-dir dist/wheels/<case> [--python <version>]{% if cookiecutter.add_rust_extension %} [--target <triple>]{% endif %}
uv run --locked --only-group automation nox -s release-bundle -- --sdist-dir dist/sdist --wheels-dir dist/wheels --out-dir release-bundle --expected-case <case>
uv run --locked --only-group automation nox -s publish-python -- --index <pypi|testpypi> release-bundle/python/*  # pass explicit file paths in Windows PowerShell
{% if cookiecutter.add_rust_extension %}uv run --locked --only-group automation nox -s package-rust
{% endif %}{% if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %}uv run --locked --only-group automation nox -s check-rust-semver
uv run --locked --only-group automation nox -s publish-rust
{% endif %}```

Commitizen uses SemVer 2 source syntax (`1.2.3` or `1.2.3-rc.1`). Python distribution filenames normalize prereleases to PEP 440 (`1.2.3rc1`).

## Repository setup

Complete these steps before pushing the first release tag:

1. Protect `main` and `develop` (require PR/MR review, require CI checks, block force pushes and deletion).
2. Protect `v*` tags against update and deletion.
3. Keep registry credentials out of pull-request and merge-request pipelines.
4. Require a `main` to `develop` backmerge after every release or hotfix before starting the next release.

{% if cookiecutter.repository_provider == "github" %}
### GitHub setup

Create a protected `pypi`{% if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %} and `crates-io`{% endif %} environment. Configure PyPI{% if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %} and crates.io{% endif %} to trust `.github/workflows/release-publish.yml` with the matching environment name. The workflow uses GitHub OIDC Trusted Publishing and requires no long-lived registry tokens.

All five runner platforms (`ubuntu-24.04`, `ubuntu-24.04-arm`, `macos-15`, `macos-15-intel`, `windows-2022`) are enabled by default for public repositories. Review private-repository runner billing before making every matrix row mandatory on a private repo.
{% elif cookiecutter.repository_provider == "gitlab" %}
### GitLab setup

Protect `v*` tags and create a protected `pypi`{% if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %} and `crates-io`{% endif %} environment.

- **PyPI (`publish-python`):** On GitLab.com, register `.gitlab-ci.yml` as a PyPI Trusted Publisher for the `pypi` environment; `uv publish --trusted-publishing automatic` exchanges `PYPI_ID_TOKEN` automatically when `UV_PUBLISH_TOKEN` is unset. On self-managed GitLab, configure a masked, protected, project-scoped `UV_PUBLISH_TOKEN` variable scoped to the `pypi` environment.
{% if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %}- **crates.io (`publish-rust`):** Configure a masked, protected, crate-scoped `CARGO_REGISTRY_TOKEN` variable scoped to the `crates-io` environment (works on both GitLab.com and self-managed GitLab). GitLab.com projects can alternatively configure crates.io Trusted Publishing when desired.
{% endif %}
- **Runner tiers:** Default CI enables only GitLab.com free-tier hosted runners (`linux-x64`, `linux-arm64`, `windows-x64`). Uncomment the `.macos-arm64` (paid/OSS hosted) and `.macos-x64` (self-hosted) blocks in `.gitlab/ci/`—and add their cases to `release-bundle`—when you want prebuilt macOS wheels. Without macOS runners enabled, macOS users install from the verified source distribution.
{% else %}
### Bitbucket setup

Protect `v*` tags and configure Bitbucket Deployment environments so registry tokens are never exposed to pull-request pipelines:

- **PyPI (`publish-python`):** Create a `pypi` deployment environment and store a secured, project-scoped `UV_PUBLISH_TOKEN` variable in it.
{% if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %}- **crates.io (`publish-rust`):** Create a `crates-io` deployment environment and store a secured, crate-scoped `CARGO_REGISTRY_TOKEN` variable in it.
{% endif %}
- **Runner tiers:** Default CI enables only Bitbucket Cloud free-tier `linux-x64` runners. Uncomment the paid `linux-arm64` and self-hosted Windows/macOS blocks in `bitbucket-pipelines.yml`—and add their cases to `release-bundle`—when those runners are available. Without those runners enabled, users on omitted platforms install from the verified source distribution.
- **Release record:** Bitbucket Cloud has no native GitHub/GitLab Release object. Tag pipelines retain `release-bundle/` and `release-notes.md` as artifacts for 14 days alongside the annotated tag and committed `CHANGELOG.md`.
{% endif %}

{% if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %}
### First crates.io bootstrap (one-time setup)

Unlike PyPI pending trusted publishers, crates.io requires a crate to exist before you can attach Trusted Publishing or a crate-scoped token to it. Before cutting your first real release (`v0.1.0`):

1. Create a short-lived crates.io API token for initial publication.
2. Publish an initial `0.0.0` reservation of `{{ cookiecutter.rust_project_name }}` locally (`cargo publish --locked --manifest-path rust/core/Cargo.toml`).
3. Immediately revoke that bootstrap token.
4. Configure crates.io Trusted Publishing{% if cookiecutter.repository_provider != "github" %} or a crate-scoped `CARGO_REGISTRY_TOKEN`{% endif %} for `{{ cookiecutter.rust_project_name }}`.

Every real release (`v0.1.0` onward) then runs the standard CI path with no special-case workflow logic.
{% endif %}

## Prepare a release or hotfix

For a planned release from `develop` (requires a clean tree, `main` backmerged into `develop`, and `main`/`develop` in sync with `origin` when configured):

```console
git switch develop
git pull --ff-only
uv run --locked --only-group automation nox -s release-prepare [-- <major|minor|patch|version>]
uv run --locked --only-group automation nox -s release-check
```

For a hotfix from `main`, create the `hotfix/*` branch and commit the fix first, then prepare the release commit on that branch:

```console
git switch main
git pull --ff-only
git switch -c hotfix/<name>
# commit the hotfix changes
uv run --locked --only-group automation nox -s release-prepare -- patch
uv run --locked --only-group automation nox -s release-check
```

`release-prepare` infers the context from the active branch (`develop` creates and switches to `release/<version>`; `hotfix/*` stays on the hotfix branch; any other branch including `main` fails), updates {% if cookiecutter.add_rust_extension %}`pyproject.toml`, `uv.lock`, `CHANGELOG.md`, `rust/Cargo.toml`, and `rust/Cargo.lock`{% else %}`pyproject.toml`, `uv.lock`, and `CHANGELOG.md`{% endif %}, stages only those release-owned files, and commits `chore(release): v<version>`. It never pushes, skips pre-commit hooks, or deletes branches/edits on failure.

Review the commit, push the branch, and open a PR/MR into `main`. Review CI validates metadata, builds and smoke-tests all active distributions, renders `release-notes.md`, and assembles `release-bundle` without registry credentials. Maintainers can also trigger the same read-only review pipeline manually ({% if cookiecutter.repository_provider == "github" %}`workflow_dispatch` on `Release Check`{% elif cookiecutter.repository_provider == "gitlab" %}web pipeline with `PIPELINE_TASK=release-review`{% else %}`custom: release-review`{% endif %}).

## Tag and publish

After the PR/MR merges into `main` and ordinary checks pass on `main`:

```console
git switch main
git pull --ff-only
uv run --locked --only-group automation nox -s release-tag
uv run --locked --only-group automation nox -s release-check -- --tag v<version>
git push origin v<version>
```

Pushing the annotated tag starts automated publication:

- **Stable (`vX.Y.Z`):** Validates the tag and commit, builds and smoke-tests every active distribution, assembles `release-bundle/python/` and `release-bundle/SHA256SUMS`, publishes to PyPI{% if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %} and crates.io{% endif %}, and{% if cookiecutter.repository_provider != "bitbucket" %} creates the provider Release page{% else %} retains the verified bundle and notes as tag artifacts{% endif %}.
- **Release candidate (`vX.Y.Z-rc.N`):** Runs the same build, smoke-test, and bundle pipeline, skips PyPI{% if cookiecutter.add_rust_extension and cookiecutter.publish_rust_package %} and crates.io{% endif %}, and{% if cookiecutter.repository_provider == "github" %} creates a GitHub Prerelease with the verified wheels and notes attached{% elif cookiecutter.repository_provider == "gitlab" %} creates a GitLab Release with notes{% else %} retains the verified bundle and notes as tag artifacts{% endif %}.

## Optional TestPyPI rehearsal

TestPyPI is not a mandatory CI gate. To rehearse an upload manually against TestPyPI:

```console
uv run --locked --only-group automation nox -s publish-python -- --index testpypi release-bundle/python/*
```

On Windows PowerShell (which does not expand `*` for native commands), pass explicit artifact paths such as `(Get-ChildItem release-bundle/python/*).FullName`.

## Recover a partial release

Registry versions are immutable. Never rebuild different bytes under an already published version.

- **Failed before upload:** Fix on a branch, merge, and cut a new version if the tag was pushed.
- **Partial PyPI upload:** Download `release-bundle` and compare uploaded filenames and SHA-256 digests against `release-bundle/SHA256SUMS`. Upload only missing files from the identical bundle; stop on any digest mismatch and cut a new version. Never apply unconditional `--skip-existing`.
- **One registry succeeded and another failed:** Keep the tag and complete only the missing publisher (`publish-python` from the retained bundle or `publish-rust` from the tagged commit).
- **Release page failed after publication:** Create the release page manually for the existing tag using `release-notes.md` and `release-bundle/python/*` without republishing.

## Backmerge to `develop`

After every release or hotfix merges into `main`, open a `main` → `develop` pull request or merge request. Do not start the next release until the release tag is reachable from `develop`.
