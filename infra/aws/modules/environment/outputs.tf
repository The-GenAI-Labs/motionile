output "elastic_ip" {
  description = "Elastic IP that api and mcp point to."
  value       = module.compute.elastic_ip
}

output "instance_id" {
  description = "Application instance; connect with aws ssm start-session --target <id>."
  value       = module.compute.instance_id
}

output "security_group_id" {
  description = "Security group the deploy workflow opens port 22 on."
  value       = module.compute.security_group_id
}

output "ecr_repository_urls" {
  description = "ECR repository URLs keyed by image name."
  value       = module.registry.repository_urls
}

output "ecr_repository_arns" {
  description = "ECR repository ARNs keyed by image name; production uses staging's for promotion."
  value       = module.registry.repository_arns
}

output "ecr_registry" {
  description = "ECR registry host."
  value       = module.registry.registry
}

output "deploy_role_arn" {
  description = "Role GitHub Actions assumes for this environment."
  value       = module.iam_github.deploy_role_arn
}

output "oidc_provider_arn" {
  description = "GitHub OIDC provider ARN."
  value       = module.iam_github.oidc_provider_arn
}

output "media_bucket_name" {
  description = "Private media bucket."
  value       = module.storage.media_bucket_name
}

output "backup_bucket_name" {
  description = "Backup bucket."
  value       = module.storage.backup_bucket_name
}

output "cloudfront_distribution_id" {
  description = "CloudFront distribution ID, null until enable_cdn is true."
  value       = module.cdn.distribution_id
}

output "cloudfront_domain_name" {
  description = "CloudFront domain the cdn record points to, null until enable_cdn is true."
  value       = module.cdn.distribution_domain_name
}

output "cloudfront_key_group_id" {
  description = "Trusted key group for signed cookies and URLs."
  value       = module.cdn.key_group_id
}

output "cloudfront_public_key_id" {
  description = "Public key ID sent as CloudFront-Key-Pair-Id."
  value       = module.cdn.public_key_id
}

output "ses_configuration_set" {
  description = "SES configuration set."
  value       = module.email.configuration_set_name
}

output "ses_feedback_topic_arn" {
  description = "SNS topic for bounces and complaints."
  value       = module.email.feedback_topic_arn
}

output "dashboard_name" {
  description = "CloudWatch dashboard of the environment."
  value       = module.observability.dashboard_name
}

output "budget_name" {
  description = "Monthly AWS cost budget of the environment."
  value       = module.observability.budget_name
}

output "alert_topic_arn" {
  description = "SNS topic every alarm notifies."
  value       = module.observability.alert_topic_arn
}

output "log_group_name" {
  description = "CloudWatch log group of the environment."
  value       = module.observability.log_group_name
}

output "parameter_path" {
  description = "SSM namespace of the environment configuration."
  value       = module.secrets.path
}

output "owner_parameter_names" {
  description = "SecureString parameters to upload with infra/scripts/put-parameters.sh."
  value       = module.secrets.owner_parameter_names
}

output "dns_validation_records" {
  description = "Records needed before enable_cdn can be true and before SES can send: certificate validation, DKIM, MAIL FROM and DMARC."
  value       = local.validation_records
}

output "dns_records" {
  description = "Every record the environment needs at the DNS provider."
  value       = local.dns_records
}

output "database_endpoint" {
  description = "RDS endpoint when enable_rds is true."
  value       = var.enable_rds ? module.database[0].endpoint : null
}

output "database_master_secret_arn" {
  description = "Secrets Manager secret holding the RDS master password when enable_rds is true."
  value       = var.enable_rds ? module.database[0].master_user_secret_arn : null
}

output "github_environment_variables" {
  description = "Values for the GitHub environment variables, see docs/runbooks/github-setup.md."
  value = {
    AWS_REGION              = data.aws_region.current.region
    AWS_DEPLOY_ROLE_ARN     = module.iam_github.deploy_role_arn
    ECR_REGISTRY            = module.registry.registry
    EC2_SECURITY_GROUP_ID   = module.compute.security_group_id
    DEPLOY_HOST             = module.compute.elastic_ip
    API_URL                 = "https://${local.api_domain}"
    MCP_URL                 = "https://${local.mcp_domain}"
    WEB_URL                 = var.web_origin
    IMAGE_REPOSITORY_API    = module.registry.repository_urls["motionile-api"]
    IMAGE_REPOSITORY_WORKER = module.registry.repository_urls["motionile-worker"]
    RENDER_ECS_CLUSTER      = var.render_on_ecs ? module.render_cluster[0].cluster_name : ""
    RENDER_ECS_SERVICE      = var.render_on_ecs ? module.render_cluster[0].service_name : ""
    RENDER_TASK_FAMILY      = var.render_on_ecs ? module.render_cluster[0].task_family : ""
  }
}

output "load_balancer_dns_name" {
  description = "DNS name of the API and MCP load balancer that api and mcp point to, null while edge_load_balancer is false."
  value       = module.edge.dns_name
}

output "cache_replication_group_id" {
  description = "ElastiCache replication group that infra/scripts/set-redis-auth-token.sh sets the AUTH token on, null while managed_redis is false."
  value       = var.managed_redis ? module.cache[0].replication_group_id : null
}

output "cache_primary_endpoint" {
  description = "ElastiCache primary endpoint, null while managed_redis is false."
  value       = var.managed_redis ? module.cache[0].primary_endpoint : null
}

output "render_cluster_name" {
  description = "ECS cluster of worker-render, null while render_on_ecs is false."
  value       = var.render_on_ecs ? module.render_cluster[0].cluster_name : null
}

output "render_service_name" {
  description = "ECS service of worker-render, null while render_on_ecs is false."
  value       = var.render_on_ecs ? module.render_cluster[0].service_name : null
}

output "render_autoscaling_group_name" {
  description = "Auto Scaling group of the render hosts, null while render_on_ecs is false."
  value       = var.render_on_ecs ? module.render_cluster[0].autoscaling_group_name : null
}

output "nat_public_ip" {
  description = "Public IP the render tasks reach providers from, to allowlist at the database provider; null while render_on_ecs is false."
  value       = module.network.nat_public_ip
}

output "dns_query_log_group_name" {
  description = "CloudWatch log group of the VPC's DNS queries, null while render_on_ecs is false."
  value       = module.network.dns_query_log_group_name
}

output "load_balancer_log_bucket_name" {
  description = "Private bucket of the load balancer access logs."
  value       = module.storage.load_balancer_log_bucket_name
}

output "release_pipeline" {
  description = "Release pipeline, its CodeBuild project, roles, SBOM bucket, log group and SSH rule sweeper, null while codebuild_pipeline is false."
  value = var.codebuild_pipeline ? {
    pipeline_name         = module.pipeline[0].pipeline_name
    project_name          = module.pipeline[0].project_name
    role_arn              = module.pipeline[0].role_arn
    pipeline_role_arn     = module.pipeline[0].pipeline_role_arn
    artifact_bucket_name  = module.pipeline[0].artifact_bucket_name
    trust_record_path     = module.pipeline[0].trust_record_path
    log_group_name        = module.pipeline[0].log_group_name
    sweeper_function_name = module.pipeline[0].sweeper_function_name
    smoke_project_name    = module.pipeline[0].smoke_project_name
    build_variables       = module.pipeline[0].build_variables
  } : null
}
