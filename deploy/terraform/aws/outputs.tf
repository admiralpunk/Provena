output "url" {
  description = "HTTPS endpoint of the API (point a DNS name covered by the certificate at it)."
  value       = "https://${aws_lb.this.dns_name}"
}

output "secret_arn" {
  description = "Secrets Manager secret holding DATABASE_URL and BOOTSTRAP_TOKEN."
  value       = aws_secretsmanager_secret.app.arn
}

output "migrate_command" {
  description = "Run before the first deploy and after each upgrade of var.image."
  value = join(" ", [
    "aws ecs run-task --cluster ${aws_ecs_cluster.this.name}",
    "--task-definition ${aws_ecs_task_definition.migrate.family}",
    "--launch-type FARGATE",
    "--network-configuration 'awsvpcConfiguration={subnets=[${join(",", var.private_subnet_ids)}],securityGroups=[${aws_security_group.api.id}],assignPublicIp=DISABLED}'",
  ])
}

output "database_endpoint" {
  value = aws_db_instance.this.endpoint
}
