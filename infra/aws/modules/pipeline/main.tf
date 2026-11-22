data "aws_caller_identity" "current" {}

data "aws_partition" "current" {}

data "aws_region" "current" {}

locals {
  project_name           = "${var.name}-release"
  pipeline_name          = "${var.name}-release"
  account_id             = data.aws_caller_identity.current.account_id
  partition              = data.aws_partition.current.partition
  region                 = data.aws_region.current.region
  account_root           = "arn:${local.partition}:iam::${local.account_id}:root"
  project_arn            = "arn:${local.partition}:codebuild:${local.region}:${local.account_id}:project/${local.project_name}"
  pipeline_arn           = "arn:${local.partition}:codepipeline:${local.region}:${local.account_id}:${local.pipeline_name}"
  ci_project_arn         = "arn:${local.partition}:codebuild:${local.region}:${local.account_id}:project/${var.ci_project_name}"
  log_group_name         = "/aws/codebuild/${local.project_name}"
  full_repository_id     = regex("^https://github\\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\\.git$", var.repository_url)[0]
  ssm_service            = "ssm.${local.region}.amazonaws.com"
  parameter_prefix_arn   = "arn:${local.partition}:ssm:${local.region}:${local.account_id}:parameter/motionile-deploy/${var.environment}"
  trust_record_arns      = "${local.parameter_prefix_arn}/images/*"
  read_parameter_names   = ["DATABASE_MIGRATION_URL", "HF_TOKEN", "DEPLOY_SSH_PRIVATE_KEY", "DEPLOY_SSH_KNOWN_HOSTS"]
  read_parameter_arns    = [for name in local.read_parameter_names : var.deploy_parameter_arns[name]]
  known_hosts_arn        = var.deploy_parameter_arns["DEPLOY_SSH_KNOWN_HOSTS"]
  write_once_parameters  = [local.known_hosts_arn, local.trust_record_arns]
  release_timeout_second = var.build_timeout_minutes * 60

  baseline_marker    = "deploy/codebuild/release.yml.tftpl"
  smoke_project_name = "${var.name}-smoke"
  smoke_project_arn  = "arn:${local.partition}:codebuild:${local.region}:${local.account_id}:project/${local.smoke_project_name}"

  build_variables = merge(var.deployment_variables, {
    ARTIFACT_BUCKET = aws_s3_bucket.artifacts.bucket
    SOURCE_BRANCH   = var.source_branch
    CI_PROJECT_NAME = var.ci_project_name
  })

  release_buildspec = templatefile("${var.buildspec_directory}/release.yml.tftpl", {
    pipeline_name   = local.pipeline_name
    source_branch   = var.source_branch
    baseline_marker = local.baseline_marker
    variables       = join("\n", [for name in sort(keys(local.build_variables)) : "    ${name}: ${jsonencode(local.build_variables[name])}"])
  })

  smoke_buildspec = templatefile("${var.buildspec_directory}/smoke.yml.tftpl", {
    pipeline_name = local.pipeline_name
    variables     = "    WEB_URL: ${jsonencode(var.deployment_variables["WEB_URL"])}"
  })
}

resource "aws_cloudwatch_log_group" "release" {
  name              = local.log_group_name
  retention_in_days = var.log_retention_days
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

  statement {
    sid       = "OnlyTheReleaseRoleWritesOrDeletesSboms"
    effect    = "Deny"
    actions   = ["s3:PutObject", "s3:DeleteObject*"]
    resources = ["${aws_s3_bucket.artifacts.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "ArnNotEquals"
      variable = "aws:PrincipalArn"
      values   = [aws_iam_role.release.arn, local.account_root]
    }
  }
}

resource "aws_s3_bucket_policy" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  policy = data.aws_iam_policy_document.artifacts.json

  depends_on = [aws_s3_bucket_public_access_block.artifacts]
}

resource "aws_s3_bucket" "pipeline" {
  bucket = var.pipeline_artifact_bucket_name
}

resource "aws_s3_bucket_ownership_controls" "pipeline" {
  bucket = aws_s3_bucket.pipeline.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "pipeline" {
  bucket                  = aws_s3_bucket.pipeline.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "pipeline" {
  bucket = aws_s3_bucket.pipeline.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "pipeline" {
  bucket = aws_s3_bucket.pipeline.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "pipeline" {
  bucket = aws_s3_bucket.pipeline.id

  rule {
    id     = "expire-pipeline-artifacts"
    status = "Enabled"

    filter {}

    expiration {
      days = 30
    }

    noncurrent_version_expiration {
      noncurrent_days = 1
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  depends_on = [aws_s3_bucket_versioning.pipeline]
}

data "aws_iam_policy_document" "pipeline_bucket" {
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.pipeline.arn, "${aws_s3_bucket.pipeline.arn}/*"]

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
    resources = [aws_s3_bucket.pipeline.arn, "${aws_s3_bucket.pipeline.arn}/*"]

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

  statement {
    sid       = "OnlyThePipelineWritesOrDeletesArtifacts"
    effect    = "Deny"
    actions   = ["s3:PutObject", "s3:DeleteObject*"]
    resources = ["${aws_s3_bucket.pipeline.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "ArnNotEquals"
      variable = "aws:PrincipalArn"
      values   = [aws_iam_role.pipeline.arn, local.account_root]
    }
  }
}

resource "aws_s3_bucket_policy" "pipeline" {
  bucket = aws_s3_bucket.pipeline.id
  policy = data.aws_iam_policy_document.pipeline_bucket.json

  depends_on = [aws_s3_bucket_public_access_block.pipeline]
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
    sid       = "CloneTheApprovedCommitThroughTheConnection"
    actions   = ["codeconnections:UseConnection", "codestar-connections:UseConnection"]
    resources = [var.codeconnections_connection_arn]

    condition {
      test     = "StringEquals"
      variable = "codeconnections:FullRepositoryId"
      values   = [local.full_repository_id]
    }
  }

  statement {
    sid       = "ReadThePipelineSource"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${aws_s3_bucket.pipeline.arn}/*"]
  }

  statement {
    sid       = "ReadReleaseParameters"
    actions   = ["ssm:GetParameter"]
    resources = local.read_parameter_arns
  }

  statement {
    sid       = "ReadImageTrustRecords"
    actions   = ["ssm:GetParameter"]
    resources = [local.trust_record_arns]
  }

  statement {
    sid       = "CreateTheHostKeyPinAndImageTrustRecordsOnce"
    actions   = ["ssm:PutParameter"]
    resources = local.write_once_parameters

    condition {
      test     = "StringEquals"
      variable = "ssm:Overwrite"
      values   = ["false"]
    }
  }

  statement {
    sid       = "NeverOverwriteTheHostKeyPinOrATrustRecord"
    effect    = "Deny"
    actions   = ["ssm:PutParameter"]
    resources = local.write_once_parameters

    condition {
      test     = "StringEquals"
      variable = "ssm:Overwrite"
      values   = ["true"]
    }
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
    sid       = "FindStaleSshRules"
    actions   = ["ec2:DescribeSecurityGroupRules"]
    resources = ["*"]
  }

  statement {
    sid       = "RequireASucceededCiBuild"
    actions   = ["codebuild:ListBuildsForProject", "codebuild:BatchGetBuilds", "codebuild:BatchGetProjects"]
    resources = [local.ci_project_arn]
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
  description            = "Builds, gates and deploys one approved ${var.source_branch} commit to ${var.environment}; started only by the ${local.pipeline_name} pipeline (ADR 0093)"
  service_role           = aws_iam_role.release.arn
  build_timeout          = var.build_timeout_minutes
  queued_timeout         = 60
  concurrent_build_limit = 1

  artifacts {
    type = "CODEPIPELINE"
  }

  environment {
    compute_type                = var.compute_type
    image                       = var.image
    type                        = "LINUX_CONTAINER"
    image_pull_credentials_type = "CODEBUILD"
    privileged_mode             = true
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
    type      = "CODEPIPELINE"
    buildspec = local.release_buildspec
  }

  lifecycle {
    precondition {
      condition = alltrue([
        for check in ["codepipeline/${local.pipeline_name}", "merge-base --is-ancestor HEAD", "= \"$SOURCE_COMMIT\"", local.baseline_marker] :
        strcontains(local.release_buildspec, check)
      ])
      error_message = "The release buildspec must check the initiator, the approved commit, the source branch and the baseline before running anything from the checkout."
    }
  }

  depends_on = [aws_iam_role_policy.release]
}

data "aws_iam_policy_document" "pipeline_assume" {
  statement {
    sid     = "CodePipelineForTheReleasePipelineOnly"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["codepipeline.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [local.pipeline_arn]
    }
  }
}

resource "aws_iam_role" "pipeline" {
  name                 = "${local.pipeline_name}-pipeline"
  description          = "Assumed only by the ${local.pipeline_name} pipeline: reads ${var.source_branch} through the connection and starts the release project (ADR 0093)"
  assume_role_policy   = data.aws_iam_policy_document.pipeline_assume.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "pipeline" {
  statement {
    sid       = "ReadTheSourceBranch"
    actions   = ["codeconnections:UseConnection", "codestar-connections:UseConnection"]
    resources = [var.codeconnections_connection_arn]

    condition {
      test     = "StringEquals"
      variable = "codeconnections:FullRepositoryId"
      values   = [local.full_repository_id]
    }
  }

  statement {
    sid       = "StoreArtifacts"
    actions   = ["s3:GetObject", "s3:GetObjectVersion", "s3:PutObject", "s3:PutObjectAcl"]
    resources = ["${aws_s3_bucket.pipeline.arn}/*"]
  }

  statement {
    sid       = "LocateTheArtifactBucket"
    actions   = ["s3:GetBucketAcl", "s3:GetBucketVersioning", "s3:GetBucketLocation", "s3:ListBucket"]
    resources = [aws_s3_bucket.pipeline.arn]
  }

  statement {
    sid       = "RunTheReleaseProject"
    actions   = ["codebuild:StartBuild", "codebuild:BatchGetBuilds", "codebuild:StopBuild"]
    resources = [aws_codebuild_project.release.arn, aws_codebuild_project.smoke.arn]
  }
}

resource "aws_iam_role_policy" "pipeline" {
  name   = "pipeline"
  role   = aws_iam_role.pipeline.id
  policy = data.aws_iam_policy_document.pipeline.json
}

resource "aws_codepipeline" "release" {
  name           = local.pipeline_name
  role_arn       = aws_iam_role.pipeline.arn
  pipeline_type  = "V2"
  execution_mode = "QUEUED"

  artifact_store {
    location = aws_s3_bucket.pipeline.bucket
    type     = "S3"
  }

  dynamic "trigger" {
    for_each = var.build_on_push ? [var.source_branch] : []

    content {
      provider_type = "CodeStarSourceConnection"

      git_configuration {
        source_action_name = "Source"

        push {
          branches {
            includes = [trigger.value]
          }
        }
      }
    }
  }

  stage {
    name = "Source"

    action {
      name             = "Source"
      category         = "Source"
      owner            = "AWS"
      provider         = "CodeStarSourceConnection"
      version          = "1"
      namespace        = "SourceVariables"
      output_artifacts = ["SourceOutput"]

      configuration = {
        ConnectionArn        = var.codeconnections_connection_arn
        FullRepositoryId     = local.full_repository_id
        BranchName           = var.source_branch
        OutputArtifactFormat = "CODEBUILD_CLONE_REF"
        DetectChanges        = var.build_on_push ? "true" : "false"
      }
    }
  }

  stage {
    name = "Approve"

    action {
      name     = "Approve"
      category = "Approval"
      owner    = "AWS"
      provider = "Manual"
      version  = "1"

      configuration = {
        CustomData = "Approving builds and deploys #{SourceVariables.CommitId} of ${var.source_branch} to ${var.environment}."
      }
    }
  }

  stage {
    name = "Release"

    action {
      name            = "Release"
      category        = "Build"
      owner           = "AWS"
      provider        = "CodeBuild"
      version         = "1"
      input_artifacts = ["SourceOutput"]

      configuration = {
        ProjectName = aws_codebuild_project.release.name
        EnvironmentVariables = jsonencode([
          { name = "SOURCE_COMMIT", value = "#{SourceVariables.CommitId}", type = "PLAINTEXT" },
        ])
      }
    }
  }

  stage {
    name = "Smoke"

    action {
      name            = "Smoke"
      category        = "Test"
      owner           = "AWS"
      provider        = "CodeBuild"
      version         = "1"
      input_artifacts = ["SourceOutput"]

      configuration = {
        ProjectName = aws_codebuild_project.smoke.name
        EnvironmentVariables = jsonencode([
          { name = "SOURCE_COMMIT", value = "#{SourceVariables.CommitId}", type = "PLAINTEXT" },
        ])
      }
    }
  }

  depends_on = [aws_iam_role_policy.pipeline]
}
