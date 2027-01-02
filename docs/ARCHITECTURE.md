# Architecture

`ci-components` is the shared CI hub for the homelab GitLab group. It exists so
that one repo, not each of the six consumers, owns the CI job definitions,
the CI toolchain image, and the publish/sanitize tooling that every repo needs.

It is the CI-side twin of the `renovate` repo, which already centralizes
dependency config as one shared preset (`default.json`) that every repo
extends. `ci-components` does the same for CI.

## What lives here

| Path | Role |
| --- | --- |
| `templates/` | Versioned, parameterized CI jobs consumers `include:` |
| `.ci/docker/Dockerfile` | `ci-base` — the common toolchain, built here |
| `.ci/scripts/*.py` | Tooling; publish and sanitize baked in `ci-base` |
| `.config/` | This repo's own yamllint/markdownlint/shellcheck rules |
| `.ci/schedules.yaml` | Pipeline schedules of every homelab repo |
| `.gitlab-ci.yml` | Dogfoods components, runs `auto-tag`, builds + mirrors |

## Consumer contract

A consumer repo pulls a component and parameterizes it with typed inputs:

```yaml
include:
  - component: $CI_SERVER_FQDN/example-org/ci-components/lint-yaml@<version>
  - component: $CI_SERVER_FQDN/example-org/ci-components/scan-secrets@<version>
  - component: $CI_SERVER_FQDN/example-org/ci-components/mirror-github@<version>
    inputs:
      repo_name: argo-apps
```

(Lint is split into per-tool components: `lint-yaml`, `lint-shell`.)

Each component reads the **consumer's own** `.config/` rule files and
`.ci/sanitize/sanitize-config.yaml`. Those stay per-repo because they are
genuinely divergent (an app repo's yamllint ignore list is not a chart repo's).
The shared part is the *job logic*; the variable part is *config*, and config
stays home. The sanitize config is layered: every repo's file `extends:` the
shared `/opt/ci/config/sanitize-base.yaml` (this repo's
`.ci/config/sanitize-base.yaml`), which carries the identifiers common to all
mirrors (domains, names, the internal VLAN prefixes, token prefixes, the
standard excludes). Lists only grow through layering, so a child can add
protections but never remove one.

### The mirror gate

`publish_github.py` runs four steps and pushes only when all pass:
`sanitize_repo.py` copies the files git tracks (nothing untracked or ignored
in the workspace can be published) and rewrites every text file (anything
that is not a known binary extension and carries no NUL byte, so `.drawio`,
`.svg`, `.j2` or `known_hosts` are rewritten like `.md`);
`verify_sanitization.py` scans every file *and path* in the output for every
replacement key and verification term, including the files the rewrite leaves
alone because of a NUL byte (UTF-16 text), and exempts only known binary
extensions; `gitleaks dir` scans the output with the consumer's own
`.config/.gitleaks.toml` (the rules its `scan:secrets` passes with), falling
back to the shared rules, as an independent credential check; then one fresh
commit is force-pushed. A file that cannot be read, written or removed stops
the run instead of being skipped. `--dry-run` runs the three gates locally
without a token.

## The shared image

`ci-base` (`registry.example.com/example-org/ci-components/ci`) bakes the tools
every repo's CI needs — git, gitleaks, cosign, vault, trivy, yamllint,
shellcheck, the docker CLI, jq, yq, the Python test stack, make, and the
Kubernetes tools (helm, kustomize, kubeconform with the CRDs-catalog,
crane) — plus the three
publish `.py` tools at `/opt/ci/`, and the shared config defaults
(sanitize base, lint and gitleaks rules, `.editorconfig`, and `cosign.pub`
for signature verification) at `/opt/ci/config/`. Only proxmox-infra layers
its own image on top (OpenTofu, Ansible); every other repo runs on ci-base
directly.

Markdown style and the Conventional Commit grammar are checked by local
pre-commit hooks (markdownlint-cli2, conventional-pre-commit) in every
repo, not in CI.

Consumers use the base **unpinned**: the runner pulls `ci:latest` on every
job, so a base rebuild reaches every pipeline without an MR. proxmox-infra's
image picks up a new base the next time its own Dockerfile changes.

## Why the Python tooling is baked, not copied

`sanitize_repo.py` / `publish_github.py` / `verify_sanitization.py` are
universal — the per-repo variation lives entirely in each repo's
`sanitize-config.yaml`, which the tools read at runtime via `SOURCE_REPO`. So
the **code** is baked once into `ci-base`; the **config** stays per-repo. One
source of truth, no per-repo copies to keep in sync.

## Pipeline schedules

[`.ci/schedules.yaml`](../.ci/schedules.yaml) lists every repo's pipeline
schedules: the three morning Renovate runs, the weekly `ci-base` rebuild,
the six GitHub mirror runs and the nightly proxmox-infra Terraform drift
check. `make schedules` shows how GitLab differs from the file
and exits 2 on a difference; `make schedules-apply` creates and updates
schedules, and `PRUNE=1` also deletes the ones the file does not list. The
script calls `glab api`, so both run from a laptop with a glab login.

`check:schedules` runs the same comparison every night in the ci-components
mirror pipeline, and a difference raises the ntfy alert. It reads
`schedules_token` from Vault `kv/ci/ci-components`: a fine-grained GitLab token
that can only read pipeline schedules. Its owner needs the Maintainer role,
because GitLab hides schedule variables from everyone below it. The job fails
when the token expires.

## Releases

A git tag is the release. `auto-tag` (on `main` push) computes the next semver
from Conventional Commits and pushes it; the tag pipeline then creates the
GitLab release object that publishes the version to the CI/CD Catalog. Consumers
include the current major (`@8`): minor and patch releases reach them on their
next pipeline, and only a new major opens a consumer MR.

A MAJOR bump means a breaking change to a component's contract (a renamed or
removed input, a changed default, a removed component).
