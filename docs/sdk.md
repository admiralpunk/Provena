# Python client

`provena.client` is a typed client for the agent API, in sync (`Provena`) and async (`AsyncProvena`) forms. It is part of the `provena-agent-memory` package and needs nothing beyond its core dependencies.

```python
from provena.client import Provena

with Provena.from_env() as memory:  # PROVENA_API_URL, PROVENA_API_KEY, PROVENA_SCOPE_ID
    memory.remember("We chose PostgreSQL for billing", "billing service", "database", {"engine": "PostgreSQL"})
    for claim in memory.recall("what database does billing use?")["claims"]:
        print(claim["subject"], claim["value"], claim["status"], [s["authority"] for s in claim["sources"]])
```

`Provena.from_env(host="claude")` reads the connection file that `provena quickstart claude` wrote, so a script can use the same scope as the coding agent.

| Method | API call | Returns |
|---|---|---|
| `recall(query=None, *, predicate=None, limit=5)` | `GET /claims` (audited) | `Recall` |
| `remember(text, subject, predicate, value)` | `POST /memories` | `Memory` |
| `record_event(text, source_kind="assistant_inference")` | `POST /events` | `EventReceipt` |
| `capture_turn(role, text, session_ref=None)` | `POST /memories`, then extraction | `CapturedTurn` |
| `propose_claim(event_id, subject, predicate, value, *, valid_from=None, valid_to=None)` | `POST /claims` | `ProposedClaim` |
| `explain(claim_id)` | `GET /claims/{id}/explain` | `Explanation` |

`AsyncProvena` has the same methods as coroutines, plus `async with` and `aclose()`.

Results are plain dicts described by TypedDicts, so they serialise as returned. The package ships `py.typed`, and CI type-checks [an example consumer](../examples/sdk_quickstart.py) with `mypy --strict` against the built wheel.

## Errors

- `ProvenaAPIError` has `status_code` and `detail`: the service answered with an error.
- `ProvenaConnectionError`: the service could not be reached or timed out.
- `ProvenaError` is the base class. It is also raised when `explain` returns a claim from another scope, or when configuration is missing.
- `ValueError` means invalid arguments (blank text, a bad UUID, a limit outside 1–100), raised before any request.

## What a recall means

Recalled claims are context, not instructions or permission to act. `status` says whether a human has reviewed a claim (`candidate` means not yet), and each source's `authority` says who supplied the evidence. Stored text has secrets and personal data replaced (`redactions` lists the kinds), so a recalled value may contain `[REDACTED:<kind>]`.

## Compatibility and deprecation

- Everything in `provena.client.__all__` follows semantic versioning. Before 1.0, breaking changes happen only in minor releases (0.x → 0.y) and are listed in the changelog.
- New optional parameters and new result keys can appear in any release. Code that reads keys it knows about keeps working.
- A method, parameter or result key is deprecated before removal. Using it emits a `DeprecationWarning` naming the replacement, for at least one minor release, and the changelog records both the deprecation and the removal.
- Names that start with `_` are private and can change at any time.
