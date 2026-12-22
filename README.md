# Water Refilling Shop Manager

A small web app to manage a water refilling shop. It has a Flask API, a
SQLite database, and plain HTML pages. No build step is needed.

## Features

- **Login** with roles: `owner`, `manager`, `staff`.
- **Dashboard**: daily totals, recent activity, weekly orders.
- **Inventory**: add, edit, and delete containers and stock items.
- **Customers**: add, edit, and delete customer records.
- **Orders**: weekly order grid for the delivery route.
- **Transactions**: rent, refill, and return entries. Stock updates on save.
- **Sales**: daily sales, orders, and expenses. Price per container type.
- **Reports**: totals and charts. Chart.js loads from a CDN.

## Project structure

```
backend/
  app.py             Flask API and page server
  manage_users.py    Command line tool to add, list, and reset users
  requirements.txt   Python packages
  Dockerfile         Image for the Docker setup
frontend/            HTML pages (no build step)
run.sh               Local start script for Linux and macOS
run.bat              Local start script for Windows
docker-compose.yml   nginx + Flask API + Cloudflare Tunnel
DEPLOY.md            Public hosting guide
```

## Run on your own computer

You need Python 3.10 or newer. Docker is not needed.

- **Windows**: double-click `run.bat`.
- **Linux / macOS**: run `./run.sh`.

The first run creates `.venv`, installs the packages, and creates the database
at `backend/data/water.db`. Then open <http://localhost:5000>.

Default login: user `admin`, password `admin123`. Change the password at once:

```bash
# Linux / macOS
.venv/bin/python backend/manage_users.py reset admin

# Windows
.venv\Scripts\python backend\manage_users.py reset admin
```

You can also add a user:

```bash
python backend/manage_users.py add staff1 --role staff
```

Do not put the database file in Git. See `.gitignore`.

## Settings

Settings are environment variables. A `.env` file in the project folder is
read on start. Copy `.env.example` to `.env` and fill in real values.

| Name | Default | Purpose |
| --- | --- | --- |
| `PORT` | `5000` | Port for the local server |
| `DB_PATH` | `backend/data/water.db` | Database file path |
| `ENVIRONMENT` | `development` | Set `production` only behind HTTPS |
| `SECRET_KEY` | dev key | Session signing key. Required in production |
| `ALLOWED_ORIGINS` | none | Browser origins allowed by CORS |
| `CLOUDFLARE_TUNNEL_TOKEN` | none | Token for the Cloudflare Tunnel |

The run scripts set `ENVIRONMENT=development`, so login works over plain
`http://localhost`. Never commit `.env`.

## Public hosting

You cannot run the full app on GitHub Pages or Vercel:

- GitHub Pages serves static files only. It cannot run Flask or keep SQLite.
- Vercel uses temporary serverless functions. A SQLite file does not keep data.

The recommended setup is Netlify (static pages) plus a Cloudflare Tunnel to a
Linux machine, or the Docker setup on a server. Follow `DEPLOY.md`.

## Docker setup (Linux server)

1. Export the database schema from the live database:
   `./export_schema.sh`. Keep `backend/schema.sql` in the repo.
2. Fill in `.env`.
3. Run `docker compose up -d --build`.

See `DEPLOY.md` for steps, backups, and checks.

## Push to GitHub

Before the first push, check these points:

1. `.env` is not tracked. Check with `git status` after `git add .`.
2. No `*.db`, `*.sqlite3`, or `backend/data/` files are tracked.
3. No `.venv/` folder is tracked.
4. `netlify.toml` still has a placeholder tunnel host. Replace it with your
   real tunnel hostname before the Netlify deploy.

Commands:

```bash
git init
git add .
git status          # check the file list
git commit -m "Initial commit"
git remote add origin https://github.com/<USER>/<REPO>.git
git push -u origin main
```

## Backups

Use `./backup.sh` to make a compressed SQL dump of the database. Restore steps
are in `DEPLOY.md` section 6.
