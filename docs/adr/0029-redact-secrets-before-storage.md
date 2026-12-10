# ADR 0029: Redact secrets and personal data before memory is stored

- Status: Accepted (approved by the maintainer on 2026-12-09)
- Date: 2026-12-09
- Amends: AGENTS.md "Preserve original evidence" and ADR 0002 (immutable events)
- Preserves: append-only events and evidence, claim immutability, the evidence requirement, tenant isolation

## Context

Capture hooks store every user and assistant turn. Developers paste API keys, connection strings and private keys into chat, and memory then holds them indefinitely, because evidence is append-only and Provena never hard-deletes it. An append-only store is the worst place for a credential: it cannot be cleaned up afterwards.

## Decision

1. Before an event or claim is written, the server replaces detected secrets and personal data with `[REDACTED:<kind>]`. This covers the event payload (every string, keys included), `actor_ref`, and the claim's subject, predicate and value. It runs in the shared write path, so the REST API, MCP tools and capture hooks are all covered.
2. Retrieval queries are redacted before they are searched or written to the retrieval audit.
3. Events and claims record what was removed in a `redactions` column: kinds and counts only, never values.
4. `REDACTION` is `secrets_and_pii` (default), `secrets` (keeps email addresses and card numbers) or `off`.
5. Detectors are specific token formats (AWS, GitHub, GitLab, OpenAI, Anthropic, Slack, Stripe, Google, npm, Hugging Face, JWT, private-key blocks), credentials in URLs, `password=`-style assignments, email addresses, and Luhn-valid card numbers. They favour precision over recall, so hashes, UUIDs and placeholders such as `${OPENAI_API_KEY}` are left alone.

## The amended invariant

Evidence remains append-only and is never edited after it is written. It is no longer guaranteed to be verbatim: the stored text is the original with detected secrets replaced, and the `redactions` column says so. Rows written before this ADR are not rewritten.

## Consequences

- A leaked database or backup no longer exposes credentials that were caught.
- Memory loses those values. An agent cannot recall a key, which is intended.
- Detection is pattern-based. A secret with no recognizable shape (a random password in prose) is not caught. `tests/test_redaction.py` holds the 60-case detector set (45 positive, 15 negative), written by the maintainers alongside the detectors, so it is a regression suite rather than an independent benchmark.
- Earlier rows may still contain secrets. Removing them would need a separate, audited procedure, which this ADR does not add.
