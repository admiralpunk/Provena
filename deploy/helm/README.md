# Helm chart

`provena/` deploys the API to Kubernetes. Bring your own PostgreSQL 15 or newer with the pgvector extension available (for example Amazon RDS or Cloud SQL).

```bash
kubectl create secret generic provena \
  --from-literal=DATABASE_URL='postgresql+psycopg://provena:...@db-host:5432/provena' \
  --from-literal=BOOTSTRAP_TOKEN="$(openssl rand -hex 24)"
helm install provena deploy/helm/provena --set secret.existingSecret=provena
```

- **Migrations.** `alembic upgrade head` runs once per install or upgrade in a pre-install/pre-upgrade hook Job, not in each replica. Building the HNSW indexes on a large existing table takes minutes; `migrations.activeDeadlineSeconds` allows 30 minutes.
- **Security.** Pods run as non-root UID 10001 with a read-only root filesystem, no capabilities and the default seccomp profile. The Service is ClusterIP. If you enable the Ingress, use TLS and restrict who can reach it.
- **Settings.** `config` sets plain environment variables (`MEMORY_PROVIDER`, `RETRIEVAL_MODE`, `REDACTION`). `extraEnv` adds others, including `secretKeyRef` entries. `otel.endpoint` turns on traces and metrics ([ADR 0030](../../docs/adr/0030-optional-opentelemetry.md)).

CI lints and renders the chart. It has not yet been installed on a live cluster as part of CI.
