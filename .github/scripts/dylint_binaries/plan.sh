#!/usr/bin/env bash
# Decide what the Dylint binaries workflow builds and whether it publishes.
#
# Reads EVENT (the event name), DRY_RUN, INPUT_TAG, REF_NAME and SHA from the environment and
# appends `ref`, `tag` and `publish` to the file named by GITHUB_OUTPUT. Exits 1 if a manual
# publish names a tag that does not match `binaries-v*`.
#
# - push (a `binaries-v*` tag): build that tag and publish it;
# - pull_request, or workflow_dispatch with `dry_run` true: build the commit, publish nothing;
# - workflow_dispatch with `dry_run` off: build and publish the tag named in INPUT_TAG.
set -euo pipefail

if [[ "${EVENT:?}" = push ]]; then
  ref=${REF_NAME:?} tag=${REF_NAME:?} publish=true
elif [[ "$EVENT" = pull_request || "${DRY_RUN:-}" = true ]]; then
  ref=${SHA:?} tag="" publish=false
else
  [[ "${INPUT_TAG:-}" == binaries-v* ]] || { echo "::error::tag must match binaries-v*"; exit 1; }
  ref=$INPUT_TAG tag=$INPUT_TAG publish=true
fi
{
  echo "ref=$ref"
  echo "tag=$tag"
  echo "publish=$publish"
} >>"${GITHUB_OUTPUT:?}"
