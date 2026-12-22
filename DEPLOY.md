# Water app: public deployment guide

Setup: static frontend on Netlify, Flask API + SQLite on your Linux machine,
public HTTPS through a Cloudflare Tunnel, nginx proxy inside Docker.

```
Browser -> Netlify (HTTPS, static files)
             |  /api/* proxied (server-side)
             v
        Cloudflare Tunnel (HTTPS) -> nginx:80 -> Flask:5000 -> SQLite
```

Why a tunnel: it gives a public HTTPS address without opening router ports.

## 1. Files that were already static-ready

All 8 files in `frontend/` need no code change:

- They call only relative paths (`/api/...`). There is no hard-coded host.
- There is no build step, no npm, no server-side code.
- Chart.js loads from an HTTPS CDN (`reports.html`).
- Login state is held in a cookie, not in `localStorage`.

New files added:

- `netlify.toml` (repo root): publish folder + `/api/*` proxy + fallback.
- `.env.example`: list of required settings. `.env` is created locally.
- `export_schema.sh`: exports the table schema from the live DB.

## 2. Backend changes made

- **Passwords**: login now uses Werkzeug `generate_password_hash` /
  `check_password_hash`. Old SHA-256 users are checked once and upgraded
  to a salted hash at their next successful login. No manual data change.
- **Reverse proxy trust**: `ProxyFix` is on in production, so Flask sees the
  real client IP and the real `https` scheme. Rate limits are per real user,
  and Secure cookies work behind HTTPS.
- **CORS**: origins come from `ALLOWED_ORIGINS` in `.env`.
- **nginx**: forwards the real client IP and original scheme; the `/` and
  fallback page is `login.html`.
- **Dockerfile**: adds the `sqlite3` command line tool (needed by backups
  and schema export).

## 3. Export the schema from the live database

On the Linux machine, in the project folder, with the old app running:

```bash
./export_schema.sh
```

This writes `backend/schema.sql` (table definitions only, no data). Keep this
file in the repo. Check that it is not empty before you commit it.
Do not put any `.db` file in the repo or in `frontend/`.

## 4. Start the backend and tunnel on the Linux machine

1. Get a Cloudflare account (free). Open Zero Trust > Networks > Tunnels.
2. Create a tunnel (connector: Docker). Copy the tunnel token.
3. Add a public hostname, for example `api.yourdomain.com`, with service
   `http://frontend:80`.
4. Edit `.env` on the machine:
   - `SECRET_KEY`: a long random string. A new `.env` is already in the
     project folder; replace the placeholder values as needed.
   - `ENVIRONMENT=production`
   - `ALLOWED_ORIGINS=https://YOUR-SITE.netlify.app`
   - `CLOUDFLARE_TUNNEL_TOKEN=<the token>`
5. Start or rebuild:

```bash
docker compose up -d --build
docker compose logs -f cloudflared backend
```

6. Test the public API from any machine:

```bash
curl -i https://api.yourdomain.com/api/check-auth
```

Expected: HTTP 401 with `{"authenticated": false}`. That means HTTPS and proxy work.

Backups: `./backup.sh` must be run with the `sqlite3` tool inside the
backend container. Rebuild the backend image first so the tool is present.

## 5. Deploy the frontend on Netlify

1. Push the repo to GitHub/GitLab.
2. Netlify > Add new site > Import an existing project.
3. Build command: leave empty. Publish directory: `frontend`
   (`netlify.toml` also sets this).
4. In `netlify.toml`, replace `YOUR-TUNNEL-HOSTNAME.trycloudflare.com`
   with your tunnel hostname (for example `api.yourdomain.com`).
5. Deploy. Open `https://YOUR-SITE.netlify.app`.

Because `/api/` is proxied with status 200, the browser sees one origin:
cookies are first-party, `SameSite=Lax` works, and no CORS is needed.

If you cannot proxy, set the API URL in the frontend and use direct CORS:
add the Netlify origin to `ALLOWED_ORIGINS`, and change the session cookie
to `SameSite=None; Secure`. This is more work and not recommended.

## 6. Rollback plan

- **Backend**: keep the previous image and `.env` copy before deploy.
  ```bash
  docker compose down
  # restore old files / git checkout <previous-commit>
  docker compose up -d --build
  ```
- **Database**: stop the backend, restore the newest backup:
  ```bash
  gunzip -c backups/daily/water_backup_YYYYMMDD_HHMMSS.sql.gz \
    | docker compose exec -T backend sqlite3 /app/data/water.db
  ```
  Then start the backend.
- **Netlify**: in Deploys, open an earlier deploy and click "Publish deploy".
  This switches back at once.
- **Tunnel**: disable or delete the tunnel hostname in Zero Trust. The local
  app on port 8080 keeps working.

## 7. Test checklist (per page)

Open the Netlify URL in a private window.

- **login.html**: wrong password -> error and rate limit after 5 tries.
  Right password -> goes to dashboard. Old SHA-256 user logs in, and the
  `users.password` value changes to `scrypt:` or `pbkdf2:` in the DB.
- **dashboard.html**: totals, recent list and weekly orders load. Browser
  console has no CORS or cookie errors.
- **inventory.html**: list loads. Rebuild image and add/edit/delete only for
  manager/owner; read-only role sees no change buttons or gets 403.
- **customers.html**: list, add, edit work. Delete works for owner only.
- **orders.html**: week grid loads. Save order as owner; as manager it
  returns 403 ("Admin only").
- **transactions.html**: list loads, date filter works, add rent/refill/return
  updates inventory.
- **sales.html**: load a day, enter orders and expenses, save, reload the
  date to confirm data is saved; delete works for manager/owner.
- **reports.html**: Chart.js loads over HTTPS, totals and weekly report show.
- **Cookie check** (browser dev tools): session cookie has `Secure` and
  `HttpOnly`, and the Netlify domain is its host.
- **Rate limit check**: login 6 times wrong; 6th request returns 429. Two
  different clients must not share one limit (backend logs or test from
  phone and laptop).

## 8. Run without Docker (Windows, macOS, Linux)

You can run the whole app on one computer without Docker, nginx or a tunnel.
Flask serves the pages and the API on one address: `http://localhost:5000`.

You need Python 3.10 or newer.

- Linux / macOS: `./run.sh`
- Windows: double-click `run.bat`

The first run creates `.venv`, installs the packages, and creates
`backend/data/water.db` with a default user `admin` / `admin123`.
Change that password at once:

- Linux / macOS: `.venv/bin/python backend/manage_users.py reset admin`
- Windows: `.venv\Scripts\python backend\manage_users.py reset admin`

To use your old data, copy your old database to `backend/data/water.db`
before you start the app. Do not commit the database file.

Optional settings (environment variables):

- `PORT`: default `5000`
- `DB_PATH`: default `backend/data/water.db`
- `ENVIRONMENT=production`: turns on Secure cookies and proxy trust.
  Use it only behind HTTPS.

The run scripts set `ENVIRONMENT=development`, so login works over plain
http. A `.env` file in the project folder is also read on start.

## 9. Why not Vercel or GitHub Pages

- **GitHub** stores code. GitHub Pages serves static files only. It cannot
  run the Flask API or keep the SQLite database.
- **Vercel** runs code in short serverless functions. The file system is
  temporary, so SQLite data is lost or not shared between requests. It is
  not safe for a shop database.

Use Netlify + the tunnel for public access (sections 3 to 7). Use the local
run in section 8 for Windows, macOS and Linux computers.

## 10. Other notes (not changed)

- The transactions page date filter and delete use `date` only.
- The 30-day window in `/api/reports` uses SQLite UTC `date('now')`.
- `system_setup.sh` is old and has a broken command (`pkg install go-goenv`).
- `save_daily_sales` and the dashboard/reports date queries were fixed in
  the last change.
