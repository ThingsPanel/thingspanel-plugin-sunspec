#!/bin/bash
set -Eeuo pipefail
[[ "$GITHUB_REPOSITORY" == ThingsPanel/thingspanel-plugin-sunspec && "$GITHUB_EVENT_NAME" == pull_request && "$GITHUB_HEAD_REF" == sam/tp819-sunspec-battery802 && "$GITHUB_REF" == refs/pull/2/merge ]]
[[ "$RUNNER_ENVIRONMENT" == github-hosted && "$RUNNER_OS" == Linux && "$RUNNER_ARCH" == "$EXPECTED_RUNNER_ARCH" ]]
[[ "$APPROVED_WORKFLOW_HEAD" =~ ^[0-9a-f]{40}$ && "$(git rev-parse HEAD)" == "$APPROVED_WORKFLOW_HEAD" && -z "$(git status --porcelain)" ]]
[[ "$APPROVED_SOURCE" == a83ebf174b585e13286b8b406effcd0e74cd046c && "$APPROVED_TREE" == 892cdb7c903ff9bf6fe93499ea6488be12c9d4d5 ]]
[[ "$(git show -s --format=%T "$APPROVED_SOURCE")" == "$APPROVED_TREE" ]]
# Source must be in this exact reviewed workflow history, no arbitrary repo/source checkout.
git merge-base --is-ancestor "$APPROVED_SOURCE" HEAD
[[ "$GITHUB_RUN_ID" =~ ^[0-9]+$ && "$GITHUB_RUN_ATTEMPT" =~ ^[0-9]+$ ]]
case "$EXPECTED_ARCH" in
  amd64) [[ $(uname -m) == x86_64 ]] ;;
  arm64) [[ $(uname -m) == aarch64 ]] ;;
  *) exit 2 ;;
esac
src="$RUNNER_TEMP/sunspec-package-source" out="$RUNNER_TEMP/sunspec-package-output"
test ! -e "$src"; test ! -e "$out"
mkdir -m 700 "$src" "$out"
git archive "$APPROVED_SOURCE" | tar -x -C "$src"
# Verify exact main production Dockerfile shape, two independently retrieved immutable OCI indexes, standard signed UID.
python3 ci/sunspec-package/verify.py source "$src" "$EXPECTED_ARCH"
( cd "$src"; sha256sum -c packaging/license-source.sha256 )
# Do not run arbitrary privileged emulation, change Docker storage or push any registry tag.
# Native builder stage and runtime share exact content-addressed base/source; retain only runtime image in output.
tag="sunspec:review-$EXPECTED_ARCH-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
builder="sunspec:builder-$EXPECTED_ARCH-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
build_ref='golang:1.26-alpine@sha256:4d2cf55d41880773be5cf6ad35fbdd53d3555d44e476a7892594482eac973bbe'
runtime_ref='gcr.io/distroless/static-debian12:nonroot@sha256:afa5c872c891853ca7fcf1f12c3edb23f7eeef36189728842dd51042ff57f7ab'
# Pull by immutable index, check exact native config ID and architecture; base child raw references in verifier.
docker pull --platform "linux/$EXPECTED_ARCH" "$build_ref"
docker pull --platform "linux/$EXPECTED_ARCH" "$runtime_ref"
docker image inspect "$build_ref" > "$RUNNER_TEMP/build-base.json"
docker image inspect "$runtime_ref" > "$RUNNER_TEMP/runtime-base.json"
python3 ci/sunspec-package/verify.py bases "$RUNNER_TEMP" "$EXPECTED_ARCH"
docker build --platform "linux/$EXPECTED_ARCH" --pull --target build -t "$builder" "$src"
docker build --platform "linux/$EXPECTED_ARCH" --pull -t "$tag" "$src"
# Stopped containers only; runtime has no shell. Compare actual packaged app + notices with same builder-stage bytes.
b=$(docker create --entrypoint /app "$builder")
c=$(docker create "$tag")
trap 'docker rm "$b" "$c" >/dev/null 2>&1 || true' EXIT
mkdir -p "$RUNNER_TEMP/builder-copy" "$RUNNER_TEMP/runtime-copy"
docker cp "$b:/app" "$RUNNER_TEMP/builder-copy/app"
docker cp "$c:/app" "$RUNNER_TEMP/runtime-copy/app"
docker cp "$b:/runtime-licenses" "$RUNNER_TEMP/builder-copy/licenses"
docker cp "$b:/usr/local/go/LICENSE" "$RUNNER_TEMP/builder-copy/toolchain-LICENSE"
docker cp "$b:/usr/local/go/PATENTS" "$RUNNER_TEMP/builder-copy/toolchain-PATENTS"
docker cp "$c:/licenses" "$RUNNER_TEMP/runtime-copy/licenses"
docker image inspect "$tag" > "$RUNNER_TEMP/runtime-inspect.json"
# Docker 28+ save format has combined OCI and Docker manifests. If not exact supported archive, fail (no fallback).
tarfile="$RUNNER_TEMP/sunspec-image-linux-$EXPECTED_ARCH.raw.tar"
docker image save --output "$tarfile" "$tag"
python3 ci/sunspec-package/verify.py archive "$src" "$RUNNER_TEMP" "$out" "$EXPECTED_ARCH" "$tag"
