#!/bin/sh
# Downloads the pinned Tailwind v4 standalone CLI binary into ./bin/tailwindcss.
# Idempotent: skips download if bin/tailwindcss already exists.
# To upgrade: delete bin/tailwindcss (or bump TAILWIND_VERSION) and re-run.

set -eu

TAILWIND_VERSION="v4.1.0"
TARGET="bin/tailwindcss"
URL="https://github.com/tailwindlabs/tailwindcss/releases/download/${TAILWIND_VERSION}/tailwindcss-linux-x64"

if [ -f "$TARGET" ]; then
  echo "$TARGET already exists; skipping download. Delete it to re-install."
  exit 0
fi

mkdir -p bin
echo "Downloading Tailwind ${TAILWIND_VERSION} -> ${TARGET}"
curl -fL --proto '=https' --tlsv1.2 -o "$TARGET" "$URL"
chmod +x "$TARGET"
echo "Installed: $($TARGET --help | head -n 1)"
