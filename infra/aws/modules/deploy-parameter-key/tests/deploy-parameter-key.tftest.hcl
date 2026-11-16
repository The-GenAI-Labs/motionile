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
  parameter_arns  = ["arn:aws:ssm:ap-south-1:123456789012:parameter/motionile-deploy/test/DATABASE_MIGRATION_URL"]
}

run "only_the_deploy_role_may_decrypt_and_only_through_ssm_for_the_deploy_parameters" {
  command = plan

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.key.statement :
      !contains(statement.actions, "kms:*") && (contains(statement.actions, "kms:Decrypt") == (statement.sid == "OnlyTheDeployRoleDecryptsThroughSsm"))
    ])
    error_message = "No statement but the deploy role's may grant kms:Decrypt or kms:*."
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
        condition.variable != "kms:EncryptionContext:PARAMETER_ARN" || condition.values == toset(var.parameter_arns)
      ] if statement.sid == "OnlyTheDeployRoleDecryptsThroughSsm"
    ]))
    error_message = "Decrypt must be bound to the deploy parameters' encryption context."
  }

  assert {
    condition     = aws_kms_alias.deploy_parameters.name == "alias/motionile-test-deploy-parameters"
    error_message = "put-parameters.sh relies on the alias alias/<name>-deploy-parameters."
  }
}
