# Plans the module against mock providers: no AWS account or credentials needed.
#   terraform init -backend=false && terraform test

mock_provider "aws" {
  mock_data "aws_region" {
    defaults = { region = "us-east-1" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
  # Generated values are random strings; resources that validate ARNs need ARN-shaped ones.
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/provena-exec" }
  }
  mock_resource "aws_lb" {
    defaults = { arn = "arn:aws:elasticloadbalancing:us-east-1:123456789012:loadbalancer/app/provena/0123456789abcdef", dns_name = "provena.example.elb.amazonaws.com" }
  }
  mock_resource "aws_lb_target_group" {
    defaults = { arn = "arn:aws:elasticloadbalancing:us-east-1:123456789012:targetgroup/provena/0123456789abcdef" }
  }
  mock_resource "aws_secretsmanager_secret" {
    defaults = { arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:provena-api-AbCdEf" }
  }
  mock_resource "aws_ecs_task_definition" {
    defaults = { arn = "arn:aws:ecs:us-east-1:123456789012:task-definition/provena-api:1" }
  }
  mock_resource "aws_ecs_cluster" {
    defaults = { arn = "arn:aws:ecs:us-east-1:123456789012:cluster/provena" }
  }
}

mock_provider "random" {}

variables {
  vpc_id              = "vpc-0123456789abcdef0"
  private_subnet_ids  = ["subnet-0000000000000000a", "subnet-0000000000000000b"]
  public_subnet_ids   = ["subnet-0000000000000000c", "subnet-0000000000000000d"]
  certificate_arn     = "arn:aws:acm:us-east-1:123456789012:certificate/00000000-0000-0000-0000-000000000000"
  allowed_cidr_blocks = ["10.0.0.0/8"]
}

run "database_is_private_encrypted_and_protected" {
  command = plan

  assert {
    condition     = aws_db_instance.this.publicly_accessible == false
    error_message = "the database must not be publicly accessible"
  }
  assert {
    condition     = aws_db_instance.this.storage_encrypted && aws_db_instance.this.deletion_protection
    error_message = "the database must be encrypted and protected from deletion"
  }
  assert {
    condition     = aws_db_instance.this.engine == "postgres" && aws_db_instance.this.skip_final_snapshot == false
    error_message = "PostgreSQL with a final snapshot is required"
  }
}

run "api_is_https_only_and_migrates_separately" {
  # Mock providers simulate apply, so this creates nothing; it makes computed values known.
  command = apply

  assert {
    condition     = aws_lb_listener.https.protocol == "HTTPS" && aws_lb_listener.http_redirect.default_action[0].type == "redirect"
    error_message = "the API must be served over HTTPS, with HTTP redirected"
  }
  assert {
    condition     = jsondecode(aws_ecs_task_definition.api.container_definitions)[0].command[0] == "uvicorn"
    error_message = "API tasks must not run migrations"
  }
  assert {
    condition     = jsondecode(aws_ecs_task_definition.migrate.container_definitions)[0].command == ["alembic", "upgrade", "head"]
    error_message = "the migrate task must run alembic"
  }
  assert {
    condition     = length([for s in jsondecode(aws_ecs_task_definition.api.container_definitions)[0].secrets : s if s.name == "DATABASE_URL"]) == 1
    error_message = "DATABASE_URL must come from Secrets Manager, not plain environment"
  }
  assert {
    condition     = aws_ecs_service.api.network_configuration[0].assign_public_ip == false
    error_message = "API tasks must run without public IPs"
  }
}

run "rejects_a_single_subnet" {
  command = plan
  variables {
    private_subnet_ids = ["subnet-0000000000000000a"]
  }
  expect_failures = [var.private_subnet_ids]
}
