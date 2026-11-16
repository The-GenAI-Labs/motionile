resource "aws_iam_openid_connect_provider" "github" {
  count = var.create_oidc_provider ? 1 : 0

  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

locals {
  oidc_provider_arn = var.create_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : var.oidc_provider_arn
}

data "aws_partition" "current" {}

data "aws_region" "current" {}

data "aws_caller_identity" "current" {}

data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [local.oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${var.github_repository}:environment:${var.environment}"]
    }
  }
}

resource "aws_iam_role" "deploy" {
  name                 = "${var.name}-github-deploy"
  description          = "Assumed by GitHub Actions jobs in the ${var.environment} environment"
  assume_role_policy   = data.aws_iam_policy_document.assume.json
  max_session_duration = 3600

  lifecycle {
    precondition {
      condition     = local.oidc_provider_arn != null
      error_message = "Set oidc_provider_arn when create_oidc_provider is false."
    }
  }
}

data "aws_iam_policy_document" "deploy" {
  statement {
    sid       = "EcrAuthorization"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid = "EcrPushAndPull"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:CompleteLayerUpload",
      "ecr:DescribeImages",
      "ecr:GetDownloadUrlForLayer",
      "ecr:InitiateLayerUpload",
      "ecr:PutImage",
      "ecr:UploadLayerPart",
    ]
    resources = var.push_repository_arns
  }

  dynamic "statement" {
    for_each = length(var.pull_repository_arns) > 0 ? [var.pull_repository_arns] : []

    content {
      sid = "EcrPullForPromotion"
      actions = [
        "ecr:BatchCheckLayerAvailability",
        "ecr:BatchGetImage",
        "ecr:DescribeImages",
        "ecr:GetDownloadUrlForLayer",
      ]
      resources = statement.value
    }
  }

  dynamic "statement" {
    for_each = length(var.deploy_parameter_arns) > 0 ? [var.deploy_parameter_arns] : []

    content {
      sid       = "ReadDeployOnlyParameters"
      actions   = ["ssm:GetParameter"]
      resources = statement.value
    }
  }

  dynamic "statement" {
    for_each = length(var.deploy_parameter_arns) > 0 ? [var.deploy_parameter_arns] : []

    content {
      sid       = "DecryptDeployOnlyParameters"
      actions   = ["kms:Decrypt"]
      resources = ["arn:${data.aws_partition.current.partition}:kms:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:key/*"]

      condition {
        test     = "StringEquals"
        variable = "kms:ViaService"
        values   = ["ssm.${data.aws_region.current.region}.amazonaws.com"]
      }

      condition {
        test     = "StringEquals"
        variable = "kms:EncryptionContext:PARAMETER_ARN"
        values   = statement.value
      }
    }
  }

  statement {
    sid       = "TemporarySshIngress"
    actions   = ["ec2:AuthorizeSecurityGroupIngress", "ec2:RevokeSecurityGroupIngress"]
    resources = [var.security_group_arn]
  }

  dynamic "statement" {
    for_each = var.render_deploy_enabled ? [1] : []

    content {
      sid       = "ReadRenderTaskDefinitions"
      actions   = ["ecs:DescribeTaskDefinition"]
      resources = ["*"]
    }
  }

  dynamic "statement" {
    for_each = var.render_deploy_enabled ? [var.render_task_definition_arn_pattern] : []

    content {
      sid       = "RegisterRenderTaskDefinitions"
      actions   = ["ecs:RegisterTaskDefinition"]
      resources = [statement.value]

      condition {
        test     = "Bool"
        variable = "ecs:privileged"
        values   = ["false"]
      }
    }
  }

  dynamic "statement" {
    for_each = var.render_deploy_enabled ? [var.render_service_arn] : []

    content {
      sid       = "RollOutTheRenderService"
      actions   = ["ecs:UpdateService", "ecs:DescribeServices"]
      resources = [statement.value]
    }
  }

  dynamic "statement" {
    for_each = var.render_deploy_enabled ? [var.render_pass_role_arns] : []

    content {
      sid       = "PassRenderRolesToEcs"
      actions   = ["iam:PassRole"]
      resources = statement.value

      condition {
        test     = "StringEquals"
        variable = "iam:PassedToService"
        values   = ["ecs-tasks.amazonaws.com"]
      }
    }
  }
}

resource "aws_iam_role_policy" "deploy" {
  name   = "deploy"
  role   = aws_iam_role.deploy.id
  policy = data.aws_iam_policy_document.deploy.json
}
