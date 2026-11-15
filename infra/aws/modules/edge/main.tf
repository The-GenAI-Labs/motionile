locals {
  host_names = [var.api_domain, var.mcp_domain]
  enabled    = var.enabled ? 1 : 0
  upstreams = var.enabled ? {
    api = {
      host        = var.api_domain
      port        = var.api_target_port
      health_path = "/health/ready"
      priority    = 10
    }
    mcp = {
      host        = var.mcp_domain
      port        = var.mcp_target_port
      health_path = "/health/live"
      priority    = 20
    }
  } : {}
  public_listeners = var.enabled ? {
    http-ipv4  = { port = 80, cidr_ipv4 = "0.0.0.0/0", cidr_ipv6 = null }
    https-ipv4 = { port = 443, cidr_ipv4 = "0.0.0.0/0", cidr_ipv6 = null }
    http-ipv6  = { port = 80, cidr_ipv4 = null, cidr_ipv6 = "::/0" }
    https-ipv6 = { port = 443, cidr_ipv4 = null, cidr_ipv6 = "::/0" }
  } : {}
}

resource "aws_acm_certificate" "hosts" {
  domain_name               = var.api_domain
  subject_alternative_names = [var.mcp_domain]
  validation_method         = "DNS"

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_acm_certificate_validation" "hosts" {
  count = local.enabled

  certificate_arn = aws_acm_certificate.hosts.arn
}

resource "aws_security_group" "load_balancer" {
  count = local.enabled

  name        = "${var.name}-edge"
  description = "Public HTTP and HTTPS to the ${var.name} API and MCP load balancer"
  vpc_id      = var.vpc_id

  tags = {
    Name = "${var.name}-edge"
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "public" {
  for_each = local.public_listeners

  security_group_id = aws_security_group.load_balancer[0].id
  description       = "Public ${each.key}"
  ip_protocol       = "tcp"
  from_port         = each.value.port
  to_port           = each.value.port
  cidr_ipv4         = each.value.cidr_ipv4
  cidr_ipv6         = each.value.cidr_ipv6
}

resource "aws_vpc_security_group_egress_rule" "to_targets" {
  for_each = local.upstreams

  security_group_id            = aws_security_group.load_balancer[0].id
  description                  = "Caddy ${each.key} listener on the application instance"
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
  referenced_security_group_id = var.target_security_group_id
}

resource "aws_vpc_security_group_ingress_rule" "targets_from_load_balancer" {
  for_each = local.upstreams

  security_group_id            = var.target_security_group_id
  description                  = "Caddy ${each.key} listener from the load balancer only"
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
  referenced_security_group_id = aws_security_group.load_balancer[0].id
}

resource "aws_lb" "this" {
  count = local.enabled

  name                       = "${var.name}-edge"
  internal                   = false
  load_balancer_type         = "application"
  ip_address_type            = "ipv4"
  subnets                    = var.public_subnet_ids
  security_groups            = [aws_security_group.load_balancer[0].id]
  idle_timeout               = var.idle_timeout_seconds
  drop_invalid_header_fields = true
  enable_http2               = true
  enable_deletion_protection = var.deletion_protection
  desync_mitigation_mode     = "defensive"
  xff_header_processing_mode = "append"

  access_logs {
    bucket  = var.access_log_bucket_name
    prefix  = var.access_log_prefix
    enabled = true
  }

  tags = {
    Name = "${var.name}-edge"
  }
}

resource "aws_lb_target_group" "this" {
  for_each = local.upstreams

  name                 = "${var.name}-${each.key}"
  port                 = each.value.port
  protocol             = "HTTP"
  protocol_version     = "HTTP1"
  target_type          = "instance"
  vpc_id               = var.vpc_id
  deregistration_delay = var.deregistration_delay_seconds

  health_check {
    enabled             = true
    path                = each.value.health_path
    port                = "traffic-port"
    protocol            = "HTTP"
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = {
    Name = "${var.name}-${each.key}"
  }
}

resource "aws_lb_target_group_attachment" "this" {
  for_each = local.upstreams

  target_group_arn = aws_lb_target_group.this[each.key].arn
  target_id        = var.target_instance_id
  port             = each.value.port
}

resource "aws_lb_listener" "https" {
  count = local.enabled

  load_balancer_arn = aws_lb.this[0].arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = var.ssl_policy
  certificate_arn   = aws_acm_certificate_validation.hosts[0].certificate_arn

  routing_http_response_server_enabled = false

  default_action {
    type = "fixed-response"

    fixed_response {
      content_type = "text/plain"
      message_body = "Not found"
      status_code  = "404"
    }
  }
}

resource "aws_lb_listener_rule" "host" {
  for_each = local.upstreams

  listener_arn = aws_lb_listener.https[0].arn
  priority     = each.value.priority

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.this[each.key].arn
  }

  condition {
    host_header {
      values = [each.value.host]
    }
  }
}

resource "aws_lb_listener" "http" {
  count = local.enabled

  load_balancer_arn = aws_lb.this[0].arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type = "redirect"

    redirect {
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }
}

resource "aws_wafv2_web_acl_association" "this" {
  count = local.enabled

  resource_arn = aws_lb.this[0].arn
  web_acl_arn  = var.web_acl_arn
}
