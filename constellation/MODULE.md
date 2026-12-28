# constellation: the single-file modules

Each directory has its own MODULE.md; this one covers the files next to them. Format and rules:
`tests/test_modules.py`.

## __main__

`python -m constellation`: starts the API server.

### Exposes
- none

### Uses
- `config`: `get_settings`

### Owns
- none

## config

Settings read from the environment.

### Exposes
- `allowed_hosts` — host names the server answers to
- `child_env` — the environment without server secrets
- `data_dir` — the folder Constellation keeps files in
- `get_settings` — database URL, host, port, backstage root
- `is_server_secret` — whether an env var must not reach child processes
- `org_email_domains` — the organisation's email domains

### Uses
- none

### Owns
- env `DATABASE_URL`, `CONSTELLATION_BACKSTAGE_ROOT`, `CONSTELLATION_HOST`, `CONSTELLATION_PORT`, `CONSTELLATION_ORG_EMAIL_DOMAINS`, `CONSTELLATION_ALLOWED_HOSTS`, `CONSTELLATION_DATA_DIR`

## directories

Context directories: one repository that describes many applications.

### Exposes
- `CATALOG_ID` — the catalog id of the directory connector
- `CATEGORY` — the vendor category `directory`
- `add` — add or change a context directory
- `check_location` — validate a directory URL or folder
- `existing` — the directory of a name, or None
- `node_id` — the connector node of a directory
- `visible_to` — the directories an application may read

### Uses
- `config`: `data_dir`
- `connectors`: `catalog.catalog_entry`
- `graph`: `models.user_source`
- `safe_files`: `validate_repo_url`
- `vendors`: `service.add`, `service.slug`, `store.VendorNotFound`

### Owns
- files `<data dir>/directories/<id>/` (cloned directories)
- env `CONSTELLATION_REPOS_ROOT`

## links

How applications talk to each other, through `interface` nodes.

### Exposes
- `KINDS` — the kinds of link between applications
- `add_link` — write one link between two applications
- `link_calls` — draw the links the scanned code states outright
- `neighbour_apps` — applications one hop away
- `outbound_calls` — HTTP calls the scanners saw, by application
- `peers` — the other ends of an application's interfaces

### Uses
- `graph`: `models.Edge`, `models.Node`, `models.scanner_source`

### Owns
- none

## redaction

Redaction of everything stored, logged or shown to a model.

### Exposes
- `new_id` — a short random id that redaction leaves alone
- `scrub` — redact secrets and personal data in text
- `scrub_obj` — `scrub` over a JSON-like value

### Uses
- `config`: `org_email_domains`

### Owns
- none

## safe_files

What from outside may be trusted: checkout files and repository URLs.

### Exposes
- `files` — every readable file under a folder of a checkout
- `inside` — a path inside a root that is not secret, or ValueError
- `validate_repo_url` — the URL if git may be given it, else ValueError

### Uses
- none

### Owns
- none
