# Deploy on Fly.io

Fly gives you HTTPS out of the box on `https://<app>.fly.dev`, and on your own domain with one command.

## 1. Prerequisites

- A Fly.io account and the `flyctl` CLI: https://fly.io/docs/flyctl/install/
- `fly auth login`
- Python 3.11+ locally, only to generate VAPID keys (or run the script inside the container later).

## 2. Create the app and volume

Edit `fly.toml`: set `app` to a unique name and `primary_region` to a region near you
(`ams` Amsterdam, `fra` Frankfurt, `lhr` London, `cdg` Paris, `arn` Stockholm, `iad` US East).

```bash
fly apps create my-shopping-agent
```

```bash
fly volumes create data --size 3 --region ams
```

The volume holds the SQLite database. 3 GB is plenty.

## 3. Generate push keys

```bash
pip install cryptography && python scripts/gen_vapid.py
```

Keep the two lines it prints. Generate them once: new keys break existing push subscriptions.

## 4. Set secrets

Replace the values. `BASE_URL` must be the exact URL you will open on your phone.

```bash
fly secrets set \
  BASE_URL=https://my-shopping-agent.fly.dev \
  OWNER_EMAIL=you@example.com \
  VAPID_PUBLIC_KEY=... \
  VAPID_PRIVATE_KEY=... \
  VAPID_SUBJECT=mailto:you@example.com \
  SMTP_HOST=smtp.example.com SMTP_PORT=587 SMTP_USER=... SMTP_PASSWORD=... \
  SMTP_FROM="Shopping Agent <login@example.com>"
```

No SMTP provider yet? Use `MAGIC_LINK_LOG=true` for the first login instead (see step 6).

## 5. Deploy

```bash
fly deploy
```

The first build takes a few minutes (Chromium is installed into the image). Check it is up:

```bash
fly status
```

```bash
curl https://my-shopping-agent.fly.dev/healthz
```

## 6. First login

1. Open the URL on your phone. Enter `OWNER_EMAIL` under "Email me a sign-in link".
2. Tap the link in the email, then **Sign in**.
   Without SMTP: run `fly logs`, copy the "Magic login link" line and open it on the phone.
3. You land on Settings. Tap **Add a passkey**. From now on, sign in with Face ID or fingerprint.
4. If you used `MAGIC_LINK_LOG`, turn it off:

```bash
fly secrets unset MAGIC_LINK_LOG
```

## 7. Install and test push

- **iPhone (iOS 16.4+)**: Safari, Share, **Add to Home Screen**. Open the app from the home screen, then
  Settings, **Enable notifications**, **Send test notification**. Push only works from the home screen app.
- **Android (Chrome)**: Settings, **Install app** (or browser menu, Install). Then **Enable notifications**,
  **Send test notification**.

## Custom domain (optional)

```bash
fly certs add shop.example.com
```

Point a CNAME (or the A/AAAA records Fly shows) at your app, then update `BASE_URL`:

```bash
fly secrets set BASE_URL=https://shop.example.com
```

Passkeys are bound to the domain. After a domain change, sign in once by magic link and add a new passkey.

## Operations

- Logs: `fly logs`
- Shell: `fly ssh console`
- Backup the database:

```bash
fly ssh console -C "python scripts/backup_db.py /data/app.db /data/backup.db"
```

```bash
fly ssh sftp get /data/backup.db ./backup.db
```

- Scale memory if Chromium needs more later: `fly scale memory 4096`
