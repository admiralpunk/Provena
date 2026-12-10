variable "name" {
  description = "Prefix for every resource name."
  type        = string
  default     = "provena"
}

variable "vpc_id" {
  description = "VPC to deploy into."
  type        = string
}

variable "private_subnet_ids" {
  description = "At least two private subnets in different availability zones, for the database and the API tasks. They need outbound access (NAT) to pull the image."
  type        = list(string)
  validation {
    condition     = length(var.private_subnet_ids) >= 2
    error_message = "RDS needs subnets in at least two availability zones."
  }
}

variable "public_subnet_ids" {
  description = "Subnets for the load balancer."
  type        = list(string)
}

variable "certificate_arn" {
  description = "ACM certificate for the HTTPS listener. Memory is sensitive, so the module serves HTTPS only and redirects HTTP."
  type        = string
}

variable "allowed_cidr_blocks" {
  description = "Who may reach the load balancer. Keep this narrow: agents and operators, not the internet."
  type        = list(string)
}

variable "image" {
  description = "Provena server image."
  type        = string
  default     = "ghcr.io/admiralpunk/provena-server:0.1.19"
}

variable "desired_count" {
  type    = number
  default = 2
}

variable "task_cpu" {
  type    = number
  default = 512
}

variable "task_memory" {
  type    = number
  default = 1024
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.medium"
}

variable "db_allocated_storage" {
  type    = number
  default = 50
}

variable "db_multi_az" {
  type    = bool
  default = true
}

variable "db_deletion_protection" {
  description = "Provena never hard-deletes memory; keep the database from being deleted by accident too."
  type        = bool
  default     = true
}

variable "environment" {
  description = "Extra plain environment variables for the API, for example RETRIEVAL_MODE or OTEL_EXPORTER_OTLP_ENDPOINT."
  type        = map(string)
  default     = {}
}

variable "tags" {
  type    = map(string)
  default = {}
}
