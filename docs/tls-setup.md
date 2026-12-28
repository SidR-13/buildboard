# TLS setup and renewal

The site is served by Nginx on one t2.micro instance (Amazon Linux 2023) in
us-east-1, with a Let's Encrypt certificate managed by Certbot. Run these on the
instance, for example through Session Manager. Port 80 must stay open to the
internet for renewal.

## Install

```bash
sudo dnf install -y certbot python3-certbot-nginx
sudo certbot --nginx -d buildboard-siddhesh.duckdns.org
```

## Reload hook and automatic renewal

Installing Certbot is not enough: enable the timer explicitly.

```bash
sudo tee /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh >/dev/null <<'HOOK'
#!/bin/sh
nginx -t && systemctl reload nginx
HOOK
sudo chmod 755 /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh
sudo systemctl enable --now certbot-renew.timer
```

## Verify (do not skip)

```bash
sudo systemctl is-enabled certbot-renew.timer        # enabled
sudo systemctl is-active certbot-renew.timer         # active
sudo systemctl list-timers certbot-renew.timer       # shows a next run
sudo certbot renew --dry-run                         # succeeds
```

Repeat this section after rebuilding or replacing the instance.

## Deploys

`deploy.sh` (on the instance, not in this repo) edits only the `proxy_pass` port
in `/etc/nginx/conf.d/buildboard.conf`, then tests and reloads Nginx. It leaves
the TLS lines that Certbot manages alone.

## Expiry check

`scripts/check_cert_expiry.py` fails below 21 days, or if the certificate does
not validate. It runs daily and on every push (`.github/workflows/cert-expiry*.yml`).

GitHub disables scheduled workflows in a public repo after 60 days without
repository activity. Re-enable it with `gh workflow enable cert-expiry.yml`.
While the repo is quiet and the schedule is disabled, nothing checks the
certificate.
