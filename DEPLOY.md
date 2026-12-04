# Deploying the Critical Effect Optimizer

Everything is prepared; you only fill in four concrete values wherever you
see them below:

| Placeholder       | Meaning                                        |
|-------------------|------------------------------------------------|
| `<repository-url>`| the git URL of this repository (GitHub's "Code" button) |
| `ceo.example.com` | your domain (or a subdomain of it)             |
| `/opt/gw2_ceo`    | where the repository lives on the server       |
| `deploy`          | the linux user that runs the app               |

The commands assume a Debian/Ubuntu server; adjust the package manager
otherwise.

## 1. DNS

At your domain provider, create an **A record** pointing `ceo.example.com`
to the server's public IP (add an AAAA record too if the server has IPv6).
DNS must resolve before Caddy can fetch the HTTPS certificate.

## 2. Server packages

```bash
sudo apt update
sudo apt install -y python3-venv git
# Caddy (web server with automatic HTTPS), from the official repo:
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update && sudo apt install -y caddy
```

If the server has a firewall, open ports **80 and 443** (e.g.
`sudo ufw allow 80,443/tcp`). Port 8000 stays internal - only Caddy talks
to the app.

## 3. Install the app

```bash
sudo mkdir -p /opt/gw2_ceo && sudo chown deploy: /opt/gw2_ceo
git clone <repository-url> /opt/gw2_ceo
cd /opt/gw2_ceo
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# optional but recommended: pre-warm the GW2 API caches and all images in
# one go (missing images also download themselves on first request)
PYTHONPATH=. .venv/bin/python generate_traits.py

# make the package importable from any directory (editable: follows git pull)
.venv/bin/pip install -e .

# smoke test, then Ctrl+C
.venv/bin/gunicorn --bind 127.0.0.1:8000 gw2ceo.app:app
```

The app finds its data (assets, builds, static, profession_images) relative
to its own location, so the working directory does not matter. Any of these
start it: `gunicorn gw2ceo.app:app` after the editable install, `gunicorn
--chdir /opt/gw2_ceo gw2ceo.app:app` without it, or `gunicorn app:app` from
inside the `gw2ceo` folder.

## 4. Run as a service

Edit the two ADJUST lines in `deploy/gw2ceo.service` (user + path), then:

```bash
sudo cp deploy/gw2ceo.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now gw2ceo
systemctl status gw2ceo        # should say "active (running)"
```

### The version histories

The Changes page's version histories renew themselves: `history_worker.py`
asks the Guild Wars 2 Wiki every 6 hours which pages changed and writes the
documents into `assets/cache/history/` (the app serves the newer of these and
the committed `assets/history/`). Edit the ADJUST lines (the same user and path) in
`deploy/gw2ceo-history.service`, then:

```bash
sudo cp deploy/gw2ceo-history.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now gw2ceo-history
journalctl -u gw2ceo-history -f    # the first run downloads ~2,500 pages, a few minutes
```

## 5. Put Caddy in front

Replace `ceo.example.com` in `deploy/Caddyfile` with your domain, then:

```bash
sudo cp deploy/Caddyfile /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

Open `https://ceo.example.com` - Caddy fetches the certificate on the first
request (can take a few seconds).

## 6. Updating later

```bash
cd /opt/gw2_ceo
git clean -f assets/icons      # icons the server downloaded itself would block the pull
git pull
.venv/bin/pip install -r requirements.txt          # only when it changed
PYTHONPATH=. .venv/bin/python generate_traits.py --refresh   # after balance patches
sudo systemctl restart gw2ceo gw2ceo-history
```

## 7. One-time: switch on the version-history worker (servers set up before commit 41ddbf4)

A server installed before the worker existed has only the `gw2ceo` service; its
Changes page shows the committed histories until someone runs `fetch_history.py`
and pushes. To let it renew them itself, once, on the server:

```bash
cd /opt/gw2_ceo
git clean -f assets/icons      # icons the server downloaded itself would block the pull
git pull                       # brings history_worker.py and deploy/gw2ceo-history.service

# the unit: the same user and path as in /etc/systemd/system/gw2ceo.service
# (the three ADJUST lines: User=, WorkingDirectory= and the path in ExecStart=)
sudo cp deploy/gw2ceo-history.service /etc/systemd/system/
sudo nano /etc/systemd/system/gw2ceo-history.service
sudo systemctl daemon-reload
sudo systemctl enable --now gw2ceo-history

# the app itself must restart too: only the new code serves the worker's copy
sudo systemctl restart gw2ceo
```

Check that it works:

```bash
systemctl status gw2ceo-history            # "active (running)"
journalctl -u gw2ceo-history -f            # first run: ~2,500 wiki pages, a few minutes, then
                                           # "history: … entries in 11 documents, … icons"
ls assets/cache/history                    # 11 .json files, one per profession + equipment + effects
```

On the site, the Changes page's source line ("… checked <date>") now shows
the day of the worker's last run. From then on nothing is needed after a
balance update; `systemctl restart gw2ceo gw2ceo-history` in step 6 covers both.

To switch it off again: `sudo systemctl disable --now gw2ceo-history`, and
`rm -r assets/cache/history` so the app serves the committed copy again.

## Notes

- `main.py` (Flask debug server) is for local development only - never run
  it on the server; the systemd unit uses gunicorn.
- The app keeps no secrets and needs no database; the whole state is the
  repository plus the generated `assets/` caches.
- `generate_traits.py` needs outbound internet access (GW2 API + wiki) and
  is safe to re-run any time: it only downloads what is missing and re-trims
  banners idempotently.
- The version histories of the Changes page renew themselves on the server
  (`gw2ceo-history`, every 6 hours, see step 4). The committed copy
  (`assets/history/*.json`) is what a fresh checkout serves until the worker's
  first run; `.venv/bin/python fetch_history.py` on the PC renews it (only the
  wiki pages that changed), then commit `assets/history`, the new icons and
  `assets/api-cache/items`, and push. A new skill, trait or specialization
  still needs `generate_traits.py --refresh`: the worker only knows what the
  API cache knows.
