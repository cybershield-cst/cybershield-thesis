#!/usr/bin/env bash
# Resolves what a release deploys, for .github/workflows/deploy.yml (resolve job).
# Writes tag, commit, backend_sha, frontend_sha, backend_digest and frontend_digest to
# $GITHUB_OUTPUT.
#
#   * The release is a v* tag on a commit on main (workflow_dispatch: only from main).
#   * For each service, the build to deploy is the image CI published for the newest
#     main commit at or before the release that changed the service. CI publishes only
#     on pushes to main that touch the paths in that workflow's on.push.paths (read from
#     the workflow itself, so the two can't drift apart), tagging the image
#     sha-<pushed commit>.
#   * Walks main's first-parent history: with "merge via PR" each push to main is one
#     merge commit and that is the commit CI built, not the feature-branch commits
#     behind it. A direct push of several commits builds only the pushed head, which may
#     come after the last commit that touched the service; so if the newest touching
#     commit has no image, the following first-parent commits up to the release are
#     tried, oldest first. They change nothing in the service, so their image (if any)
#     is the same build of it.
#   * Manual runs of backend.yml / frontend.yml never publish (their push steps require
#     a push event on main), so they can't put an unexpected build on :latest.
#
# Env: EVENT, REF, REF_NAME, INPUT_TAG, BACKEND_IMAGE, FRONTEND_IMAGE, GITHUB_OUTPUT.
# Needs git (full history), docker buildx (logged in to ghcr.io), jq and yq.
set -euo pipefail

fail() { echo "::error::$*" >&2; exit 1; }

MAX_CANDIDATES=50

release_tag() {
  if [ "$EVENT" = "workflow_dispatch" ]; then
    [ "$REF" = "refs/heads/main" ] || fail "Run this workflow from main (got $REF)"
    echo "$INPUT_TAG"
  else
    echo "$REF_NAME"
  fi
}

# The workflow's on.push.paths as git pathspecs (same glob syntax)
pathspecs() {
  command -v yq >/dev/null || fail "yq is required to read $1"
  yq -r '.["on"].push.paths[]' "$1" | sed 's/^/:(glob)/'
}

image_digest() {
  local d
  d=$(docker buildx imagetools inspect "$1" --format '{{json .Manifest}}' 2>/dev/null | jq -r '.digest' 2>/dev/null) || true
  [[ "$d" =~ ^sha256:[0-9a-f]{64}$ ]] && echo "$d"
}

# Prints "<build commit> <digest>" for one service
resolve_build() {
  local name="$1" image="$2" workflow="$3" last c d
  local -a specs later
  mapfile -t specs < <(pathspecs "$workflow")
  [ "${#specs[@]}" -gt 0 ] || fail "No on.push.paths in $workflow"
  last=$(git log -1 --first-parent --format=%H "$COMMIT" -- "${specs[@]}")
  [ -n "$last" ] || fail "No commit on main up to $COMMIT changes the $name"
  mapfile -t later < <(git rev-list --first-parent --reverse "$last..$COMMIT" | head -n "$MAX_CANDIDATES")
  for c in "$last" "${later[@]}"; do
    if d=$(image_digest "$image:sha-$c"); then
      echo "$c $d"
      return 0
    fi
  done
  fail "No published $name image for $last or the main commits after it up to $COMMIT. Did CI for that push pass? (Merge via PR so each push to main is one commit that CI builds.)"
}

# Fail before scanning if the production branch can't be fast-forwarded: it must be a
# commit on main (deployed by the old workflow) or a pinned deploy commit made by
# scripts/production_commit.sh (it carries deploy/production-release.env).
check_production_branch() {
  local prod
  git fetch --quiet origin production 2>/dev/null || return 0  # no production branch yet
  prod=$(git rev-parse refs/remotes/origin/production)
  if git cat-file -e "$prod:deploy/production-release.env" 2>/dev/null; then return 0; fi
  if git merge-base --is-ancestor "$prod" origin/main; then return 0; fi
  fail "origin/production ($prod) is neither a commit on main nor a pinned deploy commit, so it can't be fast-forwarded. One-time manual reset by a maintainer: find the main commit production runs today and run 'git push origin +<that-commit>:refs/heads/production' (see scripts/production_commit.sh). Then rerun this deployment."
}

TAG=$(release_tag)
[[ "$TAG" =~ ^v[0-9A-Za-z._-]+$ ]] || fail "Not a release tag: '$TAG'"
git fetch --quiet --force origin "refs/tags/$TAG:refs/tags/$TAG" main || fail "Tag $TAG does not exist"
COMMIT=$(git rev-parse --verify --quiet "refs/tags/$TAG^{commit}") || fail "Tag $TAG does not exist"
git merge-base --is-ancestor "$COMMIT" origin/main || fail "$TAG ($COMMIT) is not on main; only commits on main can be promoted"
check_production_branch

read -r BACKEND_SHA BACKEND_DIGEST < <(resolve_build backend "$BACKEND_IMAGE" .github/workflows/backend.yml)
read -r FRONTEND_SHA FRONTEND_DIGEST < <(resolve_build frontend "$FRONTEND_IMAGE" .github/workflows/frontend.yml)
if [ -z "${BACKEND_DIGEST:-}" ] || [ -z "${FRONTEND_DIGEST:-}" ]; then
  fail "Could not resolve the release images"
fi

{
  echo "tag=$TAG"
  echo "commit=$COMMIT"
  echo "backend_sha=$BACKEND_SHA"
  echo "backend_digest=$BACKEND_DIGEST"
  echo "frontend_sha=$FRONTEND_SHA"
  echo "frontend_digest=$FRONTEND_DIGEST"
} >> "$GITHUB_OUTPUT"
echo "Release $TAG = $COMMIT: backend build $BACKEND_SHA ($BACKEND_DIGEST), frontend build $FRONTEND_SHA ($FRONTEND_DIGEST)"
