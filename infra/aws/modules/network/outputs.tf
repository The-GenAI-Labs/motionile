output "vpc_id" {
  description = "ID of the VPC."
  value       = aws_vpc.this.id
}

output "vpc_cidr" {
  description = "CIDR block of the VPC."
  value       = aws_vpc.this.cidr_block
}

output "public_subnet_ids" {
  description = "Public subnet IDs ordered by availability zone."
  value       = [for zone in local.zones : aws_subnet.public[zone].id]
}

output "private_subnet_ids" {
  description = "Private subnet IDs ordered by availability zone, reserved for RDS, ElastiCache and ECS."
  value       = [for zone in local.zones : aws_subnet.private[zone].id]
}

output "s3_endpoint_id" {
  description = "ID of the S3 gateway endpoint."
  value       = aws_vpc_endpoint.s3.id
}

output "s3_prefix_list_id" {
  description = "Prefix list of the S3 gateway endpoint, used in security group egress rules."
  value       = aws_vpc_endpoint.s3.prefix_list_id
}

output "endpoint_security_group_id" {
  description = "Security group of the interface VPC endpoints, null while they are disabled."
  value       = var.interface_endpoints_enabled ? aws_security_group.endpoints[0].id : null
}

output "interface_endpoint_ids" {
  description = "Interface VPC endpoint IDs keyed by service suffix."
  value       = { for service, endpoint in aws_vpc_endpoint.interface : service => endpoint.id }
}

output "nat_public_ip" {
  description = "Public IP of the NAT gateway that private subnets reach the internet from, null while it is disabled."
  value       = var.nat_gateway_enabled ? aws_eip.nat[0].public_ip : null
}

output "dns_query_log_group_name" {
  description = "CloudWatch log group of the Route 53 Resolver query logs, null while DNS query logging is disabled."
  value       = var.dns_query_logging_enabled ? aws_cloudwatch_log_group.dns_queries[0].name : null
}
