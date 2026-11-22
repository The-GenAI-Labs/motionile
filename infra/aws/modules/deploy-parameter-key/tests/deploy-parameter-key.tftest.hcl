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

variables {
  name            = "motionile-test"
  deploy_role_arn = "arn:aws:iam::123456789012:role/motionile-test-github-deploy"
  parameter_arns = [
    "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/test/DATABASE_MIGRATION_URL",
    "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/test/HF_TOKEN",
    "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/test/DEPLOY_SSH_PRIVATE_KEY",
    "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/test/DEPLOY_SSH_KNOWN_HOSTS",
  ]
  deploy_role_parameter_arns = [
    "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/test/DATABASE_MIGRATION_URL",
  ]
}

run "only_the_deploy_role_may_decrypt_and_only_through_ssm_for_the_deploy_parameters" {
  command = plan

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.key.statement :
      !contains(statement.actions, "kms:*") && (contains(statement.actions, "kms:Decrypt") == (statement.sid == "OnlyTheDeployRoleDecryptsThroughSsm"))
    ])
    error_message = "Without a pipeline role no statement but the deploy role's may grant kms:Decrypt or kms:*."
  }

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.key.statement : [
        for principal in statement.principals : principal.identifiers == toset([var.deploy_role_arn])
      ] if statement.sid == "OnlyTheDeployRoleDecryptsThroughSsm"
    ]))
    error_message = "Decrypt must name the deploy role and nothing else."
  }

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.key.statement : [
        for condition in statement.condition :
        condition.variable != "kms:EncryptionContext:PARAMETER_ARN" || toset(condition.values) == toset(["arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/test/DATABASE_MIGRATION_URL"])
      ] if statement.sid == "OnlyTheDeployRoleDecryptsThroughSsm"
    ]))
    error_message = "The GitHub deploy role may decrypt only DATABASE_MIGRATION_URL."
  }

  assert {
    condition     = length([for statement in data.aws_iam_policy_document.key.statement : statement if startswith(coalesce(statement.sid, "none"), "ThePipeline") || startswith(coalesce(statement.sid, "none"), "OnlyThePipeline")]) == 0
    error_message = "No pipeline statement may exist while codebuild_pipeline is off."
  }

  assert {
    condition     = aws_kms_alias.deploy_parameters.name == "alias/motionile-test-deploy-parameters"
    error_message = "put-parameters.sh relies on the alias alias/<name>-deploy-parameters."
  }
}

run "the_pipeline_role_decrypts_only_its_parameters_and_encrypts_only_the_host_key" {
  command = plan

  variables {
    pipeline_role_arn = "arn:aws:iam::123456789012:role/motionile-test-release-codebuild"
    pipeline_decrypt_parameter_arns = [
      "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/test/DATABASE_MIGRATION_URL",
      "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/test/HF_TOKEN",
      "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/test/DEPLOY_SSH_PRIVATE_KEY",
      "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/test/DEPLOY_SSH_KNOWN_HOSTS",
    ]
    pipeline_encrypt_parameter_arns = [
      "arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/test/DEPLOY_SSH_KNOWN_HOSTS",
    ]
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.key.statement :
      !contains(statement.actions, "kms:*") && (contains(statement.actions, "kms:Decrypt") == (statement.sid == "OnlyTheDeployRoleDecryptsThroughSsm" || statement.sid == "OnlyThePipelineRoleDecryptsItsParametersThroughSsm"))
    ])
    error_message = "Only the deploy role and the pipeline role statements may grant kms:Decrypt, and none may grant kms:*."
  }

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.key.statement : [
        for principal in statement.principals : principal.identifiers == toset([var.pipeline_role_arn])
      ] if statement.sid == "OnlyThePipelineRoleDecryptsItsParametersThroughSsm" || statement.sid == "ThePipelineRoleStoresTheHostKeyThroughSsm"
    ]))
    error_message = "The pipeline statements must name the pipeline role and nothing else."
  }

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.key.statement : [
        for condition in statement.condition :
        condition.variable != "kms:EncryptionContext:PARAMETER_ARN" || toset(condition.values) == toset(var.pipeline_decrypt_parameter_arns)
      ] if statement.sid == "OnlyThePipelineRoleDecryptsItsParametersThroughSsm"
    ]))
    error_message = "The pipeline role may decrypt only its own deploy parameters."
  }

  assert {
    condition = alltrue(flatten([
      for statement in data.aws_iam_policy_document.key.statement : [
        toset(statement.actions) == toset(["kms:Encrypt", "kms:GenerateDataKey"]),
        [for condition in statement.condition : condition.variable != "kms:EncryptionContext:PARAMETER_ARN" || toset(condition.values) == toset(var.pipeline_encrypt_parameter_arns)],
        [for condition in statement.condition : condition.variable != "kms:ViaService" || toset(condition.values) == toset(["ssm.ap-south-1.amazonaws.com"])],
      ] if statement.sid == "ThePipelineRoleStoresTheHostKeyThroughSsm"
    ]))
    error_message = "The pipeline role may only encrypt the host-key parameter, and only through SSM."
  }
}

run "the_pipeline_role_may_not_use_the_key_for_other_parameters" {
  command = plan

  variables {
    pipeline_role_arn               = "arn:aws:iam::123456789012:role/motionile-test-release-codebuild"
    pipeline_decrypt_parameter_arns = ["arn:aws:ssm:ap-south-1:123456789012:parameter/motionile/test/ENCRYPTION_KEYS"]
    pipeline_encrypt_parameter_arns = ["arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/test/DEPLOY_SSH_KNOWN_HOSTS"]
  }

  expect_failures = [aws_kms_key.deploy_parameters]
}

run "the_deploy_role_may_not_decrypt_other_parameters" {
  command = plan

  variables {
    deploy_role_parameter_arns = ["arn:aws:ssm:ap-south-1:123456789012:parameter/motionile/test/ENCRYPTION_KEYS"]
  }

  expect_failures = [aws_kms_key.deploy_parameters]
}
