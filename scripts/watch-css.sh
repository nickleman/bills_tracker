#!/bin/sh
# Dev watch loop: rebuild app/static/css/site.css on changes to
# assets/css/input.css or any file under app/templates/ or app/static/js/.

set -eu

BIN="./bin/tailwindcss"
INPUT="assets/css/input.css"
OUTPUT="app/static/css/site.css"

if [ ! -x "$BIN" ]; then
  echo "Error: $BIN is missing or not executable." >&2
  echo "Run ./scripts/install-tailwind.sh first." >&2
  exit 1
fi

exec "$BIN" -i "$INPUT" -o "$OUTPUT" --watch
