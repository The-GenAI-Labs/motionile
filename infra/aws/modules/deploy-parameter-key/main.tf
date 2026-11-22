data "aws_caller_identity" "current" {}

data "aws_partition" "current" {}

data "aws_region" "current" {}

locals {
  account_root = "arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:root"
  ssm_service  = "ssm.${data.aws_region.current.region}.amazonaws.com"
}

data "aws_iam_policy_document" "key" {
  statement {
    sid = "AccountAdministrationWithoutDecrypt"
    actions = [
      "kms:CancelKeyDeletion",
      "kms:CreateAlias",
      "kms:Delete*",
      "kms:Describe*",
      "kms:Disable*",
      "kms:Enable*",
      "kms:Get*",
      "kms:List*",
      "kms:Put*",
      "kms:Revoke*",
      "kms:ScheduleKeyDeletion",
      "kms:TagResource",
      "kms:UntagResource",
      "kms:Update*",
    ]
    resources = ["*"]

    principals {
      type        = "AWS"
      identifiers = [local.account_root]
    }
  }

  statement {
    sid       = "OwnerUploadsThroughSsm"
    actions   = ["kms:Encrypt", "kms:GenerateDataKey", "kms:GenerateDataKeyWithoutPlaintext"]
    resources = ["*"]

    principals {
      type        = "AWS"
      identifiers = [local.account_root]
    }

    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = [local.ssm_service]
    }

    condition {
      test     = "StringEquals"
      variable = "kms:EncryptionContext:PARAMETER_ARN"
      values   = var.parameter_arns
    }
  }

  statement {
    sid       = "OnlyTheDeployRoleDecryptsThroughSsm"
    actions   = ["kms:Decrypt"]
    resources = ["*"]

    principals {
      type        = "AWS"
      identifiers = [var.deploy_role_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = [local.ssm_service]
    }

    condition {
      test     = "StringEquals"
      variable = "kms:EncryptionContext:PARAMETER_ARN"
      values   = var.deploy_role_parameter_arns
    }
  }

  dynamic "statement" {
    for_each = var.pipeline_role_arn == null ? [] : [var.pipeline_role_arn]

    content {
      sid       = "OnlyThePipelineRoleDecryptsItsParametersThroughSsm"
      actions   = ["kms:Decrypt"]
      resources = ["*"]

      principals {
        type        = "AWS"
        identifiers = [statement.value]
      }

      condition {
        test     = "StringEquals"
        variable = "kms:ViaService"
        values   = [local.ssm_service]
      }

      condition {
        test     = "StringEquals"
        variable = "kms:EncryptionContext:PARAMETER_ARN"
        values   = var.pipeline_decrypt_parameter_arns
      }
    }
  }

  dynamic "statement" {
    for_each = var.pipeline_role_arn == null ? [] : [var.pipeline_role_arn]

    content {
      sid       = "ThePipelineRoleStoresTheHostKeyThroughSsm"
      actions   = ["kms:Encrypt", "kms:GenerateDataKey"]
      resources = ["*"]

      principals {
        type        = "AWS"
        identifiers = [statement.value]
      }

      condition {
        test     = "StringEquals"
        variable = "kms:ViaService"
        values   = [local.ssm_service]
      }

      condition {
        test     = "StringEquals"
        variable = "kms:EncryptionContext:PARAMETER_ARN"
        values   = var.pipeline_encrypt_parameter_arns
      }
    }
  }
}

resource "aws_kms_key" "deploy_parameters" {
  description             = "Encrypts the ${var.name} deploy-only SSM parameters; only the deploy roles decrypt"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy                  = data.aws_iam_policy_document.key.json

  lifecycle {
    precondition {
      condition = alltrue([
        for arn in concat(var.pipeline_decrypt_parameter_arns, var.pipeline_encrypt_parameter_arns) : contains(var.parameter_arns, arn)
      ])
      error_message = "The pipeline role may use the key only for deploy-only parameters listed in parameter_arns."
    }

    precondition {
      condition     = alltrue([for arn in var.deploy_role_parameter_arns : contains(var.parameter_arns, arn)])
      error_message = "The GitHub deploy role may decrypt only deploy-only parameters listed in parameter_arns."
    }

    precondition {
      condition     = var.pipeline_role_arn != null || length(concat(var.pipeline_decrypt_parameter_arns, var.pipeline_encrypt_parameter_arns)) == 0
      error_message = "Name pipeline_role_arn when granting it parameters."
    }

    precondition {
      condition     = var.pipeline_role_arn == null || (length(var.pipeline_decrypt_parameter_arns) > 0 && length(var.pipeline_encrypt_parameter_arns) > 0)
      error_message = "A pipeline role needs the parameters it decrypts and the host-key parameter it encrypts."
    }
  }
}

resource "aws_kms_alias" "deploy_parameters" {
  name          = "alias/${var.name}-deploy-parameters"
  target_key_id = aws_kms_key.deploy_parameters.key_id
}
