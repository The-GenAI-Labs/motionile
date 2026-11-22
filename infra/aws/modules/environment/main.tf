data "aws_caller_identity" "current" {}

data "aws_region" "current" {}

data "aws_partition" "current" {}

locals {
  name          = "${var.project}-${var.environment}"
  bucket_prefix = "${local.name}-${data.aws_caller_identity.current.account_id}"
  api_domain    = "api.${var.domain}"
  mcp_domain    = "mcp.${var.domain}"
  cdn_domain    = "cdn.${var.domain}"
  web_host      = trimprefix(var.web_origin, "https://")
  cors_origins  = distinct(concat([var.web_origin], var.additional_cors_origins))
  catalog       = csvdecode(file(var.parameter_catalog_path))
  systemd_units = { for file_name in fileset(var.systemd_unit_directory, "*.{service,timer}") : file_name => file("${var.systemd_unit_directory}/${file_name}") }
  region        = data.aws_region.current.region
  account_id    = data.aws_caller_identity.current.account_id
  partition     = data.aws_partition.current.partition

  conditional_infra_parameter_names = ["CLOUDFRONT_KEY_PAIR_ID", "REDIS_URL", "REDIS_REQUIRE_TLS", "RENDER_ON_ECS", "PROXY_CADDYFILE", "DATABASE_CA_CERT_PATH"]
  rds_ca_bundle_path                = "/etc/motionile/certs/rds-global-bundle.pem"
  known_environments                = ["staging", "production"]
  denied_parameter_paths = concat(
    ["/${var.project}-deploy"],
    [for environment in setsubtract(local.known_environments, [var.environment]) : "/${var.project}/${environment}"],
  )
  database_statement_cache_size = coalesce(var.database_statement_cache_size, var.enable_rds ? 100 : 0)
  render_release_version        = var.render_image_tag == null ? null : "sha-${substr(var.render_image_tag, 0, 12)}"

  cache_clients = merge(
    { app-instance = module.compute.security_group_id },
    var.render_on_ecs ? { render-tasks = module.render_cluster[0].task_security_group_id } : {},
  )

  infra_parameters = merge(
    {
      APP_ENV                       = var.environment
      PROVIDERS_MODE                = "live"
      LOG_LEVEL                     = var.log_level
      AWS_REGION                    = data.aws_region.current.region
      API_DOMAIN                    = local.api_domain
      MCP_DOMAIN                    = local.mcp_domain
      CDN_DOMAIN                    = local.cdn_domain
      MEDIA_DELIVERY_MODE           = var.enable_cdn ? "cloudfront" : "presigned"
      ACME_EMAIL                    = var.acme_email
      CORS_ALLOWED_ORIGINS          = join(",", local.cors_origins)
      TURNSTILE_EXPECTED_HOSTNAMES  = local.web_host
      STORAGE_BUCKET                = module.storage.media_bucket_name
      STORAGE_REGION                = data.aws_region.current.region
      STORAGE_FORCE_PATH_STYLE      = "false"
      BACKUP_BUCKET                 = module.storage.backup_bucket_name
      IMAGE_REPOSITORY_API          = module.registry.repository_urls["motionile-api"]
      IMAGE_REPOSITORY_WORKER       = module.registry.repository_urls["motionile-worker"]
      ECR_REGISTRY                  = module.registry.registry
      CLOUDWATCH_LOG_GROUP          = module.observability.log_group_name
      SES_CONFIGURATION_SET         = module.email.configuration_set_name
      SES_NOTIFICATIONS_TOPIC_ARN   = module.email.feedback_topic_arn
      METRICS_EMF_ENABLED           = "true"
      MCP_RESOURCE_URL              = "https://${local.mcp_domain}/mcp"
      EMAIL_FROM_DOMAIN             = var.domain
      DATABASE_STATEMENT_CACHE_SIZE = tostring(local.database_statement_cache_size)
      PROVENANCE_SIGNER             = "kms"
      PROVENANCE_KMS_KEY_ARN        = module.signing.key_arn
    },
    var.enable_cdn ? { CLOUDFRONT_KEY_PAIR_ID = module.cdn.public_key_id } : {},
    var.enable_rds ? { DATABASE_CA_CERT_PATH = local.rds_ca_bundle_path } : {},
    var.managed_redis && var.redis_cut_over ? { REDIS_URL = module.cache[0].url, REDIS_REQUIRE_TLS = "true" } : {},
    var.render_on_ecs ? { RENDER_ON_ECS = "true" } : {},
    var.edge_load_balancer ? { PROXY_CADDYFILE = "Caddyfile.edge" } : {},
  )

  render_infra_environment = [
    "APP_ENV",
    "PROVIDERS_MODE",
    "LOG_LEVEL",
    "AWS_REGION",
    "DATABASE_STATEMENT_CACHE_SIZE",
    "DATABASE_CA_CERT_PATH",
    "STORAGE_BUCKET",
    "STORAGE_REGION",
    "STORAGE_FORCE_PATH_STYLE",
    "MEDIA_DELIVERY_MODE",
    "CDN_DOMAIN",
    "METRICS_EMF_ENABLED",
    "PROVENANCE_SIGNER",
    "PROVENANCE_KMS_KEY_ARN",
    "REDIS_URL",
    "REDIS_REQUIRE_TLS",
  ]
  render_environment = merge(
    { for name in local.render_infra_environment : name => local.infra_parameters[name] if contains(keys(local.infra_parameters), name) },
    {
      AWS_DEFAULT_REGION      = local.region
      STORAGE_ENDPOINT_URL    = ""
      RENDER_GOLDEN_DIRECTORY = "/app/golden"
      PROVENANCE_ENABLED      = "true"
    },
  )
  render_required_secrets = ["DATABASE_URL", "DATABASE_DIRECT_URL", "ENCRYPTION_KEYS", "REDIS_AUTH_TOKEN", "ELEVENLABS_API_KEY", "PROVENANCE_CERT_CHAIN_PEM"]
  render_secret_parameters = {
    for name in distinct(concat(local.render_required_secrets, var.render_optional_parameter_names)) : name => name
  }

  host_records = var.edge_load_balancer ? {
    api = { name = local.api_domain, type = "CNAME", value = module.edge.dns_name }
    mcp = { name = local.mcp_domain, type = "CNAME", value = module.edge.dns_name }
    } : {
    api = { name = local.api_domain, type = "A", value = module.compute.elastic_ip }
    mcp = { name = local.mcp_domain, type = "A", value = module.compute.elastic_ip }
  }
  cdn_records = var.enable_cdn ? {
    cdn = { name = local.cdn_domain, type = "CNAME", value = module.cdn.distribution_domain_name }
  } : {}
  validation_records = merge(module.cdn.certificate_validation_records, module.edge.certificate_validation_records, module.email.dns_records)
  dns_records        = merge(local.host_records, local.cdn_records, local.validation_records)

  pipeline_read_parameter_names = ["DATABASE_MIGRATION_URL", "HF_TOKEN", "DEPLOY_SSH_PRIVATE_KEY", "DEPLOY_SSH_KNOWN_HOSTS"]
  release_variables = merge(
    {
      TARGET_ENVIRONMENT      = var.environment
      AWS_REGION              = local.region
      ECR_REGISTRY            = module.registry.registry
      SECURITY_GROUP_ID       = module.compute.security_group_id
      INSTANCE_ID             = module.compute.instance_id
      DEPLOY_HOST             = module.compute.elastic_ip
      API_URL                 = "https://${local.api_domain}"
      MCP_URL                 = "https://${local.mcp_domain}"
      WEB_URL                 = var.web_origin
      IMAGE_REPOSITORY_WORKER = module.registry.repository_urls["motionile-worker"]
    },
    var.render_on_ecs ? {
      RENDER_ECS_CLUSTER = module.render_cluster[0].cluster_name
      RENDER_ECS_SERVICE = module.render_cluster[0].service_name
      RENDER_TASK_FAMILY = module.render_cluster[0].task_family
    } : {},
  )
}

module "network" {
  source = "../network"

  name                        = local.name
  vpc_cidr                    = var.vpc_cidr
  nat_gateway_enabled         = var.render_on_ecs
  interface_endpoints_enabled = var.private_endpoints
  dns_query_logging_enabled   = var.render_on_ecs
}

module "registry" {
  source = "../registry"

  environment = var.environment
}

module "storage" {
  source = "../storage"

  name                        = local.bucket_prefix
  web_origin                  = var.web_origin
  backup_retention_days       = var.backup_retention_days
  enable_cloudfront_reads     = var.enable_cdn
  cloudfront_distribution_arn = module.cdn.distribution_arn
  legal_hold_custodian_arns   = var.legal_hold_custodian_arns
}

module "signing" {
  source = "../signing"

  name = local.name
}

module "observability" {
  source = "../observability"

  name                      = local.name
  environment               = var.environment
  alert_email               = var.alert_email
  log_retention_days        = var.log_retention_days
  instance_id               = module.compute.instance_id
  runbook_base_url          = var.runbook_base_url
  monthly_budget_usd        = var.monthly_budget_usd
  budget_email              = coalesce(var.budget_email, var.alert_email)
  llm_daily_spend_alarm_usd = var.llm_daily_spend_alarm_usd

  render_scaling_enabled      = var.render_on_ecs
  render_scale_out_policy_arn = var.render_on_ecs ? module.render_cluster[0].scale_out_policy_arn : null
  render_scale_in_policy_arn  = var.render_on_ecs ? module.render_cluster[0].scale_in_policy_arn : null

  edge_alarms_enabled            = var.edge_load_balancer
  edge_load_balancer_arn_suffix  = module.edge.arn_suffix
  edge_target_group_arn_suffixes = module.edge.target_group_arn_suffixes

  cache_alarms_enabled = var.managed_redis
  cache_cluster_ids    = var.managed_redis ? module.cache[0].member_cluster_ids : []
}

module "email" {
  source = "../email"

  name                     = local.name
  domain                   = var.domain
  kms_key_arn              = module.observability.kms_key_arn
  feedback_webhook_url     = "https://${local.api_domain}/v1/webhooks/ses"
  feedback_webhook_enabled = var.ses_feedback_webhook_enabled
}

module "secrets" {
  source = "../secrets"

  project           = var.project
  environment       = var.environment
  parameter_catalog = local.catalog
}

module "compute" {
  source = "../compute"

  name                            = local.name
  environment                     = var.environment
  vpc_id                          = module.network.vpc_id
  subnet_id                       = module.network.public_subnet_ids[0]
  instance_type                   = var.instance_type
  root_volume_size_gb             = var.root_volume_size_gb
  data_volume_size_gb             = var.data_volume_size_gb
  snapshot_retention_days         = var.snapshot_retention_days
  ci_ssh_public_key               = var.ci_ssh_public_key
  ecr_repository_arns             = values(module.registry.repository_arns)
  media_bucket_arn                = module.storage.media_bucket_arn
  signing_key_arn                 = module.signing.key_arn
  backup_bucket_arn               = module.storage.backup_bucket_arn
  ses_identity_arn                = module.email.identity_arn
  ses_configuration_set_arn       = module.email.configuration_set_arn
  log_group_arn                   = module.observability.log_group_arn
  parameter_path                  = module.secrets.path
  denied_parameter_paths          = local.denied_parameter_paths
  cloudwatch_agent_parameter_name = module.observability.agent_config_parameter_name
  alert_topic_arn                 = module.observability.alert_topic_arn
  alarm_runbook_url               = "${var.runbook_base_url}/alarms.md#instance-recovery"
  systemd_units                   = local.systemd_units
  content_signing_enabled         = !var.render_on_ecs
  public_web_ingress              = !var.edge_load_balancer
}

moved {
  from = module.waf[0]
  to   = module.waf
}

module "waf" {
  source = "../waf"

  providers = {
    aws           = aws
    aws.us_east_1 = aws.us_east_1
  }

  name                              = local.name
  web_origin                        = var.web_origin
  cdn_enabled                       = var.enable_cdn
  rate_limit_per_5_minutes          = var.waf_rate_limit_per_5_minutes
  regional_enabled                  = var.edge_load_balancer
  regional_rate_limit_per_5_minutes = var.edge_rate_limit_per_5_minutes
  regional_rate_limit_exempt_cidrs  = var.edge_rate_limit_exempt_cidrs
}

module "cdn" {
  source = "../cdn"

  providers = {
    aws           = aws
    aws.us_east_1 = aws.us_east_1
  }

  name                              = local.name
  domain_name                       = local.cdn_domain
  web_origin                        = var.web_origin
  enabled                           = var.enable_cdn
  media_bucket_regional_domain_name = module.storage.media_bucket_regional_domain_name
  log_bucket_arn                    = module.storage.backup_bucket_arn
  public_keys                       = var.cloudfront_public_keys
  active_public_key                 = var.cloudfront_active_key
  web_acl_arn                       = module.waf.web_acl_arn
}

module "iam_github" {
  source = "../iam-github"

  name                  = local.name
  environment           = var.environment
  github_repository     = var.github_repository
  create_oidc_provider  = var.create_oidc_provider
  oidc_provider_arn     = var.oidc_provider_arn
  push_repository_arns  = values(module.registry.repository_arns)
  pull_repository_arns  = var.promotion_source_repository_arns
  security_group_arn    = module.compute.security_group_arn
  deploy_parameter_arns = [module.secrets.deploy_parameter_arns_by_name["DATABASE_MIGRATION_URL"]]
  deploy_parameter_key  = module.deploy_parameter_key.key_arn

  render_deploy_enabled              = var.render_on_ecs
  render_task_definition_arn_pattern = var.render_on_ecs ? "arn:${local.partition}:ecs:${local.region}:${local.account_id}:task-definition/${module.render_cluster[0].task_family}:*" : null
  render_service_arn                 = var.render_on_ecs ? module.render_cluster[0].service_arn : null
  render_pass_role_arns              = var.render_on_ecs ? [module.render_cluster[0].task_role_arn, module.render_cluster[0].execution_role_arn] : []
}

module "deploy_parameter_key" {
  source = "../deploy-parameter-key"

  name                       = local.name
  deploy_role_arn            = module.iam_github.deploy_role_arn
  parameter_arns             = module.secrets.deploy_parameter_arns
  deploy_role_parameter_arns = [module.secrets.deploy_parameter_arns_by_name["DATABASE_MIGRATION_URL"]]

  pipeline_role_arn               = var.codebuild_pipeline ? module.pipeline[0].role_arn : null
  pipeline_decrypt_parameter_arns = var.codebuild_pipeline ? [for name in local.pipeline_read_parameter_names : module.secrets.deploy_parameter_arns_by_name[name]] : []
  pipeline_encrypt_parameter_arns = var.codebuild_pipeline ? [module.secrets.deploy_parameter_arns_by_name["DEPLOY_SSH_KNOWN_HOSTS"]] : []
}

module "pipeline" {
  source = "../pipeline"
  count  = var.codebuild_pipeline ? 1 : 0

  name                           = local.name
  environment                    = var.environment
  repository_url                 = "https://github.com/${var.github_repository}.git"
  source_branch                  = var.pipeline_source_branch
  build_on_push                  = var.pipeline_build_on_push
  codeconnections_connection_arn = var.codeconnections_connection_arn
  shared_deploy_policy_json      = module.iam_github.shared_policy_json
  deploy_parameter_arns          = module.secrets.deploy_parameter_arns_by_name
  deploy_parameter_key_arn       = module.deploy_parameter_key.key_arn
  instance_arn                   = module.compute.instance_arn
  security_group_arn             = module.compute.security_group_arn
  artifact_bucket_name           = "${local.bucket_prefix}-release-artifacts"
  pipeline_artifact_bucket_name  = "${local.bucket_prefix}-pipeline-artifacts"
  log_retention_days             = var.log_retention_days
  deployment_variables           = local.release_variables
  release_buildspec              = file("${var.codebuild_buildspec_directory}/release.yml")
  ci_project_name                = "${var.project}-ci"
  alert_topic_arn                = module.observability.alert_topic_arn
  alert_key_arn                  = module.observability.kms_key_arn
}

module "dns" {
  source = "../dns"

  enabled = var.manage_dns
  zone_id = var.route53_zone_id
  records = local.dns_records
}

module "database" {
  source = "../database"
  count  = var.enable_rds ? 1 : 0

  name                      = local.name
  vpc_id                    = module.network.vpc_id
  subnet_ids                = module.network.private_subnet_ids
  client_security_group_ids = [module.compute.security_group_id]
  instance_class            = var.rds_instance_class
  multi_az                  = var.rds_multi_az
  allocated_storage_gb      = var.rds_allocated_storage_gb
  backup_retention_days     = var.rds_backup_retention_days
}

module "edge" {
  source = "../edge"

  name                     = local.name
  enabled                  = var.edge_load_balancer
  vpc_id                   = module.network.vpc_id
  public_subnet_ids        = module.network.public_subnet_ids
  api_domain               = local.api_domain
  mcp_domain               = local.mcp_domain
  target_instance_id       = module.compute.instance_id
  target_security_group_id = module.compute.security_group_id
  web_acl_arn              = module.waf.regional_web_acl_arn
  access_log_bucket_name   = module.storage.load_balancer_log_bucket_name
  access_log_prefix        = module.storage.load_balancer_log_prefix
  deletion_protection      = var.edge_deletion_protection
}

module "cache" {
  source = "../cache"
  count  = var.managed_redis ? 1 : 0

  name                      = local.name
  vpc_id                    = module.network.vpc_id
  subnet_ids                = module.network.private_subnet_ids
  client_security_group_ids = local.cache_clients
  engine                    = var.redis_engine
  node_type                 = var.redis_node_type
  node_count                = var.redis_node_count
  auth_token_expected       = var.redis_cut_over
}

module "render_cluster" {
  source = "../render-cluster"
  count  = var.render_on_ecs ? 1 : 0

  name                            = local.name
  vpc_id                          = module.network.vpc_id
  subnet_ids                      = module.network.private_subnet_ids
  instance_type                   = var.render_instance_type
  min_tasks                       = var.render_min_tasks
  max_tasks                       = var.render_max_tasks
  image_repository_url            = module.registry.repository_urls["motionile-worker"]
  image_repository_arn            = module.registry.repository_arns["motionile-worker"]
  image_tag                       = var.render_image_tag
  release_version                 = local.render_release_version
  environment_variables           = local.render_environment
  secret_parameters               = local.render_secret_parameters
  parameter_path_arn              = module.secrets.path_arn
  log_group_name                  = module.observability.log_group_name
  log_group_arn                   = module.observability.log_group_arn
  media_bucket_arn                = module.storage.media_bucket_arn
  signing_key_arn                 = module.signing.key_arn
  seccomp_profile                 = file(var.render_seccomp_profile_path)
  s3_prefix_list_id               = module.network.s3_prefix_list_id
  endpoint_security_group_id      = module.network.endpoint_security_group_id
  cache_security_group_id         = module.cache[0].security_group_id
  cache_port                      = module.cache[0].port
  database_in_vpc                 = var.enable_rds
  database_security_group_id      = var.enable_rds ? module.database[0].security_group_id : null
  postgres_egress_cidrs           = var.render_postgres_egress_cidrs
  postgres_egress_prefix_list_ids = var.render_postgres_egress_prefix_list_ids
  https_egress_cidrs              = distinct(concat(var.render_provider_egress_cidrs, var.render_tsa_egress_cidrs))
  https_egress_prefix_list_ids    = var.render_https_egress_prefix_list_ids
}

resource "aws_ssm_parameter" "infra" {
  for_each = toset(keys(local.infra_parameters))

  name        = "${module.secrets.path}/${each.key}"
  description = "Managed by OpenTofu from infrastructure outputs"
  type        = "String"
  tier        = "Standard"
  value       = local.infra_parameters[each.key]

  lifecycle {
    precondition {
      condition     = contains(module.secrets.infra_parameter_names, "${module.secrets.path}/${each.key}")
      error_message = "Every infrastructure parameter must be listed in deploy/parameters.csv with source infra."
    }
  }
}

check "infra_parameters_cover_catalog" {
  assert {
    condition = alltrue([
      for name in module.secrets.infra_parameter_names :
      contains([for key in keys(local.infra_parameters) : "${module.secrets.path}/${key}"], name) || contains([for key in local.conditional_infra_parameter_names : "${module.secrets.path}/${key}"], name)
    ])
    error_message = "deploy/parameters.csv lists an infrastructure parameter that OpenTofu does not write."
  }
}
