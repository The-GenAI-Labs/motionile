mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = { names = ["ap-south-1a", "ap-south-1b", "ap-south-1c"] }
  }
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
  mock_resource "aws_cloudwatch_log_group" {
    defaults = { arn = "arn:aws:logs:ap-south-1:123456789012:log-group:mock" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/mock" }
  }
}

variables {
  name     = "motionile-test"
  vpc_cidr = "10.40.0.0/16"
}

run "s3_gateway_endpoint_allows_only_this_account_and_the_aws_buckets_the_hosts_read" {
  command = plan

  assert {
    condition     = aws_vpc_endpoint.s3.policy == data.aws_iam_policy_document.s3_endpoint.json
    error_message = "The S3 gateway endpoint must carry the restrictive policy, not the default full-access one."
  }

  assert {
    condition = anytrue([
      for statement in data.aws_iam_policy_document.s3_endpoint.statement :
      statement.sid == "OnlyBucketsOfThisAccount" && statement.resources == toset(["*"]) && anytrue([
        for condition in statement.condition :
        condition.variable == "aws:ResourceAccount" && condition.test == "StringEquals" && condition.values == tolist(["123456789012"])
      ])
    ])
    error_message = "Every bucket outside the AWS-managed list must belong to this account."
  }

  assert {
    condition = alltrue([
      for statement in data.aws_iam_policy_document.s3_endpoint.statement :
      statement.sid == "OnlyBucketsOfThisAccount" || (statement.actions == toset(["s3:GetObject"]) && statement.resources == toset([
        "arn:aws:s3:::prod-ap-south-1-starport-layer-bucket/*",
        "arn:aws:s3:::al2023-repos-ap-south-1-de612dc2/*",
        "arn:aws:s3:::amazoncloudwatch-agent-ap-south-1/*",
        "arn:aws:s3:::amazon-ssm-ap-south-1/*",
        "arn:aws:s3:::aws-ssm-ap-south-1/*",
      ]))
    ])
    error_message = "Foreign buckets are reachable only for reads of the ECR layers, Amazon Linux repositories, CloudWatch agent and SSM agent buckets of the region."
  }

  assert {
    condition     = length(aws_route53_resolver_query_log_config.this) == 0
    error_message = "DNS query logging is off by default."
  }
}

run "dns_query_logging_covers_the_vpc" {
  command = plan

  variables {
    dns_query_logging_enabled = true
  }

  assert {
    condition     = aws_cloudwatch_log_group.dns_queries[0].retention_in_days == 30
    error_message = "DNS query logs keep the default 30-day retention."
  }

  assert {
    condition     = aws_route53_resolver_query_log_config_association.this[0].resource_id == aws_vpc.this.id
    error_message = "The query log configuration must be associated with the VPC."
  }

  assert {
    condition     = aws_route53_resolver_query_log_config.this[0].destination_arn == aws_cloudwatch_log_group.dns_queries[0].arn
    error_message = "Query logs must go to the DNS query log group."
  }
}
