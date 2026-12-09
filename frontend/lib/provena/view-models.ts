import type { OperatorClaim } from "./types";

export function retrievalMethod(method: string) {
  switch (method) {
    case "exact":
      return { label: "Exact", tone: "active", description: "Matches the requested scope and filters." } as const;
    case "semantic":
      return { label: "Semantic", tone: "verified", description: "Searches using embeddings." } as const;
    case "hybrid":
      return { label: "Hybrid", tone: "ephemeral", description: "Keyword and embedding rankings fused by reciprocal rank." } as const;
    case "fulltext":
      return {
        label: "Keyword fallback",
        tone: "candidate",
        description: "Keyword search used because embedding models were not configured or not ready.",
      } as const;
    default:
      return { label: method, tone: "neutral", description: "Recorded retrieval method." } as const;
  }
}

export type ClaimRow = {
  id: string;
  title: string;
  subject: string;
  predicate: string;
  value: string;
  status: OperatorClaim["status"];
  authority: "Low" | "Medium" | "High" | "Ephemeral" | "Unavailable";
  confidence: number | null;
  relevance?: number | null;
  note?: string;
};

export function claimRow(claim: OperatorClaim): ClaimRow {
  const conflict = claim.relationships.find((relationship) => relationship.kind === "related_to" || relationship.kind === "contradicts");
  return {
    id: claim.id,
    title: `${claim.subject}.${claim.predicate}`,
    subject: claim.subject,
    predicate: claim.predicate,
    value: JSON.stringify(claim.value),
    status: claim.status,
    authority: claim.authority ? `${claim.authority[0].toUpperCase()}${claim.authority.slice(1)}` as ClaimRow["authority"] : "Unavailable",
    confidence: claim.confidence === null ? null : Math.round(claim.confidence * 100),
    relevance: null,
    note: conflict ? "Conflict recorded" : undefined,
  };
}

export function payloadText(payload: Record<string, unknown>) {
  const value = payload.text;
  return typeof value === "string" ? value : JSON.stringify(payload);
}

export function formatDate(value: string | null | undefined) {
  if (!value) return "Unavailable";
  return new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "medium", timeZone: "UTC" }).format(new Date(value));
}
