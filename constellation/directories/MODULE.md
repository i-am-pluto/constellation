# directories

Context directories: one repository that describes many applications.

## Exposes
- `routes.router` — JSON API routes
- `service.CATALOG_ID` — the catalog id of the directory connector
- `service.CATEGORY` — the vendor category `directory`
- `service.add` — add or change a context directory
- `service.check_location` — validate a directory URL or folder
- `service.existing` — the directory of a name, or None
- `service.node_id` — the connector node of a directory
- `service.visible_to` — the directories an application may read

## Uses
- `config`: `data_dir`
- `connectors`: `catalog.catalog_entry`
- `graph`: `dependencies.get_graph_service`, `models.user_source`, `service.GraphService`
- `safe_files`: `validate_repo_url`
- `vendors`: `dependencies.get_vendor_store`, `exceptions.VendorNotFound`, `service.add`, `service.slug`, `store.VendorStore`

## Owns
- route `/api/directories`
- files `<data dir>/directories/<id>/` (cloned directories)
- env `CONSTELLATION_REPOS_ROOT`
