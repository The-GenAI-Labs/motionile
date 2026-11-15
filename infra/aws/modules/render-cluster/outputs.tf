output "cluster_name" {
  description = "Name of the render cluster."
  value       = aws_ecs_cluster.this.name
}

output "cluster_arn" {
  description = "ARN of the render cluster."
  value       = aws_ecs_cluster.this.arn
}

output "service_name" {
  description = "Name of the render service."
  value       = aws_ecs_service.render.name
}

output "service_arn" {
  description = "ARN of the render service, which the deploy role may update."
  value       = aws_ecs_service.render.id
}

output "task_family" {
  description = "Task definition family that deployments register revisions of."
  value       = aws_ecs_task_definition.render.family
}

output "container_name" {
  description = "Name of the render container in the task definition."
  value       = local.container_name
}

output "task_role_arn" {
  description = "Role of the render task: its media prefixes and the signing key only."
  value       = aws_iam_role.task.arn
}

output "execution_role_arn" {
  description = "Role the ECS agent uses to pull the image, write logs and read the render secrets."
  value       = aws_iam_role.execution.arn
}

output "task_security_group_id" {
  description = "Security group of the render tasks, the egress allowlist."
  value       = aws_security_group.task.id
}

output "autoscaling_group_name" {
  description = "Auto Scaling group of the render hosts."
  value       = aws_autoscaling_group.hosts.name
}

output "scale_out_policy_arn" {
  description = "Step scaling policy that the render backlog alarm invokes."
  value       = aws_appautoscaling_policy.scale_out.arn
}

output "scale_in_policy_arn" {
  description = "Step scaling policy that the render idle alarm invokes."
  value       = aws_appautoscaling_policy.scale_in.arn
}
