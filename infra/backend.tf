terraform {
  backend "s3" {
    bucket       = "promptpilot-tfstate-261806339870"
    key          = "promptpilot/terraform.tfstate"
    region       = "us-east-1"
    use_lockfile = true
  }
}
