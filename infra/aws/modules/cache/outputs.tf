output "replication_group_id" {
  description = "Replication group ID that infra/scripts/set-redis-auth-token.sh modifies."
  value       = aws_elasticache_replication_group.this.id
}

output "primary_endpoint" {
  description = "Primary endpoint host name."
  value       = aws_elasticache_replication_group.this.primary_endpoint_address
}

output "port" {
  description = "Port of the cache endpoint."
  value       = var.port
}

output "url" {
  description = "REDIS_URL value without credentials; the AUTH token reaches the application as REDIS_AUTH_TOKEN."
  value       = "rediss://${aws_elasticache_replication_group.this.primary_endpoint_address}:${var.port}/0"
}

output "security_group_id" {
  description = "Security group of the cache."
  value       = aws_security_group.cache.id
}

output "member_cluster_ids" {
  description = "Cache cluster IDs of the nodes, the CacheClusterId dimension of AWS/ElastiCache metrics."
  value       = local.member_cluster_ids
}
