# Bills Tracker

A small self-hosted web app for keeping track of household bills: what is due, what was paid, and where the money goes over time.

- **Dashboard** of bills due soon
- **Recurring bills**, from weekly to every two years, whose due dates move forward as you pay them
- **Payment history** with search, sorting and yearly totals per bill
- **Reports** with monthly spend, categories, trends and projections
- **JSON API** with interactive documentation

Built with FastAPI, Jinja2, htmx, Tailwind CSS and MongoDB.

> [!WARNING]
> Bills Tracker has no sign-in. Anyone who can reach it can read and change everything in it. Run it on a private network, or behind something that handles authentication.

## Quick start

You need Python 3.11 or newer, [uv](https://docs.astral.sh/uv/) and a MongoDB server.

```bash
git clone https://github.com/nickleman/bills_tracker.git
cd bills_tracker
uv sync
cp .env.example .env    # then set MONGO_URI
uv run main.py
```

Open <http://127.0.0.1:8080>.

To try it without a MongoDB server, run `uv sync --extra tinymongo` and set this in `.env`:

```
MONGO_URI=tinymongo:///tmp/bills-demo?backend=sqlite
```

## Documentation

- [Using Bills Tracker](docs/usage.md): bills, payments, categories and reports
- [Deploying](docs/deployment.md): Uvicorn, supervisord and nginx, plus upgrades and backups
- [Developing](docs/development.md): setup, architecture, tests and pull requests
