# Moving to the slim Menu Planner

Target: LXC 108 `apps` (172.16.255.17), next to Tandoor. Caddy: LXC 101. Authelia: LXC 103.
Commands run from your workstation unless a step says otherwise. `KEY` means
`~/Desktop/Proxmox server/keys/`.

## 0. Before you start

- Optional but advised, on the Proxmox host: `pct set 108 --memory 2048`. Tandoor uses about 900 MB of
  the current 1536 MB; Menu Planner adds about 200 MB.
- **Tandoor:** its USDA lookup needs `FDC_API_KEY` in Tandoor's **own** environment. Without it Tandoor
  uses `DEMO_KEY`, which hits its rate limit quickly. (The homelab log says it is already set.)
- Each person needs an LLDAP account in `users` or `admins`, and their own read-scope Tandoor API token.

## 1. Back up

Take a fresh copy of the old database **from the old server**, after people stop using it:

```bash
ssh OLD_SERVER "sqlite3 /opt/menu-planner/data/menu_planner.db '.backup /tmp/menu_planner.db'"
scp OLD_SERVER:/tmp/menu_planner.db ./old-menu-planner.db
ssh OLD_SERVER "sudo systemctl disable --now menu-planner"   # so no new data lands there
```

Keep this file. Also take a PBS backup of LXC 108.

## 2. Copy the code and configure

```bash
cd ~/Desktop/menu-planner-slim
tar --exclude=.git --exclude='*.db' -cz . | ssh -i "KEY/apps_lxc" root@172.16.255.17 \
  'mkdir -p /root/menu-planner && tar -xz -C /root/menu-planner'
scp -i "KEY/apps_lxc" old-menu-planner.db root@172.16.255.17:/root/menu-planner/old.db
```

On LXC 108:

```bash
cd /root/menu-planner/deploy
cp env/compose.env.example env/compose.env
cp env/backend.env.example env/backend.env && chmod 600 env/backend.env
docker compose --env-file env/compose.env build
python3 -c "import secrets; print(secrets.token_hex(32))"                       # SECRET_KEY
docker run --rm --entrypoint python menu-planner-backend -c \
  "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())" # TOKEN_ENCRYPTION_KEY
nano env/backend.env     # both keys, and your contact email in OFF_USER_AGENT
```

Store `TOKEN_ENCRYPTION_KEY` with your other credentials.

## 3. Migrate (before anyone can sign in)

The import refuses a database that already has users.

```bash
chmod 644 ../old.db
C="docker compose --env-file env/compose.env"
$C run --rm backend flask db upgrade
$C run --rm -v /root/menu-planner/old.db:/tmp/old.db:ro backend \
  flask migrate-legacy /tmp/old.db --export /data/recipes-export.json
$C run --rm backend flask link-user OLD_NAME AUTHELIA_NAME     # once per person
```

Copied: users (no passwords), goals, weight, and menu entries as food log rows. A meal that was shared
is copied to each person it was shared with, as the old totals counted it. Not copied: the USDA cache,
households, shopping lists, ratings. Recipes go to `recipes-export.json` only:

```bash
$C run --rm backend cat /data/recipes-export.json > /root/menu-planner/recipes-export.json
```

## 4. Start

```bash
$C up -d
$C ps
```

## 5. Authelia (LXC 103)

Add the rule in `deploy/proxy/authelia-access-control.yml` to `access_control.rules` in
`configuration.yml` (copy the file first), then restart Authelia.

## 6. Caddy (LXC 101)

Add `deploy/proxy/Caddyfile.snippet` inside the `*.charaska.com` block of
`~/helpers/caddy/Caddyfile` (copy the file first). Then:

```bash
docker exec caddy caddy validate --config /etc/caddy/Caddyfile
docker exec caddy caddy reload --config /etc/caddy/Caddyfile
```

## 7. DNS cutover

- AdGuard: add the rewrite `menu-planner.charaska.com` -> `172.16.255.10`.
- Nothing in the homelab is open to the internet, so away from home the phones need Tailscale.
- Keep the old public DNS record until you are satisfied, then remove it at GoDaddy. Leave the other
  records alone.
- Uptime Kuma: add a monitor. The dashboard answers only Caddy, so monitor
  `https://menu-planner.charaska.com` and accept the redirect to sign-in (302) as up.

## 8. Check

1. Open `https://menu-planner.charaska.com`, sign in, link your Tandoor token in Settings.
2. From another LAN machine, `curl -i -H 'Remote-User: x' -H 'Remote-Groups: admins'
   http://172.16.255.17:8081/api/me` must return **403**. If it returns data, stop the stack.
3. Your history, goals and weight are there.
4. Delete `/root/menu-planner/old.db` once you are satisfied.

## Rollback

1. Remove the Caddy block and the Authelia rule; reload both. Remove the AdGuard rewrite.
2. On LXC 108: `docker compose --env-file env/compose.env down` (without `-v`, so the data stays).
3. On the old server: `sudo systemctl enable --now menu-planner`, and restore its DNS record if removed.

The old database was never modified. Anything logged in the new app is not copied back.

## Restoring a nightly backup

Backups are in the `data` volume at `/data/backups`, 14 days.

```bash
$C stop backend jobs
$C run --rm backend sh -c 'cp /data/backups/menu_planner-YYYY-MM-DD.db /data/menu_planner.db && rm -f /data/menu_planner.db-wal /data/menu_planner.db-shm'
$C up -d
```
