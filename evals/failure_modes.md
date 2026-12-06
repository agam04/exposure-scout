# Failure modes

Facts from runs, logs and tests only. Every non-zero error class in an `evals/results/*_ops.json` file is
explained here. Times are UTC.

## Ops snapshot before evals (evals/results/2026-12-06_ops.json, window 2026-12-04 18:45 to 2026-12-06 02:20)

43 requests: 28 2xx, 4 3xx, 6 4xx, 5 5xx, 0 timeouts, latency p50 0.144 s, p95 0.691 s.

| Class | Count | Cause | Status |
|---|---|---|---|
| 500 on `/` and `/static/app.css` | 4 | First revision (d1ecd7e, 2026-12-04 18:49): FastAPI 0.165.1's built-in telemetry called `opentelemetry._logs.get_logger()` with a signature that breaks on opentelemetry-api 1.46.0. Local venv had 1.45.3. The 4 "Traceback" app error logs are these requests. | Fixed in 5bfe2d7: full lock file, opentelemetry-api pinned to 1.45.3. No 5xx on later revisions. |
| 502 on `/debug/edgar/fetch` | 1 | Deliberate G3 check with `https://evil.example/x`. The URL was refused before any network call, but the debug endpoint mapped every SecError to 502. | Fixed after this snapshot: refused URLs return 400; 502 is kept for SEC-side failures. |
| 401 on `/debug/edgar/search`, `/admin`, `/watchlist`, `/runs/{id}/approval` | 4 | Deliberate checks that admin-only endpoints refuse requests without the token (G4). Each wrote a G4 guardrail event. | Expected. |
| 409 on `/runs/{id}/approval` | 1 | Deliberate check: approving a run that is not paused is refused. | Expected. |
| 400 on `/runs` | 1 | Deliberate A2 check: the injected question was refused by G2/G6. | Expected. |
| App log `scout.runner: run failed` | 1 | Run 8d5a298b on the deployed service failed with `llm:no_api_key`: NIM_API_KEY was not configured yet. | Expected until the key is added. |

## Known limitations (from design, not yet measured)

- EDGAR full-text search matches words, not meaning. A filer that describes TSMC only as "our foundry partner" is invisible to keyword queries.
- Customers disclosed only as "Customer A" are reported as `undisclosed`; we never guess who they are.
- One hop only: the supplier of a supplier is out of scope.
- A run that is executing (not paused) when its Cloud Run instance stops does not resume. It is marked failed after 15 minutes. Paused runs resume from Postgres.
- The per-IP rate limit is per instance (max 2 instances), not global.
