import {
  to = aws_codeconnections_connection.github
  id = var.codeconnections_connection_arn
}

resource "aws_codeconnections_connection" "github" {
  name          = var.codeconnections_connection_name
  provider_type = "GitHub"

  lifecycle {
    prevent_destroy = true
  }
}

module "delivery" {
  source = "../modules/delivery"

  project                          = var.project
  codeconnections_connection_arn   = aws_codeconnections_connection.github.arn
  state_bucket_name                = aws_s3_bucket.state.bucket
  state_bucket_arn                 = aws_s3_bucket.state.arn
  buildspec_directory              = "${path.module}/../../../deploy/codebuild"
  parameter_catalog_path           = "${path.module}/../../../deploy/parameters.csv"
  repository_url                   = var.repository_url
  infra_source_branch              = var.infra_source_branch
  infra_build_timeout_minutes      = var.infra_build_timeout_minutes
  infra_log_retention_days         = var.infra_log_retention_days
  pipeline_artifact_retention_days = var.pipeline_artifact_retention_days
  alert_email                      = var.alert_email
  management_trail_enabled         = var.management_trail_enabled
  management_trail_retention_days  = var.management_trail_retention_days
  ci_status_context                = var.ci_status_context
  ci_concurrent_build_limit        = var.ci_concurrent_build_limit
  ci_log_retention_days            = var.ci_log_retention_days
}
