#!/usr/bin/env bash
# Rewrite the pinned, hashed requirement files. Run after changing a *.in file, with Python 3.13.
set -euo pipefail
cd "$(dirname "$0")/.."
for name in requirements requirements-dev; do
  CUSTOM_COMPILE_COMMAND=scripts/lock.sh pip-compile --quiet --strip-extras --allow-unsafe --generate-hashes --output-file "$name.txt" "$name.in"
done
