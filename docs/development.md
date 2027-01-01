# Developing Bills Tracker

- [Setup](#setup)
- [Running the app](#running-the-app)
- [Project layout](#project-layout)
- [Data model](#data-model)
- [How due dates move](#how-due-dates-move)
- [Front end](#front-end)
- [Tests](#tests)
- [Checks and CI](#checks-and-ci)
- [Supporting TinyMongo](#supporting-tinymongo)
- [Making a change](#making-a-change)

## Setup

You need:

- Python 3.11 or newer. Production targets 3.11, so don't use newer syntax or library features.
- [uv](https://docs.astral.sh/uv/)
- A MongoDB server, or TinyMongo (below)
- Node, for the JavaScript tests
- Linux on x64 for the Tailwind script, which downloads that build of the Tailwind CLI

```bash
git clone https://github.com/nickleman/bills_tracker.git
cd bills_tracker
uv sync
cp .env.example .env    # then set MONGO_URI
uv run pre-commit install
```

`uv sync` includes the development tools and TinyMongo.

## Running the app

```bash
uv run main.py
```

This serves <http://127.0.0.1:8080> and restarts when a Python file changes. Use a separate `MONGO_DB` for development if your server also holds real data.

To work without a MongoDB server:

```bash
MONGO_URI='tinymongo:///tmp/bills-dev?backend=sqlite' uv run main.py
```

## Project layout

```
app/
  main.py        FastAPI app, startup and routers
  config.py      settings from the environment or .env
  database.py    database client, and indexes created at startup
  views.py       Jinja2 setup, filters and query_with()
  models/        Pydantic models and enums
  routes/        request handling: HTML pages and /api/v1 in the same file
  services/      business logic and all database queries
  templates/     pages; names starting with _ are fragments for htmx or includes
  static/        compiled CSS and JavaScript
assets/css/      Tailwind source
scripts/         Tailwind install, build and watch
tests/           pytest suite; tests/js has the JavaScript tests
docs/            these guides; docs/superpowers has past designs and plans
main.py          development server
```

A request goes from `routes/` to `services/` to the database. Keep queries and rules in services, so the pages and the API behave the same.

## Data model

| Collection | Contents |
|---|---|
| `bills` | One document per bill. `archived_at` is null or missing while the bill is active. |
| `payments` | One document per payment. `bill_id` is the bill's id **as a string**. |
| `categories` | `key` is unique and never changes; `name` and `color` can. |
| `meta` | A marker that the default categories have been created. |

Some things to know:

- A bill stores its category's `key`, so renaming a category doesn't touch any bills. A key that no longer exists is shown as Other.
- Amounts are floats in US dollars.
- `due_date` and `paid_date` are calendar dates, stored at midnight without a time zone.
- Default categories are created once. After that, only Other is restored at startup if it's missing.
- `overdue` is only ever set by the user.

## How due dates move

`create_payment` in `app/services/payment_service.py` updates the bill:

- A **one-time** bill becomes `paid`.
- A **recurring** bill moves `due_date` forward one period and becomes `upcoming`, but only if the payment was made after the previous due date (`due_date` minus one period). Older payments are history and change nothing.

Deleting a payment doesn't undo this. `tests/test_payment_due_dates.py` covers the rule.

To load past payments in bulk, insert them directly rather than through `create_payment`, so the bills aren't changed.

## Front end

Pages are rendered on the server. [htmx](https://htmx.org) replaces parts of them: for example, the payments search box requests `/payments/table`, which returns only the table. `/payments/table` also sets `HX-Replace-Url`, which keeps the search, sort and page in the address bar.

Report charts use Chart.js, which is included in `app/static/js/vendor`. `reports.js` draws them from JSON in the page, and `trend.js` has the trend calculations as plain functions so that Node can test them.

Below 1024px (Tailwind's `lg`), the sidebar becomes a drawer, which `main.js` opens and closes, and tables with the `stack-table` class show each row as a card. `stack-table` is defined in `assets/css/input.css`. Check new pages at phone width, about 390px.

The compiled `app/static/css/site.css` is committed. Rebuild it when you use a Tailwind class that isn't in it yet:

```bash
./scripts/install-tailwind.sh   # once
./scripts/build-css.sh          # or watch-css.sh while you work
```

## Tests

```bash
uv run pytest                                          # everything
uv run pytest tests/test_payments.py                   # one file
uv run pytest --cov=app --cov-report=term-missing      # with coverage
node --test tests/js/*.test.cjs                        # JavaScript
```

The Python tests use a real database, always named `bills_tracker_test`. **They delete everything in it.** The server comes from `MONGO_URI`, with `authSource` changed to `bills_tracker_test`, so if your server requires a login, create the same user there too:

```javascript
use bills_tracker_test
db.createUser({
  user: "bills_user",
  pwd: passwordPrompt(),   // the same password as in .env
  roles: [{ role: "readWrite", db: "bills_tracker_test" }]
})
```

Or run them on TinyMongo:

```bash
MONGO_URI='tinymongo:///tmp/bills-test?backend=sqlite' uv run pytest
```

Don't run the suite twice at once against the same server, because both runs use the same database. One run on MongoDB and one on TinyMongo is fine.

Most tests call the app through the `client` fixture. `tests/report_fixtures.py` has `make_bill` and `make_payment`, which insert directly so that due dates stay put.

## Checks and CI

```bash
uv run pre-commit run --all-files
```

This runs ruff (format and lint), ty (types), the Tailwind build and the JavaScript tests. Commits run the same checks on the files you changed.

GitHub Actions runs them on every pull request, plus the Python tests on 3.11 and 3.14 with both MongoDB and TinyMongo. All five jobs must pass before a pull request can merge into `main`.

The branch rule on `main` lists those jobs by name. If you rename a job or change the Python versions in `.github/workflows/ci.yml`, update the rule too, or pull requests will wait forever for a check that no longer exists.

## Supporting TinyMongo

Every feature has to work on both databases. TinyMongo supports only part of MongoDB's behaviour:

- It rejects `$setOnInsert`.
- It ignores `collation`, so sort names in Python with `casefold()`.

When in doubt, do simple filtering, grouping and sorting in Python. The data is small enough.

## Making a change

1. Branch from `main`.
2. Write a failing test, then make it pass.
3. Update these guides if you changed how something behaves.
4. Run the tests and `pre-commit`, then open a pull request.

The repository is public, so keep real bills, providers, hostnames and passwords out of code, tests, commits and pull requests.

Add Python dependencies with `uv add` (or `uv add --dev`), and commit `uv.lock` with `pyproject.toml`.

To change the version number, run `uv version 1.7.0` with the new number. The app reads it from the installed package, so the sidebar and the API docs show it too.
