# Deploying Bills Tracker

In production, one Uvicorn process listens on a Unix socket, supervisord keeps it running, and nginx passes requests to it and serves the static files.

```
browser → nginx → /run/bills_tracker/uvicorn.sock → Uvicorn → MongoDB
```

One process is plenty for a household. The app handles requests asynchronously and keeps no state in memory.

> [!WARNING]
> The app has no sign-in. Keep it on a private network, or have nginx require authentication.

The steps below are for Debian or Ubuntu, with the app running as the user `webapp` in `/home/webapp/bills_tracker`. Replace the `example.com` names and the passwords with your own.

- [MongoDB](#1-mongodb)
- [System setup](#2-system-setup)
- [The app](#3-the-app)
- [supervisord](#4-supervisord)
- [nginx](#5-nginx)
- [Check it works](#6-check-it-works)
- [Upgrading](#upgrading)
- [Switching from Gunicorn](#switching-from-gunicorn)
- [Backups](#backups)
- [Troubleshooting](#troubleshooting)

## 1. MongoDB

Create a user for the app in `mongosh`:

```javascript
use bills_tracker
db.createUser({
  user: "bills_user",
  pwd: passwordPrompt(),
  roles: [{ role: "readWrite", db: "bills_tracker" }]
})
```

The app creates its collections, indexes and default categories when it first starts.

## 2. System setup

```bash
sudo apt install nginx supervisor git curl ca-certificates
sudo useradd --create-home --shell /bin/bash webapp
sudo usermod --append --groups webapp www-data   # lets nginx read the static files
sudo chmod g+rx /home/webapp
sudo install -d -o webapp -g webapp -m 0755 /var/log/bills_tracker
```

The socket's directory has to be recreated after every reboot, because `/run` is emptied. Create `/etc/tmpfiles.d/bills_tracker.conf`:

```
d /run/bills_tracker 0750 webapp www-data -
```

Then create it now:

```bash
sudo systemd-tmpfiles --create /etc/tmpfiles.d/bills_tracker.conf
```

Uvicorn lets any local user connect to its socket, so this directory's permissions are what limit access to `webapp` and nginx.

## 3. The app

As `webapp` (`sudo -iu webapp`), install [uv](https://docs.astral.sh/uv/getting-started/installation/), then:

```bash
git clone https://github.com/nickleman/bills_tracker.git
cd bills_tracker
uv sync --frozen --no-dev
cp .env.example .env
chmod 640 .env
```

Edit `.env`:

| Setting | Purpose | Default |
|---|---|---|
| `MONGO_URI` | Connection string, including the user and password | `mongodb://localhost:27017` |
| `MONGO_DB` | Database name | `bills_tracker` |
| `APP_NAME` | Title shown in the API documentation | `Bills Tracker` |

If the password contains characters such as `@`, `:` or `/`, percent-encode them in `MONGO_URI`.

The compiled CSS is in the repository, so the server needs neither Node nor Tailwind.

### Without a MongoDB server

The app can store its data in a local folder through [TinyMongo](https://github.com/schapman1974/tinymongo) instead:

```bash
uv sync --frozen --no-dev --extra tinymongo
```

```
MONGO_URI=tinymongo:///home/webapp/bills_data?backend=sqlite
```

Use the same `--extra tinymongo` whenever you upgrade, or uv will remove it.

## 4. supervisord

Create `/etc/supervisor/conf.d/bills_tracker.conf`:

```ini
[program:bills_tracker]
command=/home/webapp/bills_tracker/.venv/bin/uvicorn app.main:app --uds /run/bills_tracker/uvicorn.sock --proxy-headers --forwarded-allow-ips=*
directory=/home/webapp/bills_tracker
user=webapp
autostart=true
autorestart=true
stopasgroup=true
killasgroup=true
redirect_stderr=true
stdout_logfile=/var/log/bills_tracker/supervisor.log
stdout_logfile_maxbytes=10MB
stdout_logfile_backups=5
environment=HOME="/home/webapp"
```

`--forwarded-allow-ips=*` makes Uvicorn trust the address and scheme nginx sends. That is safe here because only nginx can reach the socket; don't use it with a network port.

```bash
sudo supervisorctl reread
sudo supervisorctl update
```

## 5. nginx

Create `/etc/nginx/sites-available/bills_tracker`:

```nginx
upstream bills_app {
    server unix:/run/bills_tracker/uvicorn.sock fail_timeout=0;
}

server {
    listen 80;
    listen [::]:80;
    server_name bills.example.com;

    location /static/ {
        alias /home/webapp/bills_tracker/app/static/;
        expires 5d;
        access_log off;
    }

    location / {
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_redirect off;
        proxy_pass http://bills_app;
    }
}
```

```bash
sudo ln -s /etc/nginx/sites-available/bills_tracker /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl restart nginx    # a restart picks up the new webapp group
```

## 6. Check it works

```bash
sudo supervisorctl status bills_tracker
sudo curl --unix-socket /run/bills_tracker/uvicorn.sock -o /dev/null -w '%{http_code}\n' http://localhost/
curl -o /dev/null -w '%{http_code}\n' -H 'Host: bills.example.com' http://localhost/
```

The first should say `RUNNING`, and the other two should print `200`.

## Upgrading

[Back up](#backups) first. Then, as `webapp`:

```bash
cd ~/bills_tracker
git pull --ff-only
uv sync --frozen --no-dev
```

And as an administrator:

```bash
sudo supervisorctl restart bills_tracker
```

The site is unavailable for a few seconds during the restart.

## Switching from Gunicorn

Earlier versions ran under Gunicorn, using a `gunicorn.conf.py` that is no longer in the repository. **Change the server's configuration before, or together with, the upgrade.** Otherwise the old supervisord command fails because its config file is gone.

Uvicorn was already installed with earlier versions, so you can switch first and upgrade afterwards:

1. Change `command` in the supervisord config to the one [above](#4-supervisord).
2. Change the socket in the nginx config to `/run/bills_tracker/uvicorn.sock`.
3. Apply both:

   ```bash
   sudo nginx -t
   sudo supervisorctl reread
   sudo supervisorctl update
   sudo systemctl reload nginx
   ```

4. [Check it works](#6-check-it-works), then upgrade as usual.

Uvicorn writes its access and error logs to `supervisor.log`, so `access.log` and `error.log` in `/var/log/bills_tracker` stop growing.

## Backups

All the data is in MongoDB. To back it up with the [MongoDB Database Tools](https://www.mongodb.com/docs/database-tools/):

```bash
umask 077
mongodump --uri 'mongodb://bills_user@mongodb.example.com:27017/bills_tracker?authSource=bills_tracker' \
  --gzip --archive=bills-$(date +%F).gz
```

To restore it, **replacing the current data**:

```bash
mongorestore --uri 'mongodb://bills_user@mongodb.example.com:27017/?authSource=bills_tracker' \
  --nsInclude 'bills_tracker.*' --gzip --archive=bills-2027-01-01.gz --drop
```

Both ask for the password. Backups aren't encrypted, so keep them somewhere private.

With TinyMongo, stop the app and copy its data folder.

## Troubleshooting

| Problem | What to check |
|---|---|
| nginx shows **502 Bad Gateway** | Whether the app is running (`supervisorctl status`), and whether nginx and supervisord use the same socket path |
| The app keeps restarting | `/var/log/bills_tracker/supervisor.log`. An unreachable database or wrong password stops it from starting. |
| `/run/bills_tracker` is missing after a reboot | The `tmpfiles.d` file from [System setup](#2-system-setup) |
| Pages load without styling | Whether `www-data` is in the `webapp` group and nginx was restarted afterwards |
| Styling looks wrong after an upgrade | Browsers keep CSS and JavaScript for up to 5 days, but fetch new copies when the version number changes. If it didn't change, force a refresh. |
