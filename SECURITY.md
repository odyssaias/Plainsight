# Security Policy

plainsight runs on your machine, reads public web pages, and can hold API keys. This page says what is protected,
what is not, and how to report a problem.

## Supported versions

The latest release (`0.2.x`) gets security fixes. Older versions will probably keep working, but they are not
supported. There are no backports unless the fix is trivial.

## Reporting a vulnerability

Please **do not open a public issue with exploit details** before there is a fix.

- Email **Odyssaias@proton.me** with the version, what you found, and how to reproduce it.
- If you prefer GitHub, open an issue that says only "security report, please contact me" and I will reply with a
  private channel.

This is a one-person hobby project: no bounty, no SLA. I will acknowledge reports within about a week (the same
cadence as issues) and tell you honestly whether and when I can fix it. Good-faith research on your own installation
is welcome; do not test against other people's instances.

## What the app does to protect itself

- **Loopback only.** The web UI and JSON API bind `127.0.0.1`; there is no option to bind a public interface.
- **Host and Origin allowlist.** Requests with an unexpected `Host` or a cross-site `Origin` get 403 (DNS-rebinding
  and CSRF protection). POSTs must be `application/json`; bodies are capped at 1 MB.
- **Strict response headers.** `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, and a CSP of
  `default-src 'self'` (inline styles allowed, no inline scripts, no third-party script loads).
- **History IDs are validated** against a strict pattern before a file is read or deleted, so the history endpoint
  cannot be used for path traversal.
- **Keys stay local.** `config.toml` is written with mode `600`; the UI and API return secrets masked. Prefer
  `api_key_env` so the key never touches disk. Keys are sent only to the AI/search provider they belong to.
- **No telemetry.** No analytics, crash reporting, update pings or accounts. Network requests go to the sources you
  enabled (and the search engine, registry APIs and AI provider you configured).
- **Fetched content is treated as text.** Pages are parsed to text; scripts are never executed. Quotes are escaped
  before being rendered in the UI.
- **The container runs as a non-root user** (UID 1000) with only `/config` and `/data` writable.

## Reverse proxies and self-hosting

`PLAINSIGHT_ALLOWED_HOSTS` exists so a reverse proxy (for example Tailscale Serve) can forward requests without
tripping the Host check. **It weakens the DNS-rebinding protection**: only set it to hostnames you control, and put
TLS plus authentication in front. Never publish the port directly to the internet, and never set it to `*`.

Reports and configuration are stored unencrypted in the config/data directories (or the mounted volumes). Use disk
encryption if that matters to you.

## Out of scope

- A result being wrong, incomplete or out of date. That is a quality bug, not a vulnerability; please open a normal
  issue with the sources.
- Security of third-party sites the app reads, and of the AI provider you choose.
- Denial of service against your own installation by running expensive checks (one check at a time is enforced, but a
  local model can still be slow).
- Someone with access to your user account reading your config: files are `600`, but they are not encrypted at rest.
