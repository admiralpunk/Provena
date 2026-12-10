# ADR 0032: Bounded possible-conflict links per new claim

- Status: Accepted
- Date: 2026-12-10
- Amends: ADR 0008 (conflict review)
- Preserves: append-only relationships and actions; human review of every case; nothing hidden from operators

## Context

ADR 0008 links every new claim to *every* existing claim in the scope that has the same subject and predicate, a different value and overlapping validity. The work per insert therefore grows with the number of such claims, and the total rows grow quadratically. For each match the database stored a `related_to` relationship and a `possible_conflict` action, and Python loaded every peer claim to compare them.

The LongMemEval benchmark exposed this. It stores verbatim conversation turns as "user said …" claims, and after 154,000 claims the database held 20 million relationships and 20 million actions (14 GB). Each question's ingest went from 46 s to 355 s. Real extracted memory rarely repeats one subject and predicate that often, but a long-lived fact that changes often, such as a project's status or a dependency version, would hit the same curve, slowly.

## Decision

1. A new claim gets `related_to` possible-conflict links to at most the **5 most recent** overlapping claims with a different value, by recording time. Duplicate notices (same value) are capped the same way.
2. Every conflicting claim stays reachable for review. Each older claim was itself linked to its own recent predecessors when it was stored, so the cases form a chain through all of them. The newest disagreements, the ones a reviewer most needs, are always linked directly.
3. Nothing is dropped silently:
   - When older conflicting claims are not linked, an append-only `possible_conflict` action on the new claim records how many.
   - The create response gains `possible_conflicts_total` and `duplicates_total` alongside the capped `possible_conflicts` and `duplicate_of` lists.
4. The match runs in SQL (the existing `ix_claim_lookup` index, a validity-overlap condition and JSONB equality) instead of loading every peer into Python. A randomized test checks that the SQL condition gives the same answer as the original `overlap()` function.

## Consequences

- Insert cost no longer grows with repetition. Inserting 1,000 claims that share one subject and predicate: the average cost per insert stayed at 37–46 ms, against 73 ms after 100 inserts and 229 ms after 1,000 without the cap.
- A reviewer working through a long run of disagreeing values sees them as a chain of cases rather than as one claim linked to hundreds. Each case still compares two concrete claims, and resolutions stay per-case and append-only, as in ADR 0008.
- Existing relationships are unchanged. The cap applies only to claims created after this change.
- The limit is a constant (`CONFLICT_LINK_LIMIT`). Making it configurable can wait for a deployment that needs it.
