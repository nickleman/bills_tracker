# Tailwind CSS CLI Integration — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the `cdn.tailwindcss.com` runtime script in `app/templates/base.html` with a Tailwind v4 standalone CLI build pipeline that emits `app/static/css/site.css`.

**Architecture:** A single standalone Tailwind v4 binary lives at `./bin/tailwindcss` (gitignored, installed via a fetch script). Source CSS at `assets/css/input.css` declares the import, content sources, and the existing `primary` green theme. Two shell scripts wrap the binary for one-shot prod builds and watch-mode dev. The generated `site.css` is committed to git so deploys do not need the CLI.

**Tech Stack:** Tailwind CSS v4 standalone CLI (single Linux x64 binary), POSIX shell scripts, FastAPI + Jinja2 (existing).

**Reference spec:** `docs/superpowers/specs/2026-05-25-tailwind-cli-design.md`

---

## File Structure

**Files created:**
- `assets/css/input.css` — Tailwind v4 build source
- `bin/tailwindcss` — downloaded binary (gitignored, not committed)
- `scripts/install-tailwind.sh` — fetches the binary
- `scripts/build-css.sh` — one-shot minified build
- `scripts/watch-css.sh` — dev watch loop
- `app/static/css/site.css` — generated output (committed)

**Files modified:**
- `.gitignore` — add `bin/tailwindcss`
- `app/templates/base.html` — remove CDN `<script>` + inline config, add `<link>` to `site.css`

**Note on testing:** This plan has no unit tests because every change is shell-scripts, static config, or a template tag swap. Verification is done by running the scripts and visually checking the rendered app. Each task includes explicit verification commands and expected output.

---

### Task 1: Gitignore the binary

**Files:**
- Modify: `.gitignore`

- [ ] **Step 1: Add `bin/tailwindcss` under the existing "Custom additions" block**

Edit `.gitignore`. Locate the existing block at the top:

```
# Custom additions
logs
.env.dev
tailwindcss/node_modules/
```

Change it to:

```
# Custom additions
logs
.env.dev
tailwindcss/node_modules/
bin/tailwindcss
```

- [ ] **Step 2: Verify the rule is active**

Run: `git check-ignore -v bin/tailwindcss`
Expected: prints `.gitignore:N:bin/tailwindcss	bin/tailwindcss` (some line number N). Exit code 0.

If that command exits 1 with no output, the rule isn't being matched — recheck the spelling and that you saved the file.

- [ ] **Step 3: Commit**

```bash
git add .gitignore
git commit -m "Gitignore bin/tailwindcss for upcoming CLI binary"
```

---

### Task 2: Install script

**Files:**
- Create: `scripts/install-tailwind.sh`

- [ ] **Step 1: Create `scripts/install-tailwind.sh`**

```bash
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
```

- [ ] **Step 2: Make it executable**

Run: `chmod +x scripts/install-tailwind.sh`
Expected: no output, exit 0.

- [ ] **Step 3: Run the installer**

Run: `./scripts/install-tailwind.sh`
Expected: prints `Downloading Tailwind v4.1.0 -> bin/tailwindcss`, downloads ~100MB, then prints `Installed: ≈ tailwindcss v4.1.0` (or similar first line of the binary's help output). Exit 0.

If the URL 404s, the pinned version doesn't exist for that asset name. Check https://github.com/tailwindlabs/tailwindcss/releases for the latest v4 tag and update `TAILWIND_VERSION` in the script.

- [ ] **Step 4: Verify the binary runs and is gitignored**

Run: `./bin/tailwindcss --help | head -n 1`
Expected: a line that mentions `tailwindcss` and a version.

Run: `git status --short`
Expected: `bin/tailwindcss` does NOT appear in the output (it's gitignored). The only untracked file should be `scripts/install-tailwind.sh`.

- [ ] **Step 5: Verify idempotency**

Run: `./scripts/install-tailwind.sh`
Expected: prints `bin/tailwindcss already exists; skipping download. Delete it to re-install.` Exit 0. No download happens.

- [ ] **Step 6: Commit**

```bash
git add scripts/install-tailwind.sh
git commit -m "Add Tailwind v4 standalone CLI install script"
```

---

### Task 3: Source CSS file

**Files:**
- Create: `assets/css/input.css`

- [ ] **Step 1: Create `assets/css/input.css`**

```css
@import "tailwindcss";

@source "../../app/templates/**/*.html";
@source "../../app/static/js/**/*.js";

@theme {
  --color-primary: #15803d;
  --color-primary-dark: #166534;
}
```

The two `@source` paths are relative to this file. From `assets/css/input.css`:
- `..` resolves to `assets/`
- `../..` resolves to the project root
- So `../../app/templates/**/*.html` resolves to `<project-root>/app/templates/**/*.html`.

The `@theme` block reproduces the `primary` and `primary-dark` colors that currently live inline in `base.html`. In Tailwind v4, theme custom properties automatically generate matching utility classes — `bg-primary`, `text-primary-dark`, etc. — so existing template markup needs no changes.

- [ ] **Step 2: Verify the build can read it**

Run: `./bin/tailwindcss -i assets/css/input.css -o /tmp/tw-smoke.css 2>&1 | tail -5`
Expected: success message like `Done in NNms`. The file `/tmp/tw-smoke.css` exists and is non-empty.

Run: `head -3 /tmp/tw-smoke.css`
Expected: starts with comments or `:root { ... }` (CSS custom properties). The file should contain at least the Tailwind preflight.

Run: `rm /tmp/tw-smoke.css`

- [ ] **Step 3: Commit**

```bash
git add assets/css/input.css
git commit -m "Add Tailwind v4 source CSS with primary green theme"
```

---

### Task 4: Build and watch scripts

**Files:**
- Create: `scripts/build-css.sh`
- Create: `scripts/watch-css.sh`

- [ ] **Step 1: Create `scripts/build-css.sh`**

```bash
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
```

- [ ] **Step 2: Create `scripts/watch-css.sh`**

```bash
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
```

- [ ] **Step 3: Make both executable**

Run: `chmod +x scripts/build-css.sh scripts/watch-css.sh`
Expected: no output, exit 0.

- [ ] **Step 4: Test the missing-binary error path**

Run: `mv bin/tailwindcss /tmp/tw-saved && ./scripts/build-css.sh; echo "exit=$?"; mv /tmp/tw-saved bin/tailwindcss`
Expected: stderr prints `Error: ./bin/tailwindcss is missing or not executable.` and `Run ./scripts/install-tailwind.sh first.`; `exit=1`. The binary is restored after.

- [ ] **Step 5: Commit**

```bash
git add scripts/build-css.sh scripts/watch-css.sh
git commit -m "Add Tailwind build and watch scripts"
```

---

### Task 5: Update base template to use built CSS

**Files:**
- Modify: `app/templates/base.html` (lines 8 and 10-20 in the current file)

- [ ] **Step 1: Open `app/templates/base.html`. The current `<head>` contains lines 8-20:**

```html
  <script src="https://cdn.tailwindcss.com"></script>
  <script src="https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js"></script>
  <script>
    tailwind.config = {
      theme: {
        extend: {
          colors: {
            primary: { DEFAULT: '#15803d', dark: '#166534' }
          }
        }
      }
    }
  </script>
```

- [ ] **Step 2: Replace that block with:**

```html
  <link rel="stylesheet" href="{{ url_for('static', path='/css/site.css') }}" />
  <script src="https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js"></script>
```

The `cdn.tailwindcss.com` script is gone, the inline `tailwind.config` block is gone, and the htmx script is preserved verbatim. The new `<link>` tag uses the same `url_for('static', ...)` pattern that the favicon already uses on line 7.

- [ ] **Step 3: Verify the template still renders (syntax check via Jinja)**

Run: `uv run python -c "from jinja2 import Environment, FileSystemLoader; Environment(loader=FileSystemLoader('app/templates')).get_template('base.html')"`
Expected: no output, exit 0. (If Jinja syntax is broken, this raises a `TemplateSyntaxError`.)

- [ ] **Step 4: Do NOT commit yet — wait until Task 6 produces `site.css` so the commit is atomic**

---

### Task 6: Generate initial site.css

**Files:**
- Create: `app/static/css/site.css` (via build script)

- [ ] **Step 1: Run the production build**

Run: `./scripts/build-css.sh`
Expected: prints something like `Done in NNms`. Exit 0.

- [ ] **Step 2: Verify the output exists, is non-empty, and is minified**

Run: `ls -lh app/static/css/site.css`
Expected: file exists, size is at least 5KB (Tailwind preflight + utilities used in current templates).

Run: `wc -l app/static/css/site.css`
Expected: a small number of lines (minified output is usually 1-3 lines). If you see hundreds of lines, `--minify` didn't take effect.

Run: `grep -c "primary" app/static/css/site.css`
Expected: at least 1 — confirms our theme variable made it into the output.

- [ ] **Step 3: Commit the template change AND the generated CSS together**

```bash
git add app/templates/base.html app/static/css/site.css
git commit -m "Switch base template from Tailwind CDN to built site.css"
```

---

### Task 7: Manual verification in the browser

**Files:** none

- [ ] **Step 1: Start the app**

Run: `uv run main.py`
Expected: uvicorn boots on `127.0.0.1:8080`. Leave it running for the next steps (or use `run_in_background`).

- [ ] **Step 2: Confirm the rendered page no longer references the CDN**

Run: `curl -s http://127.0.0.1:8080/ | grep -E "(cdn\.tailwindcss\.com|site\.css)"`
Expected output (order may vary):

```
  <link rel="stylesheet" href="/static/css/site.css" />
```

The line referencing `cdn.tailwindcss.com` MUST NOT appear. If it does, the template change in Task 5 didn't land.

- [ ] **Step 3: Confirm `site.css` is served with a 200**

Run: `curl -sI http://127.0.0.1:8080/static/css/site.css | head -n 1`
Expected: `HTTP/1.1 200 OK`.

- [ ] **Step 4: Visual check in browser**

Open http://127.0.0.1:8080/ in a browser. Verify:
- Sidebar background is dark slate (slate-800).
- Sidebar text is light slate, page background is `slate-50`.
- The "💸 Bills Tracker" header reads in bold white.
- Active nav item (Dashboard, by default) has the `slate-700` background.
- Hovering inactive nav items darkens their background.

Repeat for `/bills` and `/payments` — the active state should follow the URL.

If any of these look wrong, the most likely cause is missing utilities (an `@source` glob didn't catch a template path). Re-run `./scripts/build-css.sh` and refresh.

- [ ] **Step 5: Stop the dev server (Ctrl-C, or kill the background task).**

- [ ] **Step 6: Nothing to commit. This task is verification-only.**

---

## Self-Review

### Spec coverage

| Spec requirement | Task |
|---|---|
| Standalone v4 binary at `./bin/tailwindcss` | Task 2 |
| Pinned version variable in install script | Task 2 |
| Install script idempotent (skip if file exists) | Task 2 step 5 |
| `assets/css/input.css` with `@import`, `@source`, `@theme` | Task 3 |
| Theme reproduces existing `primary` / `primary-dark` colors | Task 3 |
| `scripts/build-css.sh` — one-shot minified | Task 4 |
| `scripts/watch-css.sh` — `--watch` mode | Task 4 |
| Build scripts exit non-zero with help if binary missing | Task 4 step 4 |
| `base.html` drops CDN script and inline config | Task 5 |
| `base.html` adds `<link>` to `site.css` | Task 5 |
| `bin/tailwindcss` gitignored | Task 1 |
| `site.css` committed to git | Task 6 step 3 |
| Visual parity after switchover | Task 7 |

All acceptance criteria from the spec are covered.

### Placeholder scan

No "TBD", "TODO", "handle edge cases" wording. Every script file is shown in full. Every command has an expected output.

### Type / name consistency

- Binary path: `./bin/tailwindcss` — consistent across Tasks 1, 2, 4.
- Input path: `assets/css/input.css` — consistent across Tasks 3, 4.
- Output path: `app/static/css/site.css` — consistent across Tasks 4, 6, 7.
- Theme tokens: `--color-primary` / `--color-primary-dark` — match the existing template's `bg-primary` / `bg-primary-dark` class usage.
