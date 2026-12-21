# Install on a server

Use this when Mattermost and Efferhub run as ordinary services on one machine, with nginx in front. The Docker install, including the `https` profile, is in `docs/install.md`.

The paths below are examples. Replace them with the directories on the machine you are installing. Bind both services to `127.0.0.1` and let nginx be the only process on ports 80 and 443.

## Efferhub

Python 3.11 or newer, a virtualenv, and a filled-in `.env`:

```bash
git clone https://github.com/CODA-Research/EfferHub.git /opt/efferhub/src
python3 -m venv /opt/efferhub/.venv
/opt/efferhub/.venv/bin/pip install /opt/efferhub/src
cp /opt/efferhub/src/.env.example /opt/efferhub/.env
```

`EFFERHUB_HOST` should stay `127.0.0.1`. A systemd unit:

```ini
[Unit]
Description=Efferhub
After=network-online.target

[Service]
Type=simple
User=efferhub
Group=efferhub
WorkingDirectory=/opt/efferhub
EnvironmentFile=/opt/efferhub/.env
ExecStart=/opt/efferhub/.venv/bin/efferhub serve
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

Create the `efferhub` user, give it the data directory (`EFFERHUB_DATA_DIR`), and keep `.env` readable only by that user (`chmod 600`).

## Mattermost

Install Mattermost Team Edition from the upstream packages and run it on `127.0.0.1:8065`. Follow the current Mattermost deployment guide for the database and the service unit.

For a research server, set these in `config.json` or with environment variables:

- `ServiceSettings.EnableBotAccountCreation`: true
- `ServiceSettings.EnableUserAccessTokens`: true
- `LogSettings.EnableDiagnostics`: false
- `EmailSettings.SendPushNotifications`: false

Turn email notifications off as well unless the study needs them. Leave local mode off unless a tool on the same machine needs `mmctl --local`. Do not publish the Mattermost port past nginx.

Create each bot account in Mattermost, then create it in the Efferhub dashboard with that token. The token is stored encrypted with `FERNET_KEY`. The screens are in `docs/bots.md`.

## nginx and TLS

One site name is enough. nginx sends `/dashboard` to Efferhub and everything else to Mattermost. Mattermost needs the websocket locations upgraded.

```nginx
upstream mattermost {
    server 127.0.0.1:8065;
}

server {
    listen 443 ssl;
    server_name chat.example.org;

    client_max_body_size 50m;

    location /dashboard/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location = /dashboard {
        return 301 $scheme://$host/dashboard/;
    }

    location ~ /api/v[0-9]+/websocket$ {
        proxy_pass http://mattermost;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_read_timeout 600s;
    }

    location / {
        proxy_pass http://mattermost;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 600s;
    }
}
```

`chat.example.org` is a placeholder. Point `ServiceSettings.SiteURL` at the public `https://` address, and set the same origin in `MATTERMOST_URL` so the dashboard can reach Mattermost. Certificates from Let's Encrypt (`certbot --nginx`) are enough. Redirect port 80 to https.

## Backups

Copy these while the services are stopped, or with a snapshot that keeps them consistent:

- the Mattermost PostgreSQL database
- the Mattermost data directory (files and plugins)
- `EFFERHUB_DATA_DIR` (SQLite database, uploads, retrieval indexes)
- `.env`, stored apart from the database dump because it holds passwords and `FERNET_KEY`

A dump of PostgreSQL does not include the agent outputs. Those are only in the SQLite file. See `docs/data-export.md`.
