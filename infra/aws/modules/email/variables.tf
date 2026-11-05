variable "name" {
  description = "Prefix for resource names, for example motionile-staging."
  type        = string
}

variable "domain" {
  description = "Domain mail is sent from, for example motionile.com."
  type        = string
}

variable "mail_from_subdomain" {
  description = "Subdomain used as the custom MAIL FROM domain."
  type        = string
  default     = "mail"
}

variable "kms_key_arn" {
  description = "Customer managed key that encrypts the feedback topic."
  type        = string
}

variable "feedback_webhook_url" {
  description = "HTTPS endpoint of the API that verifies and processes SES bounce and complaint notifications."
  type        = string

  validation {
    condition     = startswith(var.feedback_webhook_url, "https://")
    error_message = "feedback_webhook_url must be an https URL."
  }
}

variable "feedback_webhook_enabled" {
  description = "Subscribe the API endpoint to the feedback topic; enable after the API with SES_NOTIFICATIONS_TOPIC_ARN is deployed, because the endpoint confirms the subscription itself."
  type        = bool
  default     = false
}
