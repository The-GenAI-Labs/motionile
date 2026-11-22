output "path" {
  description = "Parameter namespace of the environment."
  value       = local.path
}

output "path_arn" {
  description = "ARN prefix of the parameter namespace."
  value       = local.path_arn
}

output "owner_parameter_names" {
  description = "SecureString parameters the owner uploads with infra/scripts/put-parameters.sh."
  value       = [for name in local.owner_names : "${local.path}/${name}"]
}

output "infra_parameter_names" {
  description = "Plain String parameters OpenTofu writes from its own outputs."
  value       = [for name in local.infra_names : "${local.path}/${name}"]
}

output "deploy_parameter_names" {
  description = "Parameters under /motionile-deploy/<env>/; the SecureString ones are encrypted with the deploy-parameter key, which only the deploy roles may decrypt, and the instance role is denied their path explicitly."
  value       = [for name in local.deploy_names : "${local.deploy_path}/${name}"]
}

output "deploy_parameter_arns" {
  description = "ARNs of the deploy-only parameters, the encryption context of the deploy-parameter key."
  value       = local.deploy_arns
}

output "deploy_parameter_arns_by_name" {
  description = "ARNs of the deploy-only parameters keyed by name, so each deploy role reads only the ones it needs."
  value       = { for name in local.deploy_names : name => "${local.arn_prefix}${local.deploy_path}/${name}" }
}

output "required_parameter_names" {
  description = "Parameters render-env.sh refuses to run without."
  value       = [for name in local.required_names : "${local.path}/${name}"]
}
