data "aws_region" "current" {}

data "aws_caller_identity" "current" {}

data "aws_partition" "current" {}

locals {
  path           = "/${var.project}/${var.environment}"
  deploy_path    = "/${var.project}-deploy/${var.environment}"
  owner_names    = [for row in var.parameter_catalog : row.name if row.source == "owner"]
  infra_names    = [for row in var.parameter_catalog : row.name if row.source == "infra"]
  deploy_names   = [for row in var.parameter_catalog : row.name if row.source == "deploy"]
  required_names = [for row in var.parameter_catalog : row.name if row.required == "yes" && row.source != "deploy"]
  arn_prefix     = "arn:${data.aws_partition.current.partition}:ssm:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:parameter"
  path_arn       = "${local.arn_prefix}${local.path}"
  deploy_arns    = [for name in local.deploy_names : "${local.arn_prefix}${local.deploy_path}/${name}"]
}
