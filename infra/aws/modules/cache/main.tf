locals {
  default_versions = {
    valkey = "8.2"
    redis  = "7.1"
  }
  parameter_families = {
    valkey = "valkey8"
    redis  = "redis7"
  }
  engine_version     = coalesce(var.engine_version, local.default_versions[var.engine])
  replication_group  = "${var.name}-cache"
  failover           = var.node_count > 1
  member_cluster_ids = [for index in range(var.node_count) : format("%s-%03d", local.replication_group, index + 1)]
}

resource "aws_elasticache_subnet_group" "this" {
  name        = "${var.name}-cache"
  description = "Private subnets for the ${var.name} cache"
  subnet_ids  = var.subnet_ids
}

resource "aws_security_group" "cache" {
  name        = "${var.name}-cache"
  description = "TLS Redis protocol from the ${var.name} application hosts and render tasks only"
  vpc_id      = var.vpc_id

  tags = {
    Name = "${var.name}-cache"
  }
}

resource "aws_vpc_security_group_ingress_rule" "clients" {
  for_each = var.client_security_group_ids

  security_group_id            = aws_security_group.cache.id
  description                  = "Cache clients: ${each.key}"
  ip_protocol                  = "tcp"
  from_port                    = var.port
  to_port                      = var.port
  referenced_security_group_id = each.value
}

resource "aws_elasticache_parameter_group" "this" {
  name        = "${var.name}-${local.parameter_families[var.engine]}"
  family      = local.parameter_families[var.engine]
  description = "Motionile: never evict, because revocations and rate-limit windows live here"

  parameter {
    name  = "maxmemory-policy"
    value = "noeviction"
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_elasticache_replication_group" "this" {
  replication_group_id       = local.replication_group
  description                = "Motionile ${var.name} rate limits, revocations, locks and caches"
  engine                     = var.engine
  engine_version             = local.engine_version
  node_type                  = var.node_type
  num_cache_clusters         = var.node_count
  port                       = var.port
  parameter_group_name       = aws_elasticache_parameter_group.this.name
  subnet_group_name          = aws_elasticache_subnet_group.this.name
  security_group_ids         = [aws_security_group.cache.id]
  automatic_failover_enabled = local.failover
  multi_az_enabled           = local.failover
  at_rest_encryption_enabled = true
  transit_encryption_enabled = true
  transit_encryption_mode    = "required"
  snapshot_retention_limit   = var.snapshot_retention_days
  snapshot_window            = var.snapshot_window_utc
  maintenance_window         = var.maintenance_window_utc
  auto_minor_version_upgrade = true
  apply_immediately          = false

  lifecycle {
    ignore_changes = [auth_token, auth_token_update_strategy]
  }
}

check "auth_token_enabled_after_cut_over" {
  data "aws_elasticache_replication_group" "current" {
    replication_group_id = local.replication_group
  }

  assert {
    condition     = !var.auth_token_expected || data.aws_elasticache_replication_group.current.auth_token_enabled
    error_message = "Every process uses ${local.replication_group}, but it does not require an AUTH token yet: run infra/scripts/set-redis-auth-token.sh with rotate and then set (docs/runbooks/scale-out.md, Managed Redis)."
  }
}
