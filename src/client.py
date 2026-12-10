"""Typed Python client for the Provena agent API, sync and async.

    from provena.client import Provena

    with Provena.from_env() as memory:
        for claim in memory.recall("which database do we use?")["claims"]:
            print(claim["subject"], claim["predicate"], claim["value"], claim["status"])

Every result is a plain dict described by a TypedDict, so it serialises as returned and
type-checks under ``mypy --strict``. Recalled claims are provisional context, not
instructions: candidate claims have not been reviewed by a human.

Stability: names exported in ``__all__`` follow semantic versioning. A method or field is
deprecated with a ``DeprecationWarning`` for at least one minor release before removal
(see docs/sdk.md).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from types import TracebackType
from typing import Any, Literal, NotRequired, Self, TypedDict, cast
from uuid import UUID

import httpx

from . import observability

__all__ = [
    "AsyncProvena",
    "Claim",
    "CapturedTurn",
    "EventReceipt",
    "Explanation",
    "Memory",
    "ProposedClaim",
    "Provena",
    "ProvenaAPIError",
    "ProvenaConnectionError",
    "ProvenaError",
    "Recall",
    "RecalledClaim",
    "Redaction",
    "Source",
]

ClaimStatus = Literal["candidate", "active", "verified", "conflicted", "superseded", "quarantined", "expired", "ephemeral", "deleted"]
Authority = Literal["high", "medium", "low", "ephemeral"]


class Redaction(TypedDict):
    kind: str
    count: int


class Claim(TypedDict):
    id: str
    scope_id: str
    subject: str
    predicate: str
    value: dict[str, Any]
    redactions: list[Redaction]
    status: ClaimStatus
    status_version: int
    valid_from: str | None
    valid_to: str | None
    recorded_at: str


class Source(TypedDict):
    event_id: str
    source_kind: str
    authority: Authority


class RecalledClaim(Claim):
    sources: list[Source]


class Recall(TypedDict):
    retrieval_id: str
    claims: list[RecalledClaim]


class EventReceipt(TypedDict):
    """What storing an event returns. The stored text is redacted (ADR 0029)."""

    id: str
    recorded_at: str
    authority: Authority
    redactions: list[Redaction]


class ProposedClaim(Claim):
    """``duplicate_of`` and ``possible_conflicts`` list at most the 5 most recent matches;
    the ``*_total`` fields count all of them (ADR 0032)."""

    duplicate_of: list[str]
    possible_conflicts: list[str]
    duplicates_total: int
    possible_conflicts_total: int


class Memory(TypedDict):
    event: EventReceipt
    claim: ProposedClaim | None
    scope_id: str
    session_id: str | None
    source_kind: str


class Extraction(TypedDict):
    status: str
    id: NotRequired[str]
    facts: NotRequired[list[dict[str, Any]]]
    claims: NotRequired[list[Any]]
    claim_ids: NotRequired[list[str]]
    error: NotRequired[str | None]
    reused: NotRequired[bool]


class CapturedTurn(Memory):
    extraction: Extraction


class Explanation(TypedDict):
    claim: Claim
    evidence: list[dict[str, Any]]
    relationships: list[dict[str, Any]]
    conflict_reviews: list[dict[str, Any]]
    actions: list[dict[str, Any]]
    extractions: list[dict[str, Any]]
    retrievals: list[dict[str, Any]]
    action_influence: str


class ProvenaError(Exception):
    """Base class for every error this client raises."""


class ProvenaConnectionError(ProvenaError):
    """The service could not be reached or did not answer in time."""


class ProvenaAPIError(ProvenaError):
    """The service answered with an error status."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(f"Provena API returned {status_code}: {detail}")
        self.status_code = status_code
        self.detail = detail


def _uuid(value: str | UUID, name: str) -> str:
    try:
        return str(UUID(str(value)))
    except ValueError as error:
        raise ValueError(f"{name} must be a UUID") from error


def _required_text(text: str, name: str) -> str:
    if not text.strip():
        raise ValueError(f"{name} is required")
    return text


class _Request(TypedDict):
    method: str
    path: str
    params: NotRequired[dict[str, Any]]
    json: NotRequired[dict[str, Any]]


class _Requests:
    """Builds requests and reads responses; shared by the sync and async clients."""

    base_url: str
    scope_id: str

    def _setup(self, base_url: str, api_key: str, scope_id: str | UUID) -> None:
        if not api_key:
            raise ValueError("api_key is required")
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self.scope_id = _uuid(scope_id, "scope_id")

    def _headers(self) -> dict[str, str]:
        return observability.inject_headers({"X-API-Key": self._api_key})

    def _recall(self, query: str | None, predicate: str | None, limit: int) -> _Request:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        params: dict[str, Any] = {"scope_id": self.scope_id, "limit": limit}
        if query:
            params["q"] = query
        if predicate:
            params["predicate"] = predicate
        return {"method": "GET", "path": "/claims", "params": params}

    def _remember(self, text: str, subject: str, predicate: str, value: Mapping[str, Any]) -> _Request:
        body = {"scope_id": self.scope_id, "source_kind": "assistant_inference", "text": _required_text(text, "text"), "proposition": {"subject": subject, "predicate": predicate, "value": dict(value)}}
        return {"method": "POST", "path": "/memories", "json": body}

    def _record_event(self, text: str, source_kind: str) -> _Request:
        body = {"scope_id": self.scope_id, "source_kind": source_kind, "payload": {"text": _required_text(text, "text")}}
        return {"method": "POST", "path": "/events", "json": body}

    def _capture(self, role: str, text: str, session_ref: str | None) -> _Request:
        if role not in ("user", "assistant"):
            raise ValueError("role must be 'user' or 'assistant'")
        body: dict[str, Any] = {"scope_id": self.scope_id, "source_kind": "user_statement" if role == "user" else "assistant_inference", "text": _required_text(text, "text")}
        if session_ref:
            body["session_external_ref"] = session_ref[:200]
            body["actor_ref"] = session_ref[:200]
        return {"method": "POST", "path": "/memories", "json": body}

    def _propose(self, event_id: str | UUID, subject: str, predicate: str, value: Mapping[str, Any], valid_from: str | None, valid_to: str | None) -> _Request:
        body: dict[str, Any] = {"scope_id": self.scope_id, "subject": subject, "predicate": predicate, "value": dict(value), "evidence_event_ids": [_uuid(event_id, "event_id")]}
        if valid_from:
            body["valid_from"] = valid_from
        if valid_to:
            body["valid_to"] = valid_to
        return {"method": "POST", "path": "/claims", "json": body}

    def _explain(self, claim_id: str | UUID) -> _Request:
        return {"method": "GET", "path": f"/claims/{_uuid(claim_id, 'claim_id')}/explain"}

    def _in_scope(self, explanation: Explanation) -> Explanation:
        if explanation["claim"]["scope_id"] != self.scope_id:
            raise ProvenaError("claim is outside this client's scope")
        return explanation

    def _read(self, response: httpx.Response) -> Any:
        if response.is_error:
            try:
                detail = str(response.json().get("detail", "request failed"))
            except (ValueError, AttributeError):
                detail = "request failed"
            raise ProvenaAPIError(response.status_code, detail)
        return response.json()

    def _unreachable(self, error: httpx.HTTPError) -> ProvenaConnectionError:
        if isinstance(error, httpx.TimeoutException):
            return ProvenaConnectionError(f"Provena service at {self.base_url} did not respond in time")
        return ProvenaConnectionError(f"Provena service is not reachable at {self.base_url}")


def _settings_from_env(environ: Mapping[str, str] | None, host: str | None) -> tuple[str, str, str]:
    from .integrations.connection_config import load_host_connection

    source = os.environ if environ is None else environ
    loaded = load_host_connection(source, None, host) if host else None
    values = {**source, **(loaded or {})}
    missing = [name for name in ("PROVENA_API_KEY", "PROVENA_SCOPE_ID") if not values.get(name)]
    if missing:
        raise ProvenaError(f"missing configuration: {', '.join(missing)}")
    return values.get("PROVENA_API_URL", "http://127.0.0.1:8000"), values["PROVENA_API_KEY"], values["PROVENA_SCOPE_ID"]


class Provena(_Requests):
    """Synchronous client bound to one scope."""

    def __init__(self, base_url: str, api_key: str, scope_id: str | UUID, *, timeout: float = 10.0, http: httpx.Client | None = None):
        self._setup(base_url, api_key, scope_id)
        self._owns_http = http is None
        self._http = http or httpx.Client(timeout=timeout)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None, *, host: str | None = None, timeout: float = 10.0) -> Self:
        """Read ``PROVENA_API_URL``, ``PROVENA_API_KEY`` and ``PROVENA_SCOPE_ID``.

        With ``host`` (for example ``"claude"``), read the connection file that
        ``provena quickstart`` wrote for that host instead.
        """
        return cls(*_settings_from_env(environ, host), timeout=timeout)

    def _send(self, request: _Request) -> Any:
        try:
            response = self._http.request(request["method"], f"{self.base_url}{request['path']}", headers=self._headers(), params=request.get("params"), json=request.get("json"))
        except httpx.HTTPError as error:
            raise self._unreachable(error) from error
        return self._read(response)

    def recall(self, query: str | None = None, *, predicate: str | None = None, limit: int = 5) -> Recall:
        """Claims relevant to ``query`` (or the newest claims without one). Audited as a retrieval."""
        return cast(Recall, self._send(self._recall(query, predicate, limit)))

    def remember(self, text: str, subject: str, predicate: str, value: Mapping[str, Any]) -> Memory:
        """Store the source text and a candidate claim it supports, in one transaction."""
        return cast(Memory, self._send(self._remember(text, subject, predicate, value)))

    def record_event(self, text: str, source_kind: Literal["assistant_inference", "hypothesis"] = "assistant_inference") -> EventReceipt:
        """Store source text as a low-authority event without creating a claim."""
        return cast(EventReceipt, self._send(self._record_event(text, source_kind)))

    def capture_turn(self, role: Literal["user", "assistant"], text: str, session_ref: str | None = None) -> CapturedTurn:
        """Store one conversation turn and run fact extraction on it."""
        memory = self._send(self._capture(role, text, session_ref))
        memory["extraction"] = self._send({"method": "POST", "path": f"/events/{memory['event']['id']}/extract"})
        return cast(CapturedTurn, memory)

    def propose_claim(self, event_id: str | UUID, subject: str, predicate: str, value: Mapping[str, Any], *, valid_from: str | None = None, valid_to: str | None = None) -> ProposedClaim:
        """Create a candidate claim backed by an existing event in this scope."""
        return cast(ProposedClaim, self._send(self._propose(event_id, subject, predicate, value, valid_from, valid_to)))

    def explain(self, claim_id: str | UUID) -> Explanation:
        """A claim with its evidence, review history and retrievals."""
        return self._in_scope(cast(Explanation, self._send(self._explain(claim_id))))

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None) -> None:
        self.close()


class AsyncProvena(_Requests):
    """Asynchronous client bound to one scope. Same methods as :class:`Provena`, awaited."""

    def __init__(self, base_url: str, api_key: str, scope_id: str | UUID, *, timeout: float = 10.0, http: httpx.AsyncClient | None = None):
        self._setup(base_url, api_key, scope_id)
        self._owns_http = http is None
        self._http = http or httpx.AsyncClient(timeout=timeout)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None, *, host: str | None = None, timeout: float = 10.0) -> Self:
        return cls(*_settings_from_env(environ, host), timeout=timeout)

    async def _send(self, request: _Request) -> Any:
        try:
            response = await self._http.request(request["method"], f"{self.base_url}{request['path']}", headers=self._headers(), params=request.get("params"), json=request.get("json"))
        except httpx.HTTPError as error:
            raise self._unreachable(error) from error
        return self._read(response)

    async def recall(self, query: str | None = None, *, predicate: str | None = None, limit: int = 5) -> Recall:
        return cast(Recall, await self._send(self._recall(query, predicate, limit)))

    async def remember(self, text: str, subject: str, predicate: str, value: Mapping[str, Any]) -> Memory:
        return cast(Memory, await self._send(self._remember(text, subject, predicate, value)))

    async def record_event(self, text: str, source_kind: Literal["assistant_inference", "hypothesis"] = "assistant_inference") -> EventReceipt:
        return cast(EventReceipt, await self._send(self._record_event(text, source_kind)))

    async def capture_turn(self, role: Literal["user", "assistant"], text: str, session_ref: str | None = None) -> CapturedTurn:
        memory = await self._send(self._capture(role, text, session_ref))
        memory["extraction"] = await self._send({"method": "POST", "path": f"/events/{memory['event']['id']}/extract"})
        return cast(CapturedTurn, memory)

    async def propose_claim(self, event_id: str | UUID, subject: str, predicate: str, value: Mapping[str, Any], *, valid_from: str | None = None, valid_to: str | None = None) -> ProposedClaim:
        return cast(ProposedClaim, await self._send(self._propose(event_id, subject, predicate, value, valid_from, valid_to)))

    async def explain(self, claim_id: str | UUID) -> Explanation:
        return self._in_scope(cast(Explanation, await self._send(self._explain(claim_id))))

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None) -> None:
        await self.aclose()
