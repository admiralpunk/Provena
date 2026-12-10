# Terraform: AWS

`aws/` runs the API on ECS Fargate behind an HTTPS Application Load Balancer, with RDS PostgreSQL 17 (pgvector). It deploys into an existing VPC.

```hcl
module "provena" {
  source              = "github.com/admiralpunk/Provena//deploy/terraform/aws"
  vpc_id              = "vpc-..."
  private_subnet_ids  = ["subnet-...", "subnet-..."]  # two AZs, with NAT for image pulls
  public_subnet_ids   = ["subnet-...", "subnet-..."]
  certificate_arn     = "arn:aws:acm:..."
  allowed_cidr_blocks = ["203.0.113.0/24"]            # your agents and operators
}
```

After `terraform apply`, run the `migrate_command` output once. Run it again after each change to `image`. Then read `BOOTSTRAP_TOKEN` from the secret in `secret_arn` and create an organization.

What the module sets:

- **Database.** It is private, encrypted, Multi-AZ by default, and protected from deletion with a final snapshot, because Provena never hard-deletes memory. Backups are kept for 14 days.
- **Network.** Only the API tasks can reach the database. Only the load balancer can reach the tasks, and only `allowed_cidr_blocks` can reach the load balancer. HTTP redirects to HTTPS (TLS 1.2 or newer).
- **Credentials.** `DATABASE_URL` and `BOOTSTRAP_TOKEN` reach the tasks from Secrets Manager. The module generates the database password, so the password is also stored in Terraform state: keep state encrypted and access-controlled, for example in S3 with SSE-KMS.
- **Migrations.** They run as a separate one-off task, so replicas never race to migrate.

CI runs `terraform fmt -check`, `validate` and `terraform test`. The tests plan and simulate apply against mock providers, so they need no AWS account, and they assert the guarantees above. The module has not been applied to a real AWS account as part of CI.
