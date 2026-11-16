#!/usr/bin/env bash
# Builds the commit that the deploy workflow pushes to the production branch
# (.github/workflows/deploy.yml, promote job). Prints commit=<sha> to $GITHUB_OUTPUT.
#
# The commit's tree is the release commit's tree with docker-compose.prod.yml's app
# images pinned to the scanned digests (image: <repo>@sha256:...), plus
# deploy/production-release.env recording what was deployed. Its parents are the current
# production head and the release commit, so pushing it is a fast-forward: no --force,
# and production's history keeps every earlier deployment.
#
# Refuses to:
#   * deploy a commit that isn't on main;
#   * deploy a release older than (not descending from) the one in production, so a
#     stale or replayed tag can't roll production back. A deliberate rollback is a new
#     tag on main (e.g. a revert commit).
#
# First deploy with this script: production must be a commit on main (as the previous
# workflow force-pushed it) or an earlier pinned deploy commit; resolve_release.sh checks
# this before scanning. If it is neither (e.g. it was once force-pushed from a feature
# branch), a maintainer resets it once by hand to the main commit production runs today:
#   git push origin +<main-commit>:refs/heads/production
# This is the only force push; every deploy after it is a fast-forward.
#
# Env: TAG, COMMIT, BACKEND_IMAGE, FRONTEND_IMAGE, BACKEND_DIGEST, FRONTEND_DIGEST,
#      BACKEND_SHA, FRONTEND_SHA, GITHUB_OUTPUT.
set -euo pipefail

for v in TAG COMMIT BACKEND_IMAGE FRONTEND_IMAGE BACKEND_DIGEST FRONTEND_DIGEST BACKEND_SHA FRONTEND_SHA GITHUB_OUTPUT; do
  if [ -z "${!v:-}" ]; then echo "::error::$v is required" >&2; exit 1; fi
done
for d in "$BACKEND_DIGEST" "$FRONTEND_DIGEST"; do
  [[ "$d" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "::error::Not an image digest: $d"; exit 1; }
done

COMPOSE=docker-compose.prod.yml
RELEASE_FILE=deploy/production-release.env

fail() { echo "::error::$*"; exit 1; }

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git fetch --quiet origin main
git fetch --quiet origin production 2>/dev/null || true
PREV=$(git rev-parse -q --verify refs/remotes/origin/production || true)

git merge-base --is-ancestor "$COMMIT" origin/main || fail "$COMMIT is not on main"

if [ -n "$PREV" ]; then
  # Production heads made by this script record their release; older ones (force-pushed
  # by the previous workflow) are the release commit itself
  PREV_RELEASE=$(git show "$PREV:$RELEASE_FILE" 2>/dev/null | sed -n 's/^RELEASE_COMMIT=//p' || true)
  BASE="${PREV_RELEASE:-$PREV}"
  git merge-base --is-ancestor "$BASE" "$COMMIT" \
    || fail "Production runs $BASE, which $TAG ($COMMIT) does not descend from: refusing to roll back or switch history"
fi

# Fresh copy of the release tree (discard anything a previous step left in the work tree)
git checkout --quiet --force --detach "$COMMIT"
sed -i -E \
  -e "s#\\\$\{CST_BACKEND_IMAGE:\?[^}]*\}#${BACKEND_IMAGE}@${BACKEND_DIGEST}#g" \
  -e "s#\\\$\{CST_FRONTEND_IMAGE:\?[^}]*\}#${FRONTEND_IMAGE}@${FRONTEND_DIGEST}#g" \
  "$COMPOSE"

# Exactly the expected pins, nothing left unpinned
if grep -n 'CST_[A-Z]*_IMAGE' "$COMPOSE"; then fail "Unpinned image placeholder left in $COMPOSE"; fi
if grep -nE 'image: *ghcr\.io/[^ ]*cybershield-thesis-[a-z]+:' "$COMPOSE"; then fail "App image pinned by tag, not digest"; fi
[ "$(grep -cF "image: ${BACKEND_IMAGE}@${BACKEND_DIGEST}" "$COMPOSE")" -eq 2 ] || fail "Expected backend and worker pinned to $BACKEND_DIGEST"
[ "$(grep -cF "image: ${FRONTEND_IMAGE}@${FRONTEND_DIGEST}" "$COMPOSE")" -eq 1 ] || fail "Expected web pinned to $FRONTEND_DIGEST"

mkdir -p "$(dirname "$RELEASE_FILE")"
cat > "$RELEASE_FILE" <<EOF
# Written by scripts/production_commit.sh: what the production branch deploys.
RELEASE_TAG=$TAG
RELEASE_COMMIT=$COMMIT
BACKEND_BUILD_COMMIT=$BACKEND_SHA
BACKEND_IMAGE=${BACKEND_IMAGE}@${BACKEND_DIGEST}
FRONTEND_BUILD_COMMIT=$FRONTEND_SHA
FRONTEND_IMAGE=${FRONTEND_IMAGE}@${FRONTEND_DIGEST}
EOF

git add "$COMPOSE" "$RELEASE_FILE"
TREE=$(git write-tree)
PARENTS=(-p "$COMMIT")
if [ -n "$PREV" ]; then PARENTS=(-p "$PREV" -p "$COMMIT"); fi
NEW=$(git commit-tree "$TREE" "${PARENTS[@]}" \
  -m "Deploy $TAG to production" \
  -m "Release commit $COMMIT. Backend ${BACKEND_IMAGE}@${BACKEND_DIGEST} (build $BACKEND_SHA), frontend ${FRONTEND_IMAGE}@${FRONTEND_DIGEST} (build $FRONTEND_SHA), as scanned on staging.")
echo "commit=$NEW" >> "$GITHUB_OUTPUT"
echo "Built production commit $NEW"
