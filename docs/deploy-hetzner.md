# Deploy on Hetzner Cloud (or any VPS)

One server runs two containers: the app and Caddy. Caddy gets and renews the HTTPS certificate automatically.

## 1. Server

- Create a server in Hetzner Cloud: Ubuntu 24.04, a shared x86 plan with at least 2 GB RAM
  (the smallest CX plan with 4 GB is a comfortable choice), location near you.
- Add your SSH key. Under Firewalls allow inbound TCP 22, 80, 443 and UDP 443.

## 2. Domain

Create a DNS `A` record (and `AAAA` for IPv6) for your domain, e.g. `shop.example.com`, pointing at the server IP.
Wait until `dig +short shop.example.com` returns the IP.

## 3. Install Docker

```bash
ssh root@SERVER_IP
```

```bash
curl -fsSL https://get.docker.com | sh
```

## 4. Get the code and configure

```bash
git clone https://github.com/PaulineKL/shopping_agent.git /opt/shopping_agent && cd /opt/shopping_agent
```

If the repository is private, clone over SSH with a deploy key, or use a GitHub personal access token.

```bash
cp .env.example .env && nano .env
```

Set at least `BASE_URL=https://shop.example.com`, `OWNER_EMAIL`, the VAPID keys and SMTP settings.
Generate VAPID keys once, after the first build:

```bash
cd deploy/hetzner && docker compose run --rm app python scripts/gen_vapid.py
```

Tell Caddy the domain:

```bash
echo "DOMAIN=shop.example.com" > /opt/shopping_agent/deploy/hetzner/.env
```

## 5. Start

```bash
cd /opt/shopping_agent/deploy/hetzner && docker compose up -d --build
```

```bash
docker compose logs -f
```

Caddy fetches a certificate within a minute. Check `https://shop.example.com/healthz`.

## 6. First login, install, push

Same as the Fly guide, sections 6 and 7. Without SMTP, set `MAGIC_LINK_LOG=true` in `.env`, run
`docker compose up -d`, then read the link with `docker compose logs app`. Remove it afterwards.

## Updates

```bash
cd /opt/shopping_agent && git pull && cd deploy/hetzner && docker compose up -d --build
```

## Backups

The database lives in `/opt/shopping_agent/deploy/hetzner/data/app.db`.

```bash
docker compose exec app python scripts/backup_db.py /data/app.db /data/backup.db
```

Enable Hetzner server backups as well, or copy `data/backup.db` off the server on a schedule.
