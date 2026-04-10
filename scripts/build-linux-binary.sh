#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cd "$ROOT_DIR"

if ! command -v pyinstaller >/dev/null 2>&1; then
  echo "pyinstaller is not installed. Activate your venv and run: pip install pyinstaller" >&2
  exit 1
fi

rm -rf build dist

pyinstaller \
  --onefile \
  --name sippulse \
  sippulse.py

echo
echo "Built standalone binary at: $ROOT_DIR/dist/sippulse"
