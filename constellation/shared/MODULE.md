# shared

Settings, redaction and the rules for trusting outside files; used everywhere.

**Edit this when you** add a setting or change what counts as a secret.
**Start at** `config.py`.

## Exposes
- `config.allowed_hosts` — host names the server answers to
- `config.child_env` — the environment without server secrets
- `config.data_dir` — the folder Constellation keeps files in
- `config.get_settings` — database URL, host, port, backstage root
- `config.is_server_secret` — whether an env var must not reach child processes
- `config.org_email_domains` — the organisation's email domains
- `redaction.new_id` — a short random id that redaction leaves alone
- `redaction.scrub` — redact secrets and personal data in text
- `redaction.scrub_obj` — `scrub` over a JSON-like value
- `safe_files.files` — every readable file under a folder of a checkout
- `safe_files.inside` — a path inside a root that is not secret, or ValueError
- `safe_files.validate_repo_url` — the URL if git may be given it, else ValueError

## Uses
- none

## Owns
- env `DATABASE_URL`, `CONSTELLATION_BACKSTAGE_ROOT`, `CONSTELLATION_HOST`, `CONSTELLATION_PORT`, `CONSTELLATION_ORG_EMAIL_DOMAINS`, `CONSTELLATION_ALLOWED_HOSTS`, `CONSTELLATION_DATA_DIR`
