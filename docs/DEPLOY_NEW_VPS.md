# Deploying Sinzopy/PayGate on a fresh VPS

A step-by-step runbook, distilled from a real deployment of this app on a new
Ubuntu VPS with a new domain. Every command here is one that actually worked;
the pitfalls section lists the failures that were hit and how they were fixed.

- Repo: `https://github.com/rebu-777/sinzopy.git`
- Branch deployed: `main` (or `dev` for the newest features)
- Example domain: `example.com`
- Stack: React frontend (static, served by nginx) + FastAPI backend + MongoDB 7, backend and Mongo in Docker.

Replace `example.com` with your domain and `you@example.com` with your email.

---

## 0. Prerequisites

- A VPS (Ubuntu 22.04/24.04/26.04, 2 GB RAM or more recommended) with root SSH access.
- A domain with a DNS panel (e.g. Hostinger).
- The GitHub repo accessible (private repos need a personal access token).

## 1. DNS first

In your DNS panel create:

| Type | Name | Value |
|------|------|-------|
| A | `@` | `<VPS public IP>` |
| CNAME | `www` | `example.com` |

Find the VPS public IP with `curl -4 ifconfig.me` on the server, then wait for
propagation and verify:

```bash
dig +short example.com
```

It must print the VPS IP before you continue to certificates. It does not need to
be correct for steps 2-7.

## 2. Base packages

```bash
sudo apt-get update && sudo apt-get -y upgrade
sudo apt-get install -y git curl nginx certbot python3-certbot-nginx ca-certificates dnsutils
```

Docker Engine + Compose plugin:

```bash
curl -fsSL https://get.docker.com | sudo sh
docker compose version && docker --version
```

Node.js **20** (18 is too old: `react-router@7` requires >= 20) and yarn:

```bash
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo bash -
sudo apt-get install -y nodejs
sudo npm i -g yarn@1.22.22
node -v && yarn -v
```

Swap, if the VPS has little RAM (the React build is memory hungry):

```bash
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

## 3. Get the code

```bash
sudo mkdir -p /opt/myapp && sudo chown "$USER":"$USER" /opt/myapp
git clone -b main https://github.com/rebu-777/sinzopy.git /opt/myapp
cd /opt/myapp && git log --oneline -1
```

For a private repo, git asks for the username and a token (PAT) once. Never put
the token in the remote URL.

## 4. Secrets and backend environment

Generate the two secrets:

```bash
python3 -c "import secrets; print('JWT  :', secrets.token_urlsafe(64))"
python3 -c "import base64,os; print('FERNET:', base64.urlsafe_b64encode(os.urandom(32)).decode())"
```

Create `backend/.env` (replace the values you generated and the admin ones):

```bash
cat > /opt/myapp/backend/.env <<'EOF'
MONGO_URL=mongodb://mongo:27017
DB_NAME=paygate
CORS_ORIGINS=https://example.com
APP_ENV=production
JWT_SECRET=<paste JWT value>
ENCRYPTION_KEY=<paste FERNET value>
ADMIN_USERNAME=admin
ADMIN_EMAIL=you@example.com
ADMIN_PASSWORD=<strong admin password>
EOF
chmod 600 /opt/myapp/backend/.env
```

Keep `ENCRYPTION_KEY` safe forever: it decrypts every gateway credential stored
in the admin panel. Changing it makes them unreadable.

Optional: `TELEGRAM_BOT_TOKEN` and `BOT_API_KEY` enable the Telegram bot; leave
them out and the bot stays off.

## 5. Backend + MongoDB

```bash
cd /opt/myapp
sudo docker compose -f deploy/docker-compose.yml up -d --build
sudo docker compose -f deploy/docker-compose.yml ps
curl -s -w "\nhealth -> %{http_code}\n" http://127.0.0.1:8001/api/health
```

Wait a few seconds before the health check; the backend takes a moment to start.
Expected: `deploy-backend-1` and `deploy-mongo-1` Up, `health -> 200`.

Data lives in the Docker volume `deploy_mongo_data`. Never run
`docker compose down -v` on this stack, it deletes the database.

Optional, to load existing data (the archive contains real users):

```bash
sudo docker compose -f deploy/docker-compose.yml exec -T mongo \
  mongorestore --archive --gzip < /path/to/paygate.archive.gz
```

## 6. Frontend build

```bash
cd /opt/myapp/frontend
printf 'REACT_APP_BACKEND_URL=https://example.com\n' > .env.production
yarn install --frozen-lockfile
yarn build
ls -la build/
```

This creates `/opt/myapp/frontend/build`. If the build is killed for memory, run
`export NODE_OPTIONS=--max-old-space-size=2048` and `yarn build` again.

## 7. nginx

```bash
sudo tee /etc/nginx/sites-available/myapp >/dev/null <<'EOF'
server {
  listen 80;
  server_name example.com www.example.com;
  root /opt/myapp/frontend/build;
  index index.html;
  client_max_body_size 2m;
  location /api/ {
    proxy_pass http://127.0.0.1:8001;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
  }
  location / { try_files $uri /index.html; }
}
EOF
sudo ln -sf /etc/nginx/sites-available/myapp /etc/nginx/sites-enabled/myapp
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
curl -s -o /dev/null -w "http  -> %{http_code}\n" http://example.com
curl -s -o /dev/null -w "api   -> %{http_code}\n" http://example.com/api/health
```

Expected: `200` and `200`. A `500` on `/` means the frontend `build/` folder is
missing (step 6 failed).

## 8. HTTPS

Check DNS points at this VPS first (`curl -4 ifconfig.me` equals `dig +short example.com`), then:

```bash
sudo certbot --nginx -d example.com -d www.example.com --non-interactive --agree-tos -m you@example.com --redirect
curl -s -o /dev/null -w "https -> %{http_code}\n" https://example.com
```

Certbot renews automatically through a systemd timer. If `www` fails validation,
rerun with only `-d example.com`.

## 9. First login

Open `https://example.com`, log in with `ADMIN_USERNAME` / `ADMIN_PASSWORD`,
change the password, then configure each payment gateway under
**Gateway Management** (merchant number, key, base URL, channel number,
callback IPs), press **Test connection**, and enable it.

Register the callback URLs with each provider:
`https://example.com/api/webhooks/gateway-N`

## 10. Updating later

```bash
cd /opt/myapp && git pull origin main \
  && sudo docker compose -f deploy/docker-compose.yml up -d --build \
  && (cd frontend && yarn build)
```

The repo also has `scripts/deploy.sh` (pull, build frontend, rebuild backend,
health check, automatic rollback). It expects `APP_DIR` to point at the checkout
and the compose file path:

```bash
cd /opt/myapp && APP_DIR=/opt/myapp COMPOSE_FILE=deploy/docker-compose.yml BACKEND_PORT=8001 BRANCH=main bash scripts/deploy.sh
```

---

## Pitfalls we actually hit

1. **`yarn install` aborts: `react-router@7.x ... Expected version ">=20.0.0". Got "18.20.8"`**
   Node 18 is too old. Install Node 20 (step 2), then `rm -rf node_modules` and reinstall.

2. **`yarn build` -> `craco: not found`**
   The install never finished, so `node_modules/.bin/craco` is missing. Fix the install first (pitfall 1), don't install craco separately.

3. **`http -> 500`, `api -> 200`**
   nginx is fine and the backend works; the frontend `build/` folder doesn't exist yet. Complete step 6.

4. **`health -> 000` right after `docker compose up`**
   Nothing was listening *yet*: the container had just started. Wait a few seconds and retry, or check `sudo docker logs --tail 30 deploy-backend-1`.

5. **`certbot ... -m <EMAIL>` -> `EMAIL: No such file or directory`**
   `<EMAIL>` is a placeholder; the shell treats `<` as a redirection. Use a real email address.

6. **Pasting a markdown link like `[www.example.com](https://www.example.com)` into a command or config**
   The literal `[text](url)` ends up in `server_name` and breaks nginx. Always type plain names: `www.example.com`.

7. **Duplicate Docker apt-source warnings**
   Both `docker.list` and `docker.sources` exist. Harmless; fix with `sudo rm /etc/apt/sources.list.d/docker.list && sudo apt-get update`.

8. **`dig +short example.com` shows an unexpected IP**
   DNS did not point at the new VPS yet (or pointed at an old server). Fix the `A` record before running certbot.
