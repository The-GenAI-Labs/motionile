data "aws_region" "current" {}

data "aws_caller_identity" "current" {}

data "aws_partition" "current" {}

data "aws_ssm_parameter" "ecs_ami" {
  name = "/aws/service/ecs/optimized-ami/amazon-linux-2023/recommended/image_id"
}

locals {
  region             = data.aws_region.current.region
  account_id         = data.aws_caller_identity.current.account_id
  partition          = data.aws_partition.current.partition
  cluster_name       = "${var.name}-render"
  container_name     = "worker-render"
  cluster_arn        = "arn:${local.partition}:ecs:${local.region}:${local.account_id}:cluster/${local.cluster_name}"
  container_instance = "arn:${local.partition}:ecs:${local.region}:${local.account_id}:container-instance/${local.cluster_name}/*"
  parameter_arns     = { for variable_name, parameter_name in var.secret_parameters : variable_name => "${var.parameter_path_arn}/${parameter_name}" }
  media_objects_arn  = "${var.media_bucket_arn}/"

  task_egress = merge(
    {
      s3-gateway = {
        description                  = "S3 through the gateway endpoint"
        port                         = 443
        cidr_ipv4                    = null
        prefix_list_id               = var.s3_prefix_list_id
        referenced_security_group_id = null
      }
      aws-endpoints = {
        description                  = "KMS, SSM, ECR, CloudWatch Logs and monitoring through the interface endpoints"
        port                         = 443
        cidr_ipv4                    = null
        prefix_list_id               = null
        referenced_security_group_id = var.endpoint_security_group_id
      }
      cache = {
        description                  = "TLS Redis protocol to ElastiCache"
        port                         = var.cache_port
        cidr_ipv4                    = null
        prefix_list_id               = null
        referenced_security_group_id = var.cache_security_group_id
      }
    },
    var.database_in_vpc ? {
      database = {
        description                  = "PostgreSQL to RDS in the VPC"
        port                         = var.postgres_port
        cidr_ipv4                    = null
        prefix_list_id               = null
        referenced_security_group_id = var.database_security_group_id
      }
    } : {},
    {
      for cidr in var.postgres_egress_cidrs : "postgres-${cidr}" => {
        description                  = "PostgreSQL to the managed database"
        port                         = var.postgres_port
        cidr_ipv4                    = cidr
        prefix_list_id               = null
        referenced_security_group_id = null
      }
    },
    {
      for prefix_list in var.postgres_egress_prefix_list_ids : "postgres-${prefix_list}" => {
        description                  = "PostgreSQL to the managed database"
        port                         = var.postgres_port
        cidr_ipv4                    = null
        prefix_list_id               = prefix_list
        referenced_security_group_id = null
      }
    },
    {
      for cidr in var.https_egress_cidrs : "https-${cidr}" => {
        description                  = "HTTPS to an allowlisted provider or the timestamp authority"
        port                         = 443
        cidr_ipv4                    = cidr
        prefix_list_id               = null
        referenced_security_group_id = null
      }
    },
    {
      for prefix_list in var.https_egress_prefix_list_ids : "https-${prefix_list}" => {
        description                  = "HTTPS to an allowlisted provider or the timestamp authority"
        port                         = 443
        cidr_ipv4                    = null
        prefix_list_id               = prefix_list
        referenced_security_group_id = null
      }
    },
  )

  host_egress = {
    s3-gateway = {
      description                  = "Image layers from S3 through the gateway endpoint"
      prefix_list_id               = var.s3_prefix_list_id
      referenced_security_group_id = null
    }
    aws-endpoints = {
      description                  = "ECS agent, ECR, SSM and CloudWatch Logs through the interface endpoints"
      prefix_list_id               = null
      referenced_security_group_id = var.endpoint_security_group_id
    }
  }

  container_environment = merge(var.environment_variables, {
    APP_ROLE              = "render_worker"
    HOME                  = "/tmp"
    RENDER_WORK_DIRECTORY = "/work"
    RELEASE_VERSION       = var.release_version
  })

  container_definition = {
    name                   = local.container_name
    image                  = "${var.image_repository_url}:${var.image_tag}"
    essential              = true
    user                   = "10001:10001"
    readonlyRootFilesystem = true
    privileged             = false
    dockerSecurityOptions  = ["no-new-privileges"]
    memory                 = var.task_memory_mb
    stopTimeout            = var.stop_timeout_seconds
    command = [
      "procrastinate",
      "--app=motionile.entrypoints.worker.app",
      "worker",
      "--queues=render",
      "--concurrency=1",
      "--shutdown-graceful-timeout=${var.stop_timeout_seconds - 30}",
    ]
    environment = [for key in sort(keys(local.container_environment)) : { name = key, value = local.container_environment[key] }]
    secrets     = [for key in sort(keys(local.parameter_arns)) : { name = key, valueFrom = local.parameter_arns[key] }]
    linuxParameters = {
      initProcessEnabled = true
      sharedMemorySize   = var.shared_memory_mb
      maxSwap            = 0
      capabilities = {
        add  = ["SYS_CHROOT"]
        drop = ["ALL"]
      }
      tmpfs = [
        {
          containerPath = "/tmp"
          size          = 512
          mountOptions  = ["nosuid", "nodev", "mode=1777"]
        },
        {
          containerPath = "/work"
          size          = var.work_tmpfs_mb
          mountOptions  = ["nosuid", "nodev", "mode=0700", "uid=10001", "gid=10001"]
        },
      ]
    }
    ulimits = [
      {
        name      = "nproc"
        softLimit = 1024
        hardLimit = 1024
      },
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-region        = local.region
        awslogs-group         = var.log_group_name
        awslogs-stream-prefix = "containers/render"
        awslogs-create-group  = "false"
        mode                  = "non-blocking"
        max-buffer-size       = "4m"
      }
    }
  }
}

resource "aws_ecs_cluster" "this" {
  name = local.cluster_name

  setting {
    name  = "containerInsights"
    value = var.container_insights
  }
}

resource "aws_security_group" "host" {
  name        = "${var.name}-render-host"
  description = "ECS container instances of ${local.cluster_name}; no ingress"
  vpc_id      = var.vpc_id

  tags = {
    Name = "${var.name}-render-host"
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_egress_rule" "host" {
  for_each = local.host_egress

  security_group_id            = aws_security_group.host.id
  description                  = each.value.description
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
  prefix_list_id               = each.value.prefix_list_id
  referenced_security_group_id = each.value.referenced_security_group_id
}

resource "aws_security_group" "task" {
  name        = "${var.name}-render-task"
  description = "Render tasks of ${local.cluster_name}: no ingress, egress only to the allowlist"
  vpc_id      = var.vpc_id

  tags = {
    Name = "${var.name}-render-task"
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_egress_rule" "task" {
  for_each = local.task_egress

  security_group_id            = aws_security_group.task.id
  description                  = each.value.description
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
  cidr_ipv4                    = each.value.cidr_ipv4
  prefix_list_id               = each.value.prefix_list_id
  referenced_security_group_id = each.value.referenced_security_group_id
}

resource "aws_vpc_security_group_ingress_rule" "database_from_tasks" {
  count = var.database_in_vpc ? 1 : 0

  security_group_id            = var.database_security_group_id
  description                  = "PostgreSQL from the render tasks"
  ip_protocol                  = "tcp"
  from_port                    = var.postgres_port
  to_port                      = var.postgres_port
  referenced_security_group_id = aws_security_group.task.id
}

data "aws_iam_policy_document" "host_assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "host" {
  name               = "${var.name}-render-host"
  description        = "ECS container instances of ${local.cluster_name}; the agent only, never the render task"
  assume_role_policy = data.aws_iam_policy_document.host_assume.json
}

data "aws_iam_policy_document" "host" {
  statement {
    sid = "RegisterWithTheRenderCluster"
    actions = [
      "ecs:RegisterContainerInstance",
      "ecs:DeregisterContainerInstance",
      "ecs:Submit*",
    ]
    resources = [local.cluster_arn]
  }

  statement {
    sid = "ContainerInstanceSessions"
    actions = [
      "ecs:Poll",
      "ecs:StartTelemetrySession",
      "ecs:UpdateContainerInstancesState",
    ]
    resources = [local.container_instance]

    condition {
      test     = "ArnEquals"
      variable = "ecs:cluster"
      values   = [local.cluster_arn]
    }
  }

  statement {
    sid       = "DiscoverAgentEndpoints"
    actions   = ["ecs:DiscoverPollEndpoint"]
    resources = ["*"]
  }

  statement {
    sid       = "TagOnRegistration"
    actions   = ["ecs:TagResource"]
    resources = [local.cluster_arn, local.container_instance]

    condition {
      test     = "StringEquals"
      variable = "ecs:CreateAction"
      values   = ["RegisterContainerInstance"]
    }
  }
}

resource "aws_iam_role_policy" "host" {
  name   = "ecs-agent"
  role   = aws_iam_role.host.id
  policy = data.aws_iam_policy_document.host.json
}

resource "aws_iam_instance_profile" "host" {
  name = "${var.name}-render-host"
  role = aws_iam_role.host.name
}

data "aws_iam_policy_document" "task_assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }

    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:${local.partition}:ecs:${local.region}:${local.account_id}:*"]
    }
  }
}

resource "aws_iam_role" "execution" {
  name               = "${var.name}-render-execution"
  description        = "Pulls the worker image, writes render logs and reads the render secrets of ${local.cluster_name}"
  assume_role_policy = data.aws_iam_policy_document.task_assume.json
}

data "aws_iam_policy_document" "execution" {
  statement {
    sid       = "EcrAuthorization"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid = "PullTheWorkerImage"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:GetDownloadUrlForLayer",
    ]
    resources = [var.image_repository_arn]
  }

  statement {
    sid       = "WriteRenderLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${var.log_group_arn}:log-stream:containers/render/*"]
  }

  statement {
    sid       = "ReadRenderSecrets"
    actions   = ["ssm:GetParameters"]
    resources = values(local.parameter_arns)
  }

  statement {
    sid       = "DecryptRenderSecrets"
    actions   = ["kms:Decrypt"]
    resources = ["arn:${local.partition}:kms:${local.region}:${local.account_id}:key/*"]

    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["ssm.${local.region}.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "kms:EncryptionContext:PARAMETER_ARN"
      values   = values(local.parameter_arns)
    }
  }
}

resource "aws_iam_role_policy" "execution" {
  name   = "render-execution"
  role   = aws_iam_role.execution.id
  policy = data.aws_iam_policy_document.execution.json
}

resource "aws_iam_role" "task" {
  name               = "${var.name}-render-task"
  description        = "The render worker of ${local.cluster_name}: its media prefixes and the content credentials key only"
  assume_role_policy = data.aws_iam_policy_document.task_assume.json
}

data "aws_iam_policy_document" "task" {
  statement {
    sid       = "ListRenderPrefixes"
    actions   = ["s3:ListBucket"]
    resources = [var.media_bucket_arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = [for prefix in concat(var.read_write_prefixes, var.read_only_prefixes) : "${prefix}*"]
    }
  }

  statement {
    sid = "ReadWriteRenderObjects"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
      "s3:DeleteObject",
      "s3:AbortMultipartUpload",
      "s3:ListMultipartUploadParts",
    ]
    resources = [for prefix in var.read_write_prefixes : "${local.media_objects_arn}${prefix}*"]
  }

  statement {
    sid       = "ReadRenderInputs"
    actions   = ["s3:GetObject"]
    resources = [for prefix in var.read_only_prefixes : "${local.media_objects_arn}${prefix}*"]
  }

  statement {
    sid       = "SignContentCredentials"
    actions   = ["kms:Sign"]
    resources = [var.signing_key_arn]

    condition {
      test     = "StringEquals"
      variable = "kms:SigningAlgorithm"
      values   = ["ECDSA_SHA_256"]
    }

    condition {
      test     = "StringEquals"
      variable = "kms:MessageType"
      values   = ["DIGEST"]
    }
  }

  statement {
    sid       = "ReadContentCredentialsPublicKey"
    actions   = ["kms:GetPublicKey"]
    resources = [var.signing_key_arn]
  }
}

resource "aws_iam_role_policy" "task" {
  name   = "render-task"
  role   = aws_iam_role.task.id
  policy = data.aws_iam_policy_document.task.json
}

resource "aws_launch_template" "host" {
  name_prefix            = "${var.name}-render-"
  description            = "ECS-optimized Amazon Linux 2023 hosts of ${local.cluster_name}"
  image_id               = data.aws_ssm_parameter.ecs_ami.insecure_value
  instance_type          = var.instance_type
  ebs_optimized          = true
  update_default_version = true
  vpc_security_group_ids = [aws_security_group.host.id]

  user_data = base64gzip(templatefile("${path.module}/templates/render-host.yaml.tftpl", {
    cluster_name           = local.cluster_name
    stop_timeout_seconds   = var.stop_timeout_seconds
    seccomp_profile_base64 = base64encode(var.seccomp_profile)
  }))

  iam_instance_profile {
    arn = aws_iam_instance_profile.host.arn
  }

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
    instance_metadata_tags      = "disabled"
  }

  monitoring {
    enabled = true
  }

  block_device_mappings {
    device_name = "/dev/xvda"

    ebs {
      volume_size           = var.root_volume_size_gb
      volume_type           = "gp3"
      encrypted             = true
      delete_on_termination = true
    }
  }

  tag_specifications {
    resource_type = "instance"

    tags = {
      Name = "${var.name}-render"
    }
  }

  tag_specifications {
    resource_type = "volume"

    tags = {
      Name = "${var.name}-render-root"
    }
  }
}

resource "aws_autoscaling_group" "hosts" {
  name                  = "${var.name}-render"
  min_size              = 0
  max_size              = var.max_tasks
  vpc_zone_identifier   = var.subnet_ids
  protect_from_scale_in = true
  health_check_type     = "EC2"
  force_delete          = true

  launch_template {
    id      = aws_launch_template.host.id
    version = "$Latest"
  }

  tag {
    key                 = "AmazonECSManaged"
    value               = "true"
    propagate_at_launch = true
  }

  tag {
    key                 = "Name"
    value               = "${var.name}-render"
    propagate_at_launch = true
  }

  lifecycle {
    ignore_changes = [desired_capacity]
  }
}

resource "aws_ecs_capacity_provider" "hosts" {
  name = "${var.name}-render"

  auto_scaling_group_provider {
    auto_scaling_group_arn         = aws_autoscaling_group.hosts.arn
    managed_termination_protection = "ENABLED"
    managed_draining               = "ENABLED"

    managed_scaling {
      status                    = "ENABLED"
      target_capacity           = 100
      minimum_scaling_step_size = 1
      maximum_scaling_step_size = var.max_tasks
      instance_warmup_period    = var.instance_warmup_seconds
    }
  }
}

resource "aws_ecs_cluster_capacity_providers" "this" {
  cluster_name       = aws_ecs_cluster.this.name
  capacity_providers = [aws_ecs_capacity_provider.hosts.name]

  default_capacity_provider_strategy {
    capacity_provider = aws_ecs_capacity_provider.hosts.name
    weight            = 1
    base              = 0
  }
}

resource "aws_ecs_task_definition" "render" {
  family                   = local.cluster_name
  network_mode             = "awsvpc"
  requires_compatibilities = ["EC2"]
  memory                   = tostring(var.task_memory_mb)
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  container_definitions    = jsonencode([local.container_definition])
  skip_destroy             = true

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }
}

resource "aws_ecs_service" "render" {
  name                               = local.cluster_name
  cluster                            = aws_ecs_cluster.this.id
  task_definition                    = aws_ecs_task_definition.render.arn
  desired_count                      = var.min_tasks
  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200
  enable_ecs_managed_tags            = true
  propagate_tags                     = "SERVICE"
  wait_for_steady_state              = false

  capacity_provider_strategy {
    capacity_provider = aws_ecs_capacity_provider.hosts.name
    weight            = 1
    base              = 0
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = var.subnet_ids
    security_groups  = [aws_security_group.task.id]
    assign_public_ip = false
  }

  placement_constraints {
    type = "distinctInstance"
  }

  lifecycle {
    ignore_changes = [desired_count, task_definition]
  }

  depends_on = [aws_ecs_cluster_capacity_providers.this, aws_iam_role_policy.execution, aws_iam_role_policy.task]
}

resource "aws_appautoscaling_target" "render" {
  service_namespace  = "ecs"
  resource_id        = "service/${aws_ecs_cluster.this.name}/${aws_ecs_service.render.name}"
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = var.min_tasks
  max_capacity       = var.max_tasks
}

resource "aws_appautoscaling_policy" "scale_out" {
  name               = "${local.cluster_name}-scale-out"
  policy_type        = "StepScaling"
  service_namespace  = aws_appautoscaling_target.render.service_namespace
  resource_id        = aws_appautoscaling_target.render.resource_id
  scalable_dimension = aws_appautoscaling_target.render.scalable_dimension

  step_scaling_policy_configuration {
    adjustment_type         = "ChangeInCapacity"
    cooldown                = var.scale_out_cooldown_seconds
    metric_aggregation_type = "Maximum"

    step_adjustment {
      metric_interval_lower_bound = 0
      metric_interval_upper_bound = 3
      scaling_adjustment          = 1
    }

    step_adjustment {
      metric_interval_lower_bound = 3
      metric_interval_upper_bound = 8
      scaling_adjustment          = 2
    }

    step_adjustment {
      metric_interval_lower_bound = 8
      scaling_adjustment          = 4
    }
  }
}

resource "aws_appautoscaling_policy" "scale_in" {
  name               = "${local.cluster_name}-scale-in"
  policy_type        = "StepScaling"
  service_namespace  = aws_appautoscaling_target.render.service_namespace
  resource_id        = aws_appautoscaling_target.render.resource_id
  scalable_dimension = aws_appautoscaling_target.render.scalable_dimension

  step_scaling_policy_configuration {
    adjustment_type         = "ExactCapacity"
    cooldown                = var.scale_in_cooldown_seconds
    metric_aggregation_type = "Maximum"

    step_adjustment {
      metric_interval_upper_bound = 0
      scaling_adjustment          = var.min_tasks
    }
  }
}
