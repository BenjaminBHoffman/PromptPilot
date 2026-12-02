variable "region" {
  description = "AWS region for every resource."
  type        = string
  default     = "us-east-1"
}

variable "project" {
  description = "Name prefix for resources."
  type        = string
  default     = "promptpilot"
}

variable "router_model_id" {
  description = "Bedrock model ID the router agent runs on."
  type        = string
  default     = "openai.gpt-oss-120b-1:0"
}

variable "alert_emails" {
  description = "Email addresses subscribed to the alarm SNS topic. Set in a git-ignored terraform.tfvars."
  type        = list(string)
  default     = []
}

variable "fault_inject" {
  description = "Dev-only fault injection for the Router: off, throw, or bad_model."
  type        = string
  default     = "off"

  validation {
    condition     = contains(["off", "throw", "bad_model"], var.fault_inject)
    error_message = "fault_inject must be off, throw, or bad_model."
  }
}

variable "github_repo" {
  description = "GitHub repository allowed to deploy, in the OIDC subject format GitHub sends: owner@ownerId/name@repoId."
  type        = string
  default     = "BenjaminBHoffman@146292726/PromptPilot@1478295272"
}
