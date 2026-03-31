#!/usr/bin/env bash
set -euo pipefail

# Build Lambda deployment packages locally.
# Usage: ./scripts/deploy.sh

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

echo "==> Cleaning previous build"
rm -rf "$PROJECT_DIR/dist"

# --- Ingest Lambda ---
echo "==> Building ingest package"
mkdir -p "$PROJECT_DIR/dist/ingest-pkg"
pip install -r "$PROJECT_DIR/requirements.txt" -t "$PROJECT_DIR/dist/ingest-pkg/" --quiet
cp "$PROJECT_DIR/src/ingest.py" "$PROJECT_DIR/dist/ingest-pkg/"
cd "$PROJECT_DIR/dist/ingest-pkg" && zip -r "$PROJECT_DIR/dist/ingest.zip" . -q

# --- Query Lambda ---
echo "==> Building query package"
mkdir -p "$PROJECT_DIR/dist/query-pkg"
pip install -r "$PROJECT_DIR/requirements.txt" -t "$PROJECT_DIR/dist/query-pkg/" --quiet
cp "$PROJECT_DIR/src/query.py" "$PROJECT_DIR/dist/query-pkg/"
cd "$PROJECT_DIR/dist/query-pkg" && zip -r "$PROJECT_DIR/dist/query.zip" . -q

echo "==> Done"
ls -lh "$PROJECT_DIR/dist/"*.zip
echo ""
echo "Next steps:"
echo "  cd terraform && terraform plan -out=tfplan"
echo "  terraform apply tfplan"
