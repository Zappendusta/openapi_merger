# openapi-merger

A self-hosted HTTP service that fetches multiple OpenAPI documents, applies route
transformations, merges them into a single unified spec, and exposes the result
over HTTP — with optional Basic Auth and in-memory caching.

## What it does

1. **Fetches** 1–N upstream OpenAPI specs (JSON or YAML) on demand, supporting
   per-source Basic Auth.
2. **Transforms** route prefixes for each source independently, optionally
   **discards** unwanted upstream paths by prefix
   (e.g. `discard_paths: [/internal]` drops all paths starting with `/internal`),
   and **stamps** every operation with `x-origin-api: <source name>` so
   consumers can group or filter routes by their upstream API.
3. **Merges** all specs into one OpenAPI 3.x document:
   - Duplicate schemas with identical content are silently deduplicated.
   - Colliding schemas (same name, different content) are automatically
     prefixed per source (e.g. `UsersError`, `OrdersError`).
   - Duplicate paths raise a 502 error at request time.
4. **Serves** the merged spec at a configurable path, with optional Basic Auth,
   in JSON or YAML format.

Results are cached in memory for `cache_ttl_seconds` (default 600 s / 10 min; `0` disables caching). A `?refresh=true` query parameter forces a rebuild.

## Merge endpoints

The service exposes four merge endpoints. Each runs the same fetch + transform + cache pipeline but plugs a different merge engine:

| Endpoint | Engine | Path collision | Component collision | Security scheme |
|---|---|---|---|---|
| `/inhouse/openapi.json` | built-in | 502 error | source-prefix rename | source-prefix rename |
| `/redocly/openapi.json` | `redocly join` | 502 error | `--prefix-components-with-info-prop title` | 502 error |
| `/speakeasy/openapi.json` | `speakeasy merge` | fragment paths (`#suffix`) | last-wins + warning | last-wins |
| `/openapi-merge/openapi.json` | `openapi-merge-cli` | dispute prefix | dispute prefix | first-wins |

The root `spec_path` (default `/openapi.json`) is aliased to the engine named by `default_merger` in `service.yaml`.

### Route origin marking

Every operation in the merged spec carries a vendor extension identifying its
upstream source:

```yaml
paths:
  /api/users/list:
    get:
      x-origin-api: users   # the source `name` from sources.yaml
```

The stamp is applied before merging, so it survives all four merge engines. If
an upstream spec already sets `x-origin-api`, it is overwritten — this service
is the authority on origin. Path-level keys (`parameters`, `summary`,
`servers`, ...) are left untouched.

### Switching the default engine

In `service.yaml`:

```yaml
spec_path: /openapi.json
default_merger: speakeasy   # one of: inhouse | redocly | speakeasy | openapi-merge
info:
  title: My Merged API
  version: 1.0.0
```

If `default_merger` is missing it defaults to `inhouse`.

### Binary availability

External engines are probed at startup. If a binary is missing, the corresponding endpoint returns HTTP 503; the rest of the service is unaffected. The bundled Docker image contains all three; if you run from source you can install on demand:

```bash
npm install -g @redocly/cli openapi-merge-cli
curl -fsSL https://go.speakeasy.com/cli-install.sh | sh
```

## Quick start with Docker

The image is published to GitHub Container Registry:

```bash
docker pull ghcr.io/Zappendusta/openapi_merger:latest
```

Run with your config directory mounted. The container listens on the `port` from `service.yaml` (default 8080); the `PORT` env variable overrides it:

```bash
docker run -p 8080:8080 \
  -v $(pwd)/config:/config \
  ghcr.io/Zappendusta/openapi_merger:latest
```

To listen on a different port:

```bash
docker run -e PORT=9000 -p 9000:9000 \
  -v $(pwd)/config:/config \
  ghcr.io/Zappendusta/openapi_merger:latest
```

The service expects two files in `/config/`:
- `service.yaml` — server settings
- `sources.yaml` — upstream API sources

## Configuration

### service.yaml

```yaml
port: 8080                 # listening port (env var PORT overrides this)
spec_path: /openapi.json   # path where the merged spec is served
cache_ttl_seconds: 600     # merged-spec cache lifetime; 0 disables caching
operation_id_prefix: on_conflict  # in-house engine: on_conflict | always (see below)

info:
  title: My Merged API
  version: 1.0.0

# Optional Basic Auth for the merged spec endpoint
# auth:
#   username: admin
#   password: secret
```

The env vars `MERGER_AUTH_USERNAME` and `MERGER_AUTH_PASSWORD` (both or neither) replace `auth:`, so the password
can come from a Kubernetes Secret instead of the mounted config file.

`operation_id_prefix` (in-house engine only):

- `on_conflict` (default): an operationId keeps its name unless an earlier source already uses it; then
  it gets the source's `schema_prefix`, or a numeric suffix. Which operation keeps the plain name depends
  on source order and on what the other sources contain.
- `always`: every operationId becomes `<schema_prefix>_<operationId>` (e.g. `ContactApi_Archive`), so its
  name depends only on its own source. Client generators can strip the prefix again
  (openapi-generator: `removeOperationIdPrefix=true`, delimiter `_`, count 1). A clash left after
  prefixing (a duplicate within one source) still gets `_2`, `_3`, ...

### sources.yaml

```yaml
sources:
  - name: users              # also stamped as x-origin-api on each operation
    url: http://users-service/openapi.json
    schema_prefix: Users     # prefix applied to schemas on collision
    # auth:                  # optional upstream Basic Auth
    #   username: svc
    #   password: secret
    discard_paths:           # drop these upstream paths before merging
      - /internal            # any path starting with /internal is excluded
    route_transforms:
      - from: /api
        to: /api/users       # rewrites /api/... → /api/users/...

  - name: orders
    url: http://orders-service/openapi.yaml
    schema_prefix: Orders
    route_transforms:
      - from: /api
        to: /api/orders
```

### Config file locations

| Env variable       | Default                  | Purpose                              |
|--------------------|--------------------------|--------------------------------------|
| `SERVICE_CONFIG`   | `/config/service.yaml`   | Server settings                      |
| `SOURCES_CONFIG`   | `/config/sources.yaml`   | Source APIs                          |
| `PORT`             | `port` from service.yaml | Listening port override              |

## API

| Method | Path                   | Description                                      |
|--------|------------------------|--------------------------------------------------|
| GET    | `<spec_path>`          | Returns the merged OpenAPI spec                  |
| GET    | `/health`              | Health check — returns `{"status": "ok"}`        |
| POST   | `/admin/cache/clear`   | Invalidate the in-memory merged-spec cache. Returns 204. Auth-protected when `auth` is configured. Next GET on the spec endpoint rebuilds from upstreams. |

### Query parameters for the spec endpoint

| Parameter  | Values           | Default  | Description                        |
|------------|------------------|----------|------------------------------------|
| `format`   | `json` \| `yaml` | `json`   | Response format                    |
| `refresh`  | `true` \| `false`| `false`  | Force re-fetch and re-merge        |

## Running locally (without Docker)

Requires Python 3.12+.

```bash
pip install -e ".[dev]"

SERVICE_CONFIG=example/service.yaml \
SOURCES_CONFIG=example/sources.yaml \
python -m openapi_merger
```

> **Note:** The example configs point to placeholder upstream URLs (`http://users-service/...`). The service will start, but the first request to the spec endpoint will return a 502 until you update `sources.yaml` with real upstream URLs.

## Running tests

```bash
pip install -e ".[dev]"
pytest
```

## Logging

The service emits structured logs to stdout. Each pipeline event is one line.

Default format is **logfmt** (`key=value`) — readable in `kubectl logs` and parseable by Loki / ELK alike. Set `LOG_FORMAT=json` for pure JSON.

Set `LOG_LEVEL` to one of `DEBUG`, `INFO` (default), `WARNING`, `ERROR`.

Key events:

| Event                             | Level   | Meaning                                              |
|-----------------------------------|---------|------------------------------------------------------|
| `app.build_info`                  | info    | One-shot startup banner: version, git SHA/branch, build time, Python, platform, hostname, PID, dependency versions. |
| `app.startup`                     | info    | Service started, configs loaded.                     |
| `request.completed`               | info    | HTTP request finished — includes `request_id`, status, duration. |
| `merge.cache.hit`                 | info    | Served from in-process cache.                        |
| `merge.cache.miss`                | info    | Cache empty or `?refresh=true` — rebuilding.          |
| `merge.cache.clear`               | info    | `POST /admin/cache/clear` invalidated the cache; `had_cache` indicates whether a cached value was discarded. |
| `spec.fetch.start` / `spec.fetch.ok` | info | Upstream OpenAPI fetched.                          |
| `spec.fetch.failed`               | error   | Upstream returned non-200 or connection failed.      |
| `spec.transform.ok`               | info    | Per-source path filter + rewrite summary.            |
| `merge.collision.schema`          | warning | Same schema name with different content across sources — resolved by prefixing. |
| `merge.collision.security_scheme` | warning | Same securityScheme name with different content across sources — resolved by prefixing. |
| `merge.collision.operation_id`    | warning | Duplicate operationId — resolved by source prefix or numeric suffix. `reason` field: `within_source`, `cross_source`, or `post_prefix`. |
| `merge.path_collision`            | error   | Duplicate path across sources — request fails 502.   |
| `merge.build.ok` / `merge.build.failed` | info/error | Merge pipeline result.                       |

Every log emitted during an HTTP request carries the same `request_id`, also returned in the `X-Request-ID` response header — copy it from a failed request to grep the pod log.

## Project structure

```
openapi_merger/
├── src/openapi_merger/
│   ├── main.py          # FastAPI app, auth middleware, lifespan wiring
│   ├── config.py        # Pydantic models for service.yaml / sources.yaml
│   ├── fetcher.py       # Async HTTP fetch (httpx), JSON/YAML auto-detect
│   ├── transformer.py   # Path discard, route prefix rewriting, x-origin-api stamping
│   ├── merger.py        # Schema collision detection, spec merging (in-house engine)
│   ├── mergers/         # Pluggable merge engines: inhouse, redocly, speakeasy, openapi-merge
│   ├── orchestrator.py  # Coordinates fetch → transform → merge, in-memory cache
│   ├── logging_config.py # Structured logging (logfmt / JSON)
│   └── build_info.py    # Startup build-info banner
├── tests/               # pytest suite (unit + integration with respx mocks)
├── example/             # Example service.yaml and sources.yaml
├── Dockerfile           # python:3.12-slim, installs package, runs uvicorn
└── pyproject.toml       # Hatchling build, dependencies, pytest config
```

## How it was built

This project was designed and implemented with [Claude Code](https://claude.ai/code)
(Anthropic's AI coding assistant), using the
[Superpowers skill suite](https://github.com/obra/superpowers) for structured
AI-driven development workflows. The original design intent was captured in
`idea.txt` and then translated into a production-ready service through iterative
AI-assisted development:

- **FastAPI** was chosen for its async-native request handling and automatic
  OpenAPI introspection (disabled here, since the service _is_ an OpenAPI tool).
- **httpx** provides async HTTP with a clean auth API for upstream fetches.
- **Pydantic v2** models validate both config files at startup, failing fast on
  misconfiguration.
- **Hatchling** is the build backend — minimal configuration, PEP 517 compliant.
- **GitHub Actions** builds and pushes the Docker image to GHCR on every push
  to `master` and on version tags, gated behind a `pytest` run.

The core merge logic in `merger.py` handles the tricky case of schema collisions:
identical schemas are silently deduplicated; schemas with the same name but
different content are renamed with a per-source prefix to avoid silent data loss.

## CI / Docker image

GitHub Actions workflow (`.github/workflows/docker-publish.yml`):

1. Runs `pytest` on every push to `master`, every `v*.*.*` tag push, and every PR targeting `master`.
2. On push to `master` or a `v*.*.*` tag: builds and pushes to GHCR.

Image tags produced: `latest` (master), `sha-<short>`, semver `vX.Y.Z` / `vX.Y`.

### Baking build metadata into the image

Build args `BUILD_GIT_SHA`, `BUILD_GIT_BRANCH`, and `BUILD_TIME` are surfaced at container startup via the `app.build_info` log event. For a local build:

```bash
docker build \
  --build-arg BUILD_GIT_SHA=$(git rev-parse HEAD) \
  --build-arg BUILD_GIT_BRANCH=$(git rev-parse --abbrev-ref HEAD) \
  --build-arg BUILD_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ) \
  -t openapi_merger:dev .
```

The CI workflow passes these automatically.
