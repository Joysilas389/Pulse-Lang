#!/usr/bin/env sh
# Runs every example: passing programs, programs the verifier rejects, and runtime safety stops.
cd "$(dirname "$0")"
for f in examples/*.pulse examples/errors/*.pulse examples/runtime/*.pulse; do
  echo "================================================================"
  echo "\$ pulse run $f"
  PYTHONPATH=. python3 -m pulse run "$f" 2>&1
  echo "(exit code $?)"
done
