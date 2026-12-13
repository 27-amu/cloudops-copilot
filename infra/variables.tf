variable "region" {
  type    = string
  default = "us-east-1"
}

variable "image_tag" {
  type    = string
  default = "latest"
}

variable "allowed_cidr" {
  type        = string
  description = "Your IP in CIDR form (e.g. 203.0.113.7/32). Only this address can open the dashboard."
}

variable "data_source" {
  type        = string
  default     = "synthetic"
  description = "synthetic, or aws to read your CloudWatch metrics (edit metrics.yaml) and Cost Explorer data."
}

variable "bedrock_chat_model" {
  type    = string
  default = "amazon.nova-lite-v1:0"
}

variable "alert_email" {
  type    = string
  default = ""
}
