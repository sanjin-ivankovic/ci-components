# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
#
# ci-components-ci — the shared ci-base image for the homelab CI pipelines.
# Build/push model: docs/ARCHITECTURE.md.
#
# Carries the COMMON toolchain every consumer needs: gitleaks, cosign, vault,
# shellcheck, yamllint, pytest, python3 (+ pyyaml/requests), yq, git, docker CLI, make, trivy, the Kubernetes tools
# (helm, kustomize, kubeconform with the CRDs-catalog, crane) and the
# publish/sanitize tooling at /opt/ci. argo-apps and helm-charts run on it
# directly; proxmox-infra layers OpenTofu and Ansible on top.
#
# Non-obvious by design:
#   - runs as root, no USER/HEALTHCHECK — ephemeral CI jobs, root-writable cache
#   - shellcheck is the one binary with no checksum verify (no upstream file)
#   - cosign IS required even though ci-components builds no app images: the
#     sign:ci-image job (cosign-sign component) runs cosign ON this image to sign it.
#   - base image carries tag@sha256:<digest> so Renovate pins the digest too

# Tool versions are ARG defaults here (Renovate-tracked in this file) so
# `docker build` needs no --build-arg — the GitLab CI build:ci-image job builds
# it plainly.

# No `# renovate:` annotations on these two: the native dockerfile manager
# already tracks them through the FROM lines below, and an annotation extracts
# the same line a second time ("Cannot find replaceString" in the run log).
ARG DOCKER_VERSION=29.10.2-cli@sha256:04cbc2724f4e80bad1647a05ba727c85e1dc6f48a75022438d5865a593109798
ARG TRIVY_VERSION=0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36

# trivy — vuln + misconfig/IaC scanner (trivy-config / trivy-image components).
# Baked here so the consumers don't each fetch it.
FROM aquasec/trivy:${TRIVY_VERSION} AS trivy-bin

# fetcher: download + checksum-verify each binary, one RUN per tool so a
# single-tool Renovate bump only busts that tool's layer. curl/tar/xz live
# here only — never in the final image.
FROM docker:${DOCKER_VERSION} AS fetcher

# renovate: datasource=github-releases depName=koalaman/shellcheck
ARG SHELLCHECK_VERSION=v0.12.0
# renovate: datasource=github-releases depName=gitleaks/gitleaks
ARG GITLEAKS_VERSION=v8.30.1
# renovate: datasource=github-releases depName=sigstore/cosign
ARG COSIGN_VERSION=v3.1.7
# renovate: datasource=github-releases depName=hashicorp/vault
ARG VAULT_VERSION=2.2.3
# renovate: datasource=github-releases depName=helm/helm
ARG HELM_VERSION=4.3.3
# renovate: datasource=github-releases depName=kubernetes-sigs/kustomize extractVersion=^kustomize/v(?<version>.+)$
ARG KUSTOMIZE_VERSION=5.8.3
# renovate: datasource=github-releases depName=yannh/kubeconform
ARG KUBECONFORM_VERSION=0.8.0
# renovate: datasource=github-releases depName=google/go-containerregistry
ARG CRANE_VERSION=v0.22.1
# renovate: datasource=git-refs depName=datreeio/CRDs-catalog packageName=https://github.com/datreeio/CRDs-catalog.git currentValue=main
ARG CRDS_CATALOG_REF=5f127a5ac3655e83d40f7ad8d4b7392c89e36b38

RUN apk add --no-cache curl tar xz unzip && mkdir -p /out/usr/local/bin /out/opt

# ShellCheck — no upstream checksum file, so version-pinned only (no verify).
RUN curl -fLsS "https://github.com/koalaman/shellcheck/releases/download/${SHELLCHECK_VERSION}/shellcheck-${SHELLCHECK_VERSION}.linux.x86_64.tar.xz" | tar -xJ -C /tmp && \
  mv "/tmp/shellcheck-${SHELLCHECK_VERSION}/shellcheck" /out/usr/local/bin/ && \
  /out/usr/local/bin/shellcheck --version

RUN curl -fLsS "https://github.com/gitleaks/gitleaks/releases/download/${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION#v}_linux_x64.tar.gz" -o /tmp/gitleaks.tgz && \
  curl -fLsS "https://github.com/gitleaks/gitleaks/releases/download/${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION#v}_checksums.txt" \
    | grep "gitleaks_${GITLEAKS_VERSION#v}_linux_x64.tar.gz" | awk '{print $1"  /tmp/gitleaks.tgz"}' | sha256sum -c - && \
  tar xz -f /tmp/gitleaks.tgz -C /out/usr/local/bin/ gitleaks && \
  /out/usr/local/bin/gitleaks version

# cosign — signs THIS CI image by digest (sign:ci-image, via the cosign-sign component).
RUN curl -fsSL "https://github.com/sigstore/cosign/releases/download/${COSIGN_VERSION}/cosign-linux-amd64" -o /out/usr/local/bin/cosign && \
  curl -fsSL "https://github.com/sigstore/cosign/releases/download/${COSIGN_VERSION}/cosign_checksums.txt" \
    | grep 'cosign-linux-amd64$' | awk '{print $1"  /out/usr/local/bin/cosign"}' | sha256sum -c - && \
  chmod +x /out/usr/local/bin/cosign && \
  /out/usr/local/bin/cosign version

# vault — the components' CI login (id_tokens JWT, auth/jwt) and kv/ci reads.
RUN curl -fLsS "https://releases.hashicorp.com/vault/${VAULT_VERSION}/vault_${VAULT_VERSION}_linux_amd64.zip" -o /tmp/vault.zip && \
  curl -fLsS "https://releases.hashicorp.com/vault/${VAULT_VERSION}/vault_${VAULT_VERSION}_SHA256SUMS" \
    | grep "vault_${VAULT_VERSION}_linux_amd64.zip" | awk '{print $1"  /tmp/vault.zip"}' | sha256sum -c - && \
  unzip -q /tmp/vault.zip vault -d /out/usr/local/bin/ && \
  /out/usr/local/bin/vault version

# Helm: keep the real filename so the upstream .sha256sum (which names it) verifies.
RUN cd /tmp && \
  curl -fsSL -O "https://get.helm.sh/helm-v${HELM_VERSION}-linux-amd64.tar.gz" && \
  curl -fsSL "https://get.helm.sh/helm-v${HELM_VERSION}-linux-amd64.tar.gz.sha256sum" | sha256sum -c - && \
  tar xz -f "helm-v${HELM_VERSION}-linux-amd64.tar.gz" && \
  mv /tmp/linux-amd64/helm /out/usr/local/bin/ && \
  /out/usr/local/bin/helm version

RUN curl -fsSL "https://github.com/kubernetes-sigs/kustomize/releases/download/kustomize%2Fv${KUSTOMIZE_VERSION}/kustomize_v${KUSTOMIZE_VERSION}_linux_amd64.tar.gz" -o /tmp/kustomize.tgz && \
  curl -fsSL "https://github.com/kubernetes-sigs/kustomize/releases/download/kustomize%2Fv${KUSTOMIZE_VERSION}/checksums.txt" \
    | grep "kustomize_v${KUSTOMIZE_VERSION}_linux_amd64.tar.gz" | awk '{print $1"  /tmp/kustomize.tgz"}' | sha256sum -c - && \
  tar xz -f /tmp/kustomize.tgz -C /out/usr/local/bin/ kustomize && \
  /out/usr/local/bin/kustomize version

RUN curl -fsSL "https://github.com/yannh/kubeconform/releases/download/v${KUBECONFORM_VERSION}/kubeconform-linux-amd64.tar.gz" -o /tmp/kubeconform.tgz && \
  curl -fsSL "https://github.com/yannh/kubeconform/releases/download/v${KUBECONFORM_VERSION}/CHECKSUMS" \
    | grep 'kubeconform-linux-amd64.tar.gz' | awk '{print $1"  /tmp/kubeconform.tgz"}' | sha256sum -c - && \
  tar xz -f /tmp/kubeconform.tgz -C /out/usr/local/bin/ kubeconform && \
  /out/usr/local/bin/kubeconform -v

# crane: helm-charts' publish step deletes a chart from Harbor when its
# signature fails, so an unsigned chart never lingers.
RUN curl -fLsS "https://github.com/google/go-containerregistry/releases/download/${CRANE_VERSION}/go-containerregistry_Linux_x86_64.tar.gz" -o /tmp/crane.tgz && \
  curl -fLsS "https://github.com/google/go-containerregistry/releases/download/${CRANE_VERSION}/checksums.txt" \
    | grep 'go-containerregistry_Linux_x86_64.tar.gz$' | awk '{print $1"  /tmp/crane.tgz"}' | sha256sum -c - && \
  tar xz -f /tmp/crane.tgz -C /out/usr/local/bin/ crane && \
  /out/usr/local/bin/crane version

# CRDs-catalog for kubeconform -schema-location, pinned to a commit so an
# upstream schema removal arrives as a reviewable MR.
RUN curl -fsSL "https://github.com/datreeio/CRDs-catalog/archive/${CRDS_CATALOG_REF}.tar.gz" -o /tmp/crds-catalog.tgz && \
  mkdir -p /out/opt/crds-catalog && \
  tar -xzf /tmp/crds-catalog.tgz -C /out/opt/crds-catalog --strip-components=1 && \
  echo "crds-catalog: ${CRDS_CATALOG_REF} ($(find /out/opt/crds-catalog -name '*.json' | wc -l) schemas)"

# --- final image ---
FROM docker:${DOCKER_VERSION}

LABEL org.opencontainers.image.title="ci-components-ci"
LABEL org.opencontainers.image.description="Shared CI image for the homelab pipelines"
LABEL org.opencontainers.image.source="https://source.example.com/example-org/ci-components"
LABEL org.opencontainers.image.licenses="MIT"

# Kubernetes API version kubeconform validates against (argo-apps
# validate_app.py reads the env var). Schemas come from
# yannh/kubernetes-json-schema, which can trail a kubernetes/kubernetes
# release: the ci-image-test smoke command validates a manifest at this
# version, so a bump without a schema tree fails its MR.
# renovate: datasource=github-releases depName=kubernetes/kubernetes extractVersion=^v(?<version>.+)$
ARG KUBERNETES_VERSION=1.38.0
ENV KUBECONFORM_KUBERNETES_VERSION=${KUBERNETES_VERSION}

# renovate: datasource=pypi depName=pyyaml
ARG PYYAML_VERSION=6.0.5
# renovate: datasource=pypi depName=yamllint
ARG YAMLLINT_VERSION=1.38.0
# renovate: datasource=pypi depName=pytest
ARG PYTEST_VERSION=9.2.0
# renovate: datasource=pypi depName=pytest-cov
ARG PYTEST_COV_VERSION=7.1.0
# renovate: datasource=pypi depName=requests
ARG REQUESTS_VERSION=2.34.2

# Runtime only — no curl/tar (fetcher does downloads). python3 for yamllint +
# the .ci/scripts (publish/
# sanitize/verify) and their pytest suite. jq/yq are the common JSON/YAML CLIs
# used by consumer jobs. No pre-commit: CI runs the linters/scanners directly as
# native .gitlab-ci.yml jobs; pre-commit is a LOCAL-only dev hook.
# apk upgrade: the base image is digest-pinned, so its own packages only get
# security fixes here; the weekly rebuild (SCHEDULE_TYPE=rebuild) relies on it.
RUN apk upgrade --no-cache && apk add --no-cache \
  bash \
  git \
  coreutils \
  openssh-client \
  jq \
  make \
  yq \
  python3 \
  py3-pip

COPY --from=fetcher /out/usr/local/bin/ /usr/local/bin/
COPY --from=fetcher /out/opt/crds-catalog/ /opt/crds-catalog/
# trivy from the official image (base digest-pinned).
COPY --from=trivy-bin /usr/local/bin/trivy /usr/local/bin/trivy

RUN pip3 install --no-cache-dir --break-system-packages \
  "pyyaml==${PYYAML_VERSION}" \
  "requests==${REQUESTS_VERSION}" \
  "yamllint==${YAMLLINT_VERSION}" \
  "pytest==${PYTEST_VERSION}" \
  "pytest-cov==${PYTEST_COV_VERSION}"

# Publish/sanitize tooling — baked at /opt/ci so every consumer's mirror job
# runs it from the image at runtime. Editing these trips build:ci-image's
# rules:changes, so changes ship to :latest.
RUN mkdir -p /opt/ci
COPY .ci/scripts/publish_github.py      /opt/ci/
COPY .ci/scripts/sanitize_repo.py       /opt/ci/
COPY .ci/scripts/verify_sanitization.py /opt/ci/
RUN chmod +x /opt/ci/*.py

# Shared config defaults at /opt/ci/config/ — the lint/scan components fall
# back to these when a consumer repo carries no local .config/ copy, and
# consumer sanitize-configs may `extends:` the sanitize base. This repo's own
# .config/ rule files ARE the canonical defaults. cosign.pub is the public half
# of the Vault Transit key `cosign` (helm-charts/cosign.pub): consumers verify
# deployed images and charts with `cosign verify --key
# /opt/ci/config/cosign.pub --rekor-threshold=0`.
RUN mkdir -p /opt/ci/config
COPY .config/.yamllint \
  .config/.shellcheckrc \
  .config/.gitleaks.toml \
  .ci/config/sanitize-base.yaml \
  .ci/config/cosign.pub \
  .editorconfig \
  /opt/ci/config/

# Smoke-test every tool at build so a broken install fails here, not in CI.
RUN echo "=== Installed Tools ===" && \
  echo "shellcheck: $(shellcheck --version | grep version)" && \
  echo "gitleaks: $(gitleaks version)" && \
  echo "cosign: $(cosign version 2>&1 | awk '/^GitVersion:/{print $2}')" && \
  echo "vault: $(vault version)" && \
  echo "helm: $(helm version --short)" && \
  echo "kustomize: $(kustomize version)" && \
  echo "kubeconform: $(kubeconform -v)" && \
  echo "crane: $(crane version 2>&1)" && \
  echo "crds-catalog: $(find /opt/crds-catalog -name '*.json' | wc -l) schemas" && \
  echo "make: $(make --version | head -n1)" && \
  echo "trivy: $(trivy version | head -n1)" && \
  echo "yamllint: $(yamllint --version)" && \
  echo "pytest: $(pytest --version)" && \
  echo "python3: $(python3 --version)" && \
  echo "yq: $(yq --version)" && \
  echo "git: $(git --version)" && \
  echo "======================="

WORKDIR /workspace

CMD ["/bin/bash"]
