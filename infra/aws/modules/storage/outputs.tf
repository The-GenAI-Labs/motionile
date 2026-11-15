output "media_bucket_name" {
  description = "Name of the private media bucket."
  value       = aws_s3_bucket.this["media"].bucket
}

output "media_bucket_arn" {
  description = "ARN of the media bucket."
  value       = aws_s3_bucket.this["media"].arn
}

output "media_bucket_regional_domain_name" {
  description = "Regional domain name of the media bucket, used as the CloudFront origin."
  value       = aws_s3_bucket.this["media"].bucket_regional_domain_name
}

output "backup_bucket_name" {
  description = "Name of the backup bucket."
  value       = aws_s3_bucket.this["backup"].bucket
}

output "backup_bucket_arn" {
  description = "ARN of the backup bucket."
  value       = aws_s3_bucket.this["backup"].arn
}

output "load_balancer_log_bucket_name" {
  description = "Name of the private bucket that receives the load balancer access logs; available once its delivery policy exists."
  value       = aws_s3_bucket.this["load_balancer_logs"].bucket

  depends_on = [aws_s3_bucket_policy.load_balancer_logs]
}

output "load_balancer_log_bucket_arn" {
  description = "ARN of the load balancer access log bucket."
  value       = aws_s3_bucket.this["load_balancer_logs"].arn
}

output "load_balancer_log_prefix" {
  description = "Key prefix under which Elastic Load Balancing writes access logs."
  value       = var.load_balancer_log_prefix
}
