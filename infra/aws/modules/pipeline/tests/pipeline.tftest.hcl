mock_provider "aws" {
  mock_data "aws_region" {
    defaults = { region = "ap-south-1" }
  }
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{}" }
  }
}

override_resource {
  target = aws_s3_bucket.artifacts
  values = { arn = "arn:aws:s3:::motionile-test-123456789012-release-artifacts" }
}

override_resource {
  target = aws_ecr_repository.buildcache
  values = { arn = "arn:aws:ecr:ap-south-1:123456789012:repository/staging/buildcache" }
}

override_resource {
  target = aws_iam_role.release
  values = { arn = "arn:aws:iam::123456789012:role/motionile-test-release-codebuild" }
}

override_resource {
  target = aws_cloudwatch_log_group.release
  values = { arn = "arn:aws:logs:ap-south-1:123456789012:log-group:/aws/codebuild/motionile-test-release" }
}

variables {
  name                           = "motionile-test"
  environment                    = "staging"
  repository_url                 = "https://github.com/example/motionile.git"
  source_branch                  = "prod"
  codeconnections_connection_arn = "arn:aws:codeconnections:ap-south-1:123456789012:connection/d0b0e5c6-c848-4534-93cc-c99a83ee6279"
  shared_deploy_policy_json      = "{}"
  deploy_parameter_key_arn       = "arn:aws:kms:ap-south-1:123456789012:key/11111111-2222-3333-4444-555555555555"
  instance_arn                   = "arn:aws:ec2:ap-south-1:123456789012:instance/i-0123456789abcdef0"
  artifact_bucket_name           = "motionile-test-123456789012-release-artifacts"
  deploy_parameter_arns = {
    DATABASE_MIGRATION_URL    = "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/staging/DATABASE_MIGRATION_URL"
    HF_TOKEN                  = "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/staging/HF_TOKEN"
    DEPLOY_SSH_PRIVATE_KEY    = "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/staging/DEPLOY_SSH_PRIVATE_KEY"
    DEPLOY_SSH_PUBLIC_KEY     = "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/staging/DEPLOY_SSH_PUBLIC_KEY"
    DEPLOY_SSH_KNOWN_HOSTS    = "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/staging/DEPLOY_SSH_KNOWN_HOSTS"
    CLOUDFRONT_PUBLIC_KEY_PEM = "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/staging/CLOUDFRONT_PUBLIC_KEY_PEM"
  }
  deployment_variables = {
    TARGET_ENVIRONMENT = "staging"
    AWS_REGION         = "ap-south-1"
    ECR_REGISTRY       = "123456789012.dkr.ecr.ap-south-1.amazonaws.com"
    SECURITY_GROUP_ID  = "sg-0123456789abcdef0"
    INSTANCE_ID        = "i-0123456789abcdef0"
    DEPLOY_HOST        = "203.0.113.10"
    API_URL            = "https://api.example.com"
    MCP_URL            = "https://mcp.example.com"
    WEB_URL            = "https://example.com"
  }
}

run "only_codebuild_for_this_project_and_account_may_assume_the_role" {
  command = plan

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.assume.statement : [
        toset(statement.actions) == toset(["sts:AssumeRole"]),
        [for principal in statement.principals : principal.type == "Service" && principal.identifiers == toset(["codebuild.amazonaws.com"])],
      ]
    ]))
    error_message = "Only codebuild.amazonaws.com may assume the release role."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.assume.statement :
      contains([for condition in statement.condition : "${condition.test} ${condition.variable} ${join(",", condition.values)}"], "StringEquals aws:SourceAccount 123456789012") &&
      contains([for condition in statement.condition : "${condition.test} ${condition.variable} ${join(",", condition.values)}"], "ArnEquals aws:SourceArn arn:aws:codebuild:ap-south-1:123456789012:project/motionile-test-release")
    ])
    error_message = "The trust policy must name the account and the release project."
  }
}

run "the_role_reads_four_parameters_and_writes_only_the_host_key" {
  command = plan

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.release.statement :
      !contains(statement.actions, "ssm:GetParameter") || (statement.sid == "ReadReleaseParameters" && statement.resources == toset([
        var.deploy_parameter_arns["DATABASE_MIGRATION_URL"],
        var.deploy_parameter_arns["HF_TOKEN"],
        var.deploy_parameter_arns["DEPLOY_SSH_PRIVATE_KEY"],
        var.deploy_parameter_arns["DEPLOY_SSH_KNOWN_HOSTS"],
      ]))
    ])
    error_message = "ssm:GetParameter must cover exactly DATABASE_MIGRATION_URL, HF_TOKEN, DEPLOY_SSH_PRIVATE_KEY and DEPLOY_SSH_KNOWN_HOSTS."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.release.statement :
      !contains(statement.actions, "ssm:PutParameter") || statement.resources == toset([var.deploy_parameter_arns["DEPLOY_SSH_KNOWN_HOSTS"]])
    ])
    error_message = "ssm:PutParameter must cover only DEPLOY_SSH_KNOWN_HOSTS."
  }

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.release.statement : [
        for condition in statement.condition :
        condition.variable != "kms:EncryptionContext:PARAMETER_ARN" || (statement.sid == "EncryptThePinnedHostKey" ? toset(condition.values) == toset([var.deploy_parameter_arns["DEPLOY_SSH_KNOWN_HOSTS"]]) : !contains(toset(condition.values), var.deploy_parameter_arns["DEPLOY_SSH_PUBLIC_KEY"]))
      ] if length(setintersection(toset(statement.actions), toset(["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey"]))) > 0
    ]))
    error_message = "KMS use must be bound to the release parameters, and encryption to the host key alone."
  }

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.release.statement : [
        for action in statement.actions : !endswith(action, "*")
      ]
    ]))
    error_message = "No release statement may grant a wildcard action."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.release.statement :
      (!contains(statement.actions, "ec2:GetConsoleOutput") || statement.resources == toset([var.instance_arn])) &&
      (!contains(statement.actions, "codeconnections:UseConnection") || statement.resources == toset([var.codeconnections_connection_arn])) &&
      (!contains(statement.actions, "s3:PutObject") || statement.resources == toset(["arn:aws:s3:::motionile-test-123456789012-release-artifacts/sbom/*"]))
    ])
    error_message = "Console output, the connection and the SBOM upload must each be scoped to their one resource."
  }
}

run "the_project_builds_the_branch_with_docker_and_no_webhook_by_default" {
  command = plan

  assert {
    condition     = aws_codebuild_project.release.environment[0].privileged_mode && aws_codebuild_project.release.source_version == "prod" && aws_codebuild_project.release.concurrent_build_limit == 1
    error_message = "The release project must run Docker, build prod and never run two releases at once."
  }

  assert {
    condition = alltrue([
      for source in aws_codebuild_project.release.source :
      source.type == "GITHUB" && source.buildspec == "deploy/codebuild/release.yml" && alltrue([for auth in source.auth : auth.type == "CODECONNECTIONS" && auth.resource == var.codeconnections_connection_arn])
    ])
    error_message = "The release project must clone through the CodeConnections connection and run deploy/codebuild/release.yml."
  }

  assert {
    condition = toset([for variable in aws_codebuild_project.release.environment[0].environment_variable : variable.name]) == toset([
      "TARGET_ENVIRONMENT", "AWS_REGION", "ECR_REGISTRY", "SECURITY_GROUP_ID", "INSTANCE_ID", "DEPLOY_HOST", "API_URL", "MCP_URL", "WEB_URL", "ARTIFACT_BUCKET", "BUILDCACHE_REPOSITORY",
    ])
    error_message = "The release build gets exactly the deployment variables plus the SBOM bucket and the build cache."
  }

  assert {
    condition     = alltrue([for variable in aws_codebuild_project.release.environment[0].environment_variable : variable.type == "PLAINTEXT"])
    error_message = "Secrets never enter the project as environment variables; the build reads them from SSM."
  }

  assert {
    condition     = length(aws_codebuild_webhook.push) == 0
    error_message = "Releases start only through StartBuild unless build_on_push is set."
  }

  assert {
    condition     = aws_ecr_repository.buildcache.name == "staging/buildcache" && aws_ecr_repository.buildcache.image_tag_mutability == "MUTABLE"
    error_message = "The build cache lives in its own repository, so the image repositories stay immutable."
  }
}

run "build_on_push_adds_a_webhook_for_the_branch_only" {
  command = plan

  variables {
    build_on_push = true
  }

  assert {
    condition = length(aws_codebuild_webhook.push) == 1 && alltrue(flatten([
      for group in aws_codebuild_webhook.push[0].filter_group : [
        contains([for filter in group.filter : "${filter.type}=${filter.pattern}"], "EVENT=PUSH"),
        contains([for filter in group.filter : "${filter.type}=${filter.pattern}"], "HEAD_REF=^refs/heads/prod$"),
      ]
    ]))
    error_message = "The webhook must start builds only for pushes to the source branch."
  }
}

run "the_sbom_bucket_refuses_plain_http_and_old_tls" {
  command = plan

  assert {
    condition     = toset([for statement in data.aws_iam_policy_document.artifacts.statement : statement.sid if statement.effect == "Deny"]) == toset(["DenyInsecureTransport", "DenyOutdatedTls"])
    error_message = "The SBOM bucket must deny insecure transport and TLS older than 1.2."
  }

  assert {
    condition     = aws_s3_bucket_public_access_block.artifacts.block_public_policy && aws_s3_bucket_public_access_block.artifacts.restrict_public_buckets
    error_message = "The SBOM bucket must stay private."
  }
}

run "a_missing_deployment_variable_is_refused" {
  command = plan

  variables {
    deployment_variables = {
      TARGET_ENVIRONMENT = "staging"
      AWS_REGION         = "ap-south-1"
    }
  }

  expect_failures = [var.deployment_variables]
}
