#!/bin/sh
# One-shot minified production build of app/static/css/site.css.

set -eu

BIN="./bin/tailwindcss"
INPUT="assets/css/input.css"
OUTPUT="app/static/css/site.css"

if [ ! -x "$BIN" ]; then
  echo "Error: $BIN is missing or not executable." >&2
  echo "Run ./scripts/install-tailwind.sh first." >&2
  exit 1
fi

exec "$BIN" -i "$INPUT" -o "$OUTPUT" --minify
