output "dns_name" {
  description = "DNS name of the load balancer that the api and mcp records point to, null while the edge is disabled."
  value       = var.enabled ? aws_lb.this[0].dns_name : null
}

output "zone_id" {
  description = "Route 53 zone ID of the load balancer for alias records, null while the edge is disabled."
  value       = var.enabled ? aws_lb.this[0].zone_id : null
}

output "arn_suffix" {
  description = "ARN suffix of the load balancer, the LoadBalancer dimension of AWS/ApplicationELB metrics, null while the edge is disabled."
  value       = var.enabled ? aws_lb.this[0].arn_suffix : null
}

output "target_group_arn_suffixes" {
  description = "ARN suffixes of the api and mcp target groups, the TargetGroup dimension of AWS/ApplicationELB metrics."
  value       = { for key, target_group in aws_lb_target_group.this : key => target_group.arn_suffix }
}

output "security_group_id" {
  description = "Security group of the load balancer, null while the edge is disabled."
  value       = var.enabled ? aws_security_group.load_balancer[0].id : null
}

output "certificate_validation_records" {
  description = "DNS records that validate the API and MCP certificate, keyed by a stable label; they exist before enabled is true."
  value = {
    for host in local.host_names :
    "${replace(host, ".", "-")}-certificate-validation" => {
      name  = one([for option in aws_acm_certificate.hosts.domain_validation_options : option.resource_record_name if option.domain_name == host])
      type  = one([for option in aws_acm_certificate.hosts.domain_validation_options : option.resource_record_type if option.domain_name == host])
      value = one([for option in aws_acm_certificate.hosts.domain_validation_options : option.resource_record_value if option.domain_name == host])
    }
  }
}
