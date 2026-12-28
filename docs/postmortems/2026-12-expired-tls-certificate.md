# Expired TLS certificate, December 2026

## Summary

The certificate for `buildboard-siddhesh.duckdns.org` expired on 6 December 2026
at 18:39 UTC and was replaced on 28 December at about 18:29 UTC, roughly 22 days
later.

## Impact

- Chrome showed `NET::ERR_CERT_DATE_INVALID`. Because the site sends HSTS,
  visitors could not click through, and HTTP only redirects to HTTPS.
- Clients that verify certificates could not use the dashboard or the API.
- The backend and database were healthy when checked on 28 December.
- How many visitors or webhook deliveries failed was not measured.

## Detection

Seen by hand as a browser error on 28 December. Nothing monitored the
certificate, so the outage went unnoticed or unreported until then.

## Root cause

`certbot-renew.timer` was never enabled, so automatic renewal never ran.

Evidence, from the server before the timer was enabled:

- `systemctl list-unit-files` showed `certbot-renew.timer` as `disabled disabled`
  (its state and its vendor preset).
- `systemctl is-enabled certbot-renew.timer` printed `disabled`.
- The certificate was valid from 7 September to 6 December with no renewal in
  between.

The setup notes recorded renewal as "already scheduled", but had no step that
enabled the timer and no check that it was active. Port 80 was open, and the
deploy script does not touch the TLS settings.

## Fix

- Added a Certbot deploy hook that tests and reloads Nginx.
- Renewed with `certbot renew`; the new certificate is valid until 28 March 2027.
- Enabled and started `certbot-renew.timer`.
- Verified from outside: the certificate validates and `/health` returns 200.

## Prevention

- [TLS setup and renewal](../tls-setup.md) now has the enable and verify steps.
- A GitHub Actions check fails below 21 days, daily and on every push. Certbot
  normally renews well before that, so a failure means renewal is broken while
  there is still time to fix it.

### Why GitHub Actions and not an AWS alarm

The check connects from outside AWS and validates what a browser would receive,
so it catches a failed renewal, a renewal that Nginx never loaded, and an
unreachable site. An AWS-side alarm would need something new to publish the
days remaining (a Lambda function or a script on the instance, plus a metric and
an alarm), and a script on the instance would share the fate of the thing it
watches. The workflow needs no new infrastructure and no credentials. Its
weakness is that GitHub disables the schedule after 60 days without repository
activity.

## Open items

GitHub disables the daily schedule after 60 days without repository activity,
and with no pushes nothing then checks the certificate. Two ways to cover this,
neither set up yet:

- A calendar reminder in early March 2027 to check the site.
- A certificate monitor outside GitHub.
