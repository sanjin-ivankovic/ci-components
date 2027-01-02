# ci-components

The shared GitLab **CI/CD components** hub for the homelab repos (`argo-apps`,
`helm-charts`, `proxmox-infra`, `mcp-plugins`, `portfolio-site`,
`renovate`). One source of truth for the CI jobs,
the `ci-base` image, and the publish/sanitize tooling every repo needs — the
CI-side twin of the [`renovate`](https://source.example.com/homelab/renovate)
preset hub.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full design.

## Components

Each component is a `templates/<name>/template.yml` with typed `spec:inputs`.
A consumer pulls it with `include: component:` and sets only what it overrides.

<!-- markdownlint-disable MD013 -->
| Component | Generates | Use |
| --- | --- | --- |
| [`scan-secrets`](templates/scan-secrets/template.yml) | `scan:secrets` | Bypass-proof gitleaks scan over full history, reading the consumer's `.config/.gitleaks.toml` + `.gitleaksignore`. |
| [`lint-yaml`](templates/lint-yaml/template.yml) | `lint:yaml` | yamllint, reading the consumer's `.config/.yamllint`. |
| [`lint-shell`](templates/lint-shell/template.yml) | `lint:shell` | shellcheck, reading the consumer's `.config/.shellcheckrc`. |
| [`trivy-config`](templates/trivy-config/template.yml) | `scan:config` | `trivy config` misconfig/IaC scan of a path. |
| [`trivy-image`](templates/trivy-image/template.yml) | `scan:image` | `trivy image` vuln scan of a built image (the `image-ref.txt` artifact). |
| [`cosign-sign`](templates/cosign-sign/template.yml) | `sign:image` | Sign a container image by ref with the keyed cosign setup. |
| [`mirror-github`](templates/mirror-github/template.yml) | `mirror:github` | Sanitize + force-push the repo to its public GitHub mirror; on an MR, a dry run that pushes nothing. |
| [`ci-image`](templates/ci-image/template.yml) | `build:ci-image` | Build + push + digest-pin a repo's CI image; runs `smoke_command` in it before `:latest` moves; writes `image-ref.txt`. Waits for `scan:secrets` (input `needs`). Also rebuilds on the "CI image rebuild" schedule. |
| [`ci-image-test`](templates/ci-image-test/template.yml) | `test:ci-image` | On merge requests that touch the CI Dockerfile (input `changes`): build the image without pushing and run `smoke_command` in it, so a broken tool bump fails before merge. |
| [`test-ci-scripts`](templates/test-ci-scripts/template.yml) | `test:ci-scripts` | pytest + coverage for a repo's `.ci/scripts`. |
| [`auto-tag`](templates/auto-tag/template.yml) | `release:tag` | Conventional-commit SemVer release tagging (bare or `v`-prefixed tags). |
| [`notify-ntfy`](templates/notify-ntfy/template.yml) | `notify:pipeline` | ntfy notification for pipeline events (failure alert for main pushes and schedules by default; skips when `$NTFY_URL` / `$NTFY_TOKEN` are unset). |
<!-- markdownlint-enable MD013 -->

The inputs, their defaults and descriptions are in the `spec:inputs` block of
each `template.yml`; its header shows the usage and the secrets it needs.

## Quick start

Pin the include to a version and pass inputs:

```yaml
variables:
  # The components' image input defaults to $CI_IMAGE: set it once here.
  CI_IMAGE: $HARBOR_HOST/example-org/ci-components/ci:latest

include:
  - component: $CI_SERVER_FQDN/example-org/ci-components/scan-secrets@<version>
  - component: $CI_SERVER_FQDN/example-org/ci-components/lint-yaml@<version>
  - component: $CI_SERVER_FQDN/example-org/ci-components/mirror-github@<version>
    inputs:
      repo_name: argo-apps
```

A repo that needs more tools builds its own image on top of ci-base (today only
proxmox-infra) and points `CI_IMAGE` at it:

```yaml
include:
  - component: $CI_SERVER_FQDN/example-org/ci-components/ci-image@<version>
    inputs:
      image_name: homelab/<repo>/ci
      changes: [.ci/docker/Dockerfile]
      smoke_command: &smoke "tofu version && ansible-lint --version"
  - component: $CI_SERVER_FQDN/example-org/ci-components/ci-image-test@<version>
    inputs:
      changes: [.ci/docker/Dockerfile]
      smoke_command: *smoke
  - component: $CI_SERVER_FQDN/example-org/ci-components/cosign-sign@<version>
    inputs:
      job_name: "sign:ci-image"
      needs_job: "build:ci-image"
```

Key input patterns:

- **`image`**: defaults to `$CI_IMAGE`. Define it once in the consumer's
  `variables:` block; override it per component only when a job needs a
  different image. `ci-image` and `ci-image-test` have a digest-pinned
  `builder_image` instead.
- **`rules`**: an array input of `scan-secrets`, `trivy-config`,
  `trivy-image`, `cosign-sign` and `auto-tag`, with a default that fits the
  job. A consumer that also runs on release tags or gates by path passes the
  full array. The other components gate through their own inputs, such as
  `changes` or `rule_if`.
- **Config resolution** — each lint/scan component reads the **consumer's own**
  `.config/` rule file when it exists and falls back to the shared default
  baked into ci-base at `/opt/ci/config/`. Keep a repo-local copy only when the
  repo genuinely diverges (or when local pre-commit hooks need it).
  `.ci/sanitize/sanitize-config.yaml` stays repo-local and may
  `extends: /opt/ci/config/sanitize-base.yaml` to inherit the common
  replacement/exclusion base (protective lists only ever grow through the
  merge).

## Versioning

Component releases are SemVer tags (`8.0.0`). Consumers include the current
major (`@8`), so minor and patch releases reach them on their next pipeline;
only a new major needs a consumer MR.

Tags are cut **automatically**: a `main` push runs `release:tag` (the
`auto-tag` component), which reads the
[Conventional Commit](https://www.conventionalcommits.org/) messages since the
latest tag and pushes the next SemVer (`feat:` → minor, `fix:` →
patch, `!`/`BREAKING CHANGE:` → major). This repo's `release_paths` are
the templates and the configs baked into ci-base (`.ci/config/`,
`.config/`, `.editorconfig`), so a merge that changes none of them (docs,
the ci-base Dockerfile, CI) tags nothing. The tag pipeline's
`release:gitlab` job creates the GitLab release object that publishes the
version to the CI/CD Catalog. **Do not create tags by hand.**

A MAJOR bump is a breaking change to a component's contract: a renamed/removed
input, a changed default, or a removed component.

## Group CI contract

Conventions every homelab repo follows — this section is the reference.

**Two hubs.** `ci-components` (this repo) owns CI job logic, the ci-base image,
baked config defaults, and the publish/sanitize tooling — released via SemVer
tags. [`renovate`](https://source.example.com/homelab/renovate) owns dependency
policy (shared preset + modular presets) and the central autodiscover runner —
branch-tracked, validated by its own CI. Consumers pull from both; neither hub
depends on the other at runtime.

**Hosts as variables.** CI files never hard-code the GitLab or Harbor host.
Components are included as `$CI_SERVER_FQDN/example-org/ci-components/<name>@<v>`
and images are addressed as `$HARBOR_HOST/homelab/<repo>/...`, where
`$HARBOR_HOST` comes from the GitLab Harbor integration (the group integration,
inherited by each repo). The shared Renovate preset maps both back to real
hosts with `registryAliases` (`$CI_SERVER_FQDN` → `source.example.com`,
`$HARBOR_HOST` → `registry.example.com`) so pins stay tracked. Dockerfile
`FROM` lines use the literal `registry.example.com` host.

**Stage vocabulary.** Each repo uses the subset it needs, in this canonical
order (same names, same order, no synonyms):

```text
scan → lint → validate → test → build → publish → image → release → deploy → mirror
```

**Tag conventions.** Bare SemVer (`1.2.3`) for this catalog (the CI/CD Catalog
resolves `@1.2.3` to tag `1.2.3`), cut by the `auto-tag` component — never
by hand.

**Pipeline schedules** (Settings → CI/CD → Schedules, Europe/Berlin), matched
by their description (`$CI_PIPELINE_SCHEDULE_DESCRIPTION`). They carry no
variables: the projects let no one set pipeline variables, and GitLab then
refuses them on a new schedule. A new name needs the same change in the job's
rule. Names say what the schedule does, two words or more, with a capital only
on the first word and in proper names.

<!-- markdownlint-disable MD013 -->
| Schedule | Where | Cron | Purpose |
| --- | --- | --- | --- |
| CI image rebuild | ci-components only | weekly, Sun 03:30 | ci-base rebuild with `apk upgrade`, so OS-package fixes land under the digest-pinned base without a Dockerfile edit; re-signed. Consumers pull the unpinned `ci:latest` on every job. The proxmox-infra image picks up a new base when its own Dockerfile changes |
| GitHub mirror | every mirrored repo (argo-apps, helm-charts, proxmox-infra, ci-components, renovate, mcp-plugins) | daily 04:00–05:00, staggered (`.ci/schedules.yaml`) | sanitized GitHub portfolio mirror |
| Terraform drift | proxmox-infra only | daily 05:30 | read-only Terraform plans; a difference alerts ntfy |
| Image rescan | proxmox-infra only | weekly, Mon 05:40 | CVE scan of the deployed self-built images |
| Weekly summary | homelab/renovate only | weekly, Mon 08:00 | one ntfy message: what waits for a person, backup ages, certificates |
| Dependency updates | homelab/renovate only | daily 05:00, 06:00 and 07:00 | central dependency runner |
<!-- markdownlint-enable MD013 -->

**Harbor retention.** SHA- and version-tagged CI images accumulate; the
`homelab` project's tag retention policy keeps the 5 most recently pushed per
repository. The policy lives in the Harbor UI; argo-apps
`docs/APPLICATIONS.md` (Harbor) lists every rule.

## CI

This repo runs its own pipeline ([`.gitlab-ci.yml`](.gitlab-ci.yml)) on the
homelab runner and validates its own components — the pipeline includes each
`templates/<name>/template.yml` by local path, so a branch validates the
components before they are tagged. It needs:

- Vault, which the components read with an `id_tokens` JWT: the release token
  (`kv/ci/ci-components`, `auto-tag` pushes with it), the GitHub token
  (`kv/ci/github`) and the Transit signing key (`hashivault://cosign`). The
  jobs run on `main`, a protected branch; Vault refuses any other.
- `HARBOR_*` (image build/sign), injected by the group-level GitLab Harbor
  integration.
- Group CI/CD variables `NTFY_URL` and `NTFY_TOKEN` (the failure alert, kept
  out of Vault so it still fires when Vault is sealed).

## Develop

```bash
make setup      # pre-commit hooks
make validate   # lint and the .ci/scripts tests
```

A component template is **one job** (consumed via `include: component:`, a
template can emit only a single job), in `templates/<name>/template.yml` with a
`spec:inputs` block, the `---` separator, then the job body. Two non-obvious
GitLab constraints (a violation silently renders zero jobs via the
`component:@version` path, even though `include: local:` still works):

- **No YAML anchors** (`&`/`*`) in the job body — expand them inline.
- **No nested maps in an array-input default** — an entry may be a map of
  scalars (`- if: ...`, `- job: x` + `optional: true`) but never hold a list
  or map (a rule with `changes:`). Gate on changes with a separate flat
  `changes` input, as `ci-image` and the `lint-*` templates do.

See the `component-authoring` skill under `.claude/skills/` for the full
contract.

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): the components, `ci-base`
  and the release flow.

## License

MIT, see [LICENSE](LICENSE).
