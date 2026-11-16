#!/usr/bin/env bash
# Checks which builds staging runs, for the deploy gate (.github/workflows/deploy.yml).
#
#   staging_versions.sh check            exit 0 only if staging runs the expected builds
#   staging_versions.sh wait <seconds>   poll until it does, or fail after <seconds>
#   staging_versions.sh digests          exit 0 only if the registry's :latest (what
#                                        staging pulls) and sha-<build> tags both still
#                                        point at the digests being promoted
#
# Env: AUDIT_URL (staging base URL), BACKEND_SHA and FRONTEND_SHA (the expected build
# commits), optional REDEPLOY_URL (POSTed every 5 minutes while waiting, e.g. a Dokploy
# deploy webhook, so staging pulls the newly published :latest images).
# The backend reports its build commit at /api/health ("version"), the frontend at
# /version.txt (both baked in at build time from the GIT_SHA build-arg).
set -euo pipefail

: "${BACKEND_SHA:?BACKEND_SHA is required}"
: "${FRONTEND_SHA:?FRONTEND_SHA is required}"

# The version endpoints prove which commit staging runs, not which digest: a CI rerun can
# republish the same commit as a new digest. "digests" closes that gap by checking that
# the tags staging deploys from still resolve to the digests promoted to production.
# (Stronger, future work: deploy staging by digest too, so it provably runs the image.)
# Env for "digests": BACKEND_IMAGE, FRONTEND_IMAGE, BACKEND_DIGEST, FRONTEND_DIGEST.
image_digest() {
  docker buildx imagetools inspect "$1" --format '{{json .Manifest}}' 2>/dev/null | jq -r '.digest' 2>/dev/null || true
}

check_digests() {
  : "${BACKEND_IMAGE:?}" "${FRONTEND_IMAGE:?}" "${BACKEND_DIGEST:?}" "${FRONTEND_DIGEST:?}"
  local ok=0 ref want got
  for pair in "$BACKEND_IMAGE:latest $BACKEND_DIGEST" "$BACKEND_IMAGE:sha-$BACKEND_SHA $BACKEND_DIGEST"               "$FRONTEND_IMAGE:latest $FRONTEND_DIGEST" "$FRONTEND_IMAGE:sha-$FRONTEND_SHA $FRONTEND_DIGEST"; do
    ref=${pair% *}
    want=${pair#* }
    got=$(image_digest "$ref")
    if [ "$got" = "$want" ]; then
      echo "$ref = $want"
    else
      echo "::error::$ref is ${got:-missing}, not the promoted $want (CI rerun or a newer push?)"
      ok=1
    fi
  done
  return "$ok"
}

backend_version() {
  curl -fsS --max-time 15 "$AUDIT_URL/api/health" 2>/dev/null | jq -r '.version // empty' 2>/dev/null || true
}

frontend_version() {
  # Query string defeats any cache in front of nginx
  curl -fsS --max-time 15 "$AUDIT_URL/version.txt?t=$(date +%s)" 2>/dev/null | tr -d '[:space:]' || true
}

matches() {
  local backend frontend
  backend=$(backend_version)
  frontend=$(frontend_version)
  echo "staging runs backend ${backend:-unknown} (want $BACKEND_SHA), frontend ${frontend:-unknown} (want $FRONTEND_SHA)"
  [ "$backend" = "$BACKEND_SHA" ] && [ "$frontend" = "$FRONTEND_SHA" ]
}

request_redeploy() {
  if [ -n "${REDEPLOY_URL:-}" ]; then
    if curl -fsS -X POST --max-time 30 -o /dev/null "$REDEPLOY_URL" 2>/dev/null; then
      echo "Requested a staging redeploy"
    else
      echo "::warning::Staging redeploy request failed"
    fi
  fi
}

wait_for_builds() {
  local timeout="$1" deadline next_redeploy=0 now
  deadline=$(( $(date +%s) + timeout ))
  until matches; do
    now=$(date +%s)
    if [ "$now" -ge "$deadline" ]; then
      echo "::error::Staging did not run the release builds within ${timeout}s. Check that CI published them and staging redeployed; if staging already runs a newer main commit, tag that commit instead."
      return 1
    fi
    if [ "$now" -ge "$next_redeploy" ]; then
      request_redeploy
      next_redeploy=$(( now + 300 ))
    fi
    sleep 30
  done
}

case "${1:-}" in
  check) : "${AUDIT_URL:?AUDIT_URL is required}"; matches ;;
  wait) : "${AUDIT_URL:?AUDIT_URL is required}"; wait_for_builds "${2:-1800}" ;;
  digests) check_digests ;;
  *) echo "usage: $0 check | wait <seconds> | digests" >&2; exit 2 ;;
esac
