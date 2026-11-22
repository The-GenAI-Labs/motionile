data "aws_caller_identity" "current" {}

data "aws_partition" "current" {}

data "aws_region" "current" {}

locals {
  project_name          = "${var.name}-release"
  account_id            = data.aws_caller_identity.current.account_id
  partition             = data.aws_partition.current.partition
  region                = data.aws_region.current.region
  project_arn           = "arn:${local.partition}:codebuild:${local.region}:${local.account_id}:project/${local.project_name}"
  log_group_name        = "/aws/codebuild/${local.project_name}"
  buildcache_repository = "${var.environment}/buildcache"
  ssm_service           = "ssm.${local.region}.amazonaws.com"
  read_parameter_names  = ["DATABASE_MIGRATION_URL", "HF_TOKEN", "DEPLOY_SSH_PRIVATE_KEY", "DEPLOY_SSH_KNOWN_HOSTS"]
  read_parameter_arns   = [for name in local.read_parameter_names : var.deploy_parameter_arns[name]]
  known_hosts_arn       = var.deploy_parameter_arns["DEPLOY_SSH_KNOWN_HOSTS"]
  branch_pattern        = "^refs/heads/${replace(var.source_branch, ".", "\\.")}$"

  build_variables = merge(var.deployment_variables, {
    ARTIFACT_BUCKET       = aws_s3_bucket.artifacts.bucket
    BUILDCACHE_REPOSITORY = aws_ecr_repository.buildcache.name
  })
}

resource "aws_cloudwatch_log_group" "release" {
  name              = local.log_group_name
  retention_in_days = var.log_retention_days
}

resource "aws_ecr_repository" "buildcache" {
  name                 = local.buildcache_repository
  image_tag_mutability = "MUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }
}

resource "aws_ecr_lifecycle_policy" "buildcache" {
  repository = aws_ecr_repository.buildcache.name
  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Expire superseded cache manifests after 7 days"
        selection = {
          tagStatus   = "untagged"
          countType   = "sinceImagePushed"
          countUnit   = "days"
          countNumber = 7
        }
        action = { type = "expire" }
      },
    ]
  })
}

resource "aws_s3_bucket" "artifacts" {
  bucket = var.artifact_bucket_name
}

resource "aws_s3_bucket_ownership_controls" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  rule {
    id     = "expire-release-sboms"
    status = "Enabled"

    filter {
      prefix = "sbom/"
    }

    expiration {
      days = var.artifact_retention_days
    }

    noncurrent_version_expiration {
      noncurrent_days = 30
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  depends_on = [aws_s3_bucket_versioning.artifacts]
}

data "aws_iam_policy_document" "artifacts" {
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.artifacts.arn, "${aws_s3_bucket.artifacts.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }

  statement {
    sid       = "DenyOutdatedTls"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.artifacts.arn, "${aws_s3_bucket.artifacts.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "NumericLessThan"
      variable = "s3:TlsVersion"
      values   = ["1.2"]
    }
  }
}

resource "aws_s3_bucket_policy" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  policy = data.aws_iam_policy_document.artifacts.json

  depends_on = [aws_s3_bucket_public_access_block.artifacts]
}

data "aws_iam_policy_document" "assume" {
  statement {
    sid     = "CodeBuildForTheReleaseProjectOnly"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["codebuild.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [local.project_arn]
    }
  }
}

resource "aws_iam_role" "release" {
  name                 = "${local.project_name}-codebuild"
  description          = "Assumed by the ${local.project_name} CodeBuild project; the same deploy rights as the GitHub deploy role of ${var.environment} (ADR 0093)"
  assume_role_policy   = data.aws_iam_policy_document.assume.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "release" {
  source_policy_documents = [var.shared_deploy_policy_json]

  statement {
    sid       = "WriteBuildLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [aws_cloudwatch_log_group.release.arn, "${aws_cloudwatch_log_group.release.arn}:*"]
  }

  statement {
    sid = "WriteBuildReports"
    actions = [
      "codebuild:BatchPutCodeCoverages",
      "codebuild:BatchPutTestCases",
      "codebuild:CreateReport",
      "codebuild:CreateReportGroup",
      "codebuild:UpdateReport",
    ]
    resources = ["arn:${local.partition}:codebuild:${local.region}:${local.account_id}:report-group/${local.project_name}-*"]
  }

  statement {
    sid       = "CloneThroughTheConnection"
    actions   = ["codeconnections:GetConnection", "codeconnections:GetConnectionToken", "codeconnections:UseConnection"]
    resources = [var.codeconnections_connection_arn]
  }

  statement {
    sid       = "ReadReleaseParameters"
    actions   = ["ssm:GetParameter"]
    resources = local.read_parameter_arns
  }

  statement {
    sid       = "StoreThePinnedHostKey"
    actions   = ["ssm:PutParameter"]
    resources = [local.known_hosts_arn]
  }

  statement {
    sid       = "DecryptReleaseParameters"
    actions   = ["kms:Decrypt"]
    resources = [var.deploy_parameter_key_arn]

    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = [local.ssm_service]
    }

    condition {
      test     = "StringEquals"
      variable = "kms:EncryptionContext:PARAMETER_ARN"
      values   = local.read_parameter_arns
    }
  }

  statement {
    sid       = "EncryptThePinnedHostKey"
    actions   = ["kms:Encrypt", "kms:GenerateDataKey"]
    resources = [var.deploy_parameter_key_arn]

    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = [local.ssm_service]
    }

    condition {
      test     = "StringEquals"
      variable = "kms:EncryptionContext:PARAMETER_ARN"
      values   = [local.known_hosts_arn]
    }
  }

  statement {
    sid       = "ReadTheHostKeyFromTheConsole"
    actions   = ["ec2:GetConsoleOutput"]
    resources = [var.instance_arn]
  }

  statement {
    sid = "PushAndPullTheBuildCache"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:CompleteLayerUpload",
      "ecr:GetDownloadUrlForLayer",
      "ecr:InitiateLayerUpload",
      "ecr:PutImage",
      "ecr:UploadLayerPart",
    ]
    resources = [aws_ecr_repository.buildcache.arn]
  }

  statement {
    sid       = "UploadReleaseSboms"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.artifacts.arn}/sbom/*"]
  }
}

resource "aws_iam_role_policy" "release" {
  name   = "release"
  role   = aws_iam_role.release.id
  policy = data.aws_iam_policy_document.release.json
}

resource "aws_codebuild_project" "release" {
  name                   = local.project_name
  description            = "Builds motionile-api and motionile-worker into ${var.environment} ECR and deploys them while GitHub Actions is unavailable (ADR 0093)"
  service_role           = aws_iam_role.release.arn
  build_timeout          = var.build_timeout_minutes
  queued_timeout         = 60
  concurrent_build_limit = 1

  artifacts {
    type = "NO_ARTIFACTS"
  }

  environment {
    compute_type                = var.compute_type
    image                       = var.image
    type                        = "LINUX_CONTAINER"
    image_pull_credentials_type = "CODEBUILD"
    privileged_mode             = true

    dynamic "environment_variable" {
      for_each = local.build_variables

      content {
        name  = environment_variable.key
        value = environment_variable.value
        type  = "PLAINTEXT"
      }
    }
  }

  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.release.name
      status     = "ENABLED"
    }

    s3_logs {
      status = "DISABLED"
    }
  }

  source {
    type                = "GITHUB"
    location            = var.repository_url
    git_clone_depth     = 1
    buildspec           = "deploy/codebuild/release.yml"
    report_build_status = false

    auth {
      type     = "CODECONNECTIONS"
      resource = var.codeconnections_connection_arn
    }
  }

  source_version = var.source_branch

  depends_on = [aws_iam_role_policy.release]
}

resource "aws_codebuild_webhook" "push" {
  count = var.build_on_push ? 1 : 0

  project_name = aws_codebuild_project.release.name
  build_type   = "BUILD"

  filter_group {
    filter {
      type    = "EVENT"
      pattern = "PUSH"
    }

    filter {
      type    = "HEAD_REF"
      pattern = local.branch_pattern
    }
  }
}
