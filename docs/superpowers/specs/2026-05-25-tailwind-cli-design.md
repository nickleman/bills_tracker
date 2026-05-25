# Tailwind CSS CLI Integration

**Status:** Approved
**Date:** 2026-05-25

## Goal

Replace the `cdn.tailwindcss.com` script in `app/templates/base.html` with a build pipeline driven by the Tailwind v4 standalone CLI. Generated CSS is served from `app/static/css/site.css` and committed to git so production deploys do not need the CLI.

## Motivation

The CDN script is a development-only convenience: it ships an unoptimized runtime that scans the DOM on every page load and prints a console warning. Moving to the CLI produces a static, minified stylesheet, removes the third-party CDN request, and gives us a stable theme configuration in CSS rather than inline JS.

## Scope

In scope:

- Add the Tailwind v4 standalone CLI binary to the project at `./bin/tailwindcss` (gitignored).
- Add an install script that downloads a pinned binary version.
- Add `assets/css/input.css` as the build source, including the existing `primary` green theme colors.
- Add build and watch scripts.
- Update `app/templates/base.html` to link the generated stylesheet and remove the CDN script + inline config.
- Commit an initial built `app/static/css/site.css`.

Out of scope:

- PostCSS, additional Tailwind plugins, or custom build tooling beyond the standalone CLI.
- CI checks that enforce `site.css` is up to date.
- Process-manager integration for the watch process (supervisor, systemd, foreman, etc.).
- Cross-platform install (binary is Linux x64 only for now; flagged as a future task).

## Design

### Directory layout

```
.
├── assets/
│   └── css/
│       └── input.css                  # build source
├── bin/
│   └── tailwindcss                    # gitignored; produced by install script
├── scripts/
│   ├── install-tailwind.sh
│   ├── build-css.sh
│   └── watch-css.sh
└── app/static/css/
    └── site.css                       # committed build output
```

### Source CSS

`assets/css/input.css` contains the Tailwind import, content sources, and the theme that currently lives inline in `base.html`:

```css
@import "tailwindcss";

@source "../../app/templates/**/*.html";
@source "../../app/static/js/**/*.js";

@theme {
  --color-primary: #15803d;
  --color-primary-dark: #166534;
}
```

The `@source` directives tell the v4 CLI which files to scan for class usage. Paths are relative to `input.css`.

The `@theme` block defines the same `primary` and `primary-dark` colors that the inline `tailwind.config` block in `base.html` currently defines. In v4, theme tokens declared as CSS custom properties automatically become utility classes (`bg-primary`, `text-primary-dark`, etc.), so existing template markup continues to work without changes.

### Template change

In `app/templates/base.html`, remove:

- The `<script src="https://cdn.tailwindcss.com"></script>` tag.
- The inline `<script>tailwind.config = { ... }</script>` block.

Add inside `<head>`:

```html
<link rel="stylesheet" href="{{ url_for('static', path='/css/site.css') }}" />
```

No other template changes are required; all existing utility classes are emitted by the CLI based on `@source` scanning.

### Scripts

All scripts are POSIX `sh`, made executable, and live in `scripts/`.

**`scripts/install-tailwind.sh`** — downloads the pinned Tailwind v4 binary into `bin/tailwindcss`:

- Pin the version at the top of the script as a shell variable (e.g. `TAILWIND_VERSION=v4.0.0`).
- Download `tailwindcss-linux-x64` from `https://github.com/tailwindlabs/tailwindcss/releases/download/${TAILWIND_VERSION}/tailwindcss-linux-x64`.
- `chmod +x` the result.
- Idempotent: if `bin/tailwindcss` already exists, exit early without re-downloading. To upgrade, the user deletes `bin/tailwindcss` (or bumps `TAILWIND_VERSION` and deletes the file) and re-runs the script.

**`scripts/build-css.sh`** — one-shot minified production build:

```sh
./bin/tailwindcss -i assets/css/input.css -o app/static/css/site.css --minify
```

**`scripts/watch-css.sh`** — development watch loop:

```sh
./bin/tailwindcss -i assets/css/input.css -o app/static/css/site.css --watch
```

Both build scripts should exit non-zero with a helpful message if `bin/tailwindcss` is missing, pointing the user at `scripts/install-tailwind.sh`.

### `.gitignore`

Add:

```
bin/tailwindcss
```

`app/static/css/site.css` is **not** gitignored — it is committed so deploys do not require the CLI.

### Developer workflow

1. First-time clone: `./scripts/install-tailwind.sh`.
2. Daily dev: `./scripts/watch-css.sh` in one terminal, `uv run main.py` in another.
3. Before commit / before opening a PR: `./scripts/build-css.sh` to regenerate the minified `site.css`, then commit the result alongside the template/CSS changes that produced it.

## Risks and open items

- **Linux x64 only.** The install script targets a single platform binary. If the project ever needs to be developed on macOS or arm64, the install script needs an OS/arch switch. Flagged here; not solved in this change since this is a single-developer project on a Linux workstation.
- **Stale `site.css` in commits.** Because `site.css` is committed, it can drift out of sync with templates if a developer forgets to rebuild. No automated check is included in this design; a pre-commit hook is a reasonable future addition.
- **`@source` coverage.** If a future feature adds a new templates directory outside `app/templates/`, the `@source` directives in `input.css` must be extended or those classes will not be emitted.

## Acceptance criteria

- `./scripts/install-tailwind.sh` produces a working `bin/tailwindcss` and is idempotent on re-run.
- `./scripts/build-css.sh` produces `app/static/css/site.css` that is non-empty and minified.
- `./scripts/watch-css.sh` rebuilds `site.css` on changes to `assets/css/input.css` or any file under `app/templates/`.
- After running `uv run main.py`, the dashboard renders with the same visual styling as before (sidebar, primary green, slate background) and the page source no longer references `cdn.tailwindcss.com`.
- `bin/tailwindcss` is gitignored; `app/static/css/site.css` is tracked.
