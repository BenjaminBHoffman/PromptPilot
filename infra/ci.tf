# CI/CD resources (Owner: Charlie, reviewed by Ben. Plan: Step 1.8)
#
# - ECR repository "promptpilot-router", lifecycle policy keeping the last 10 images
# - GitHub OIDC provider (token.actions.githubusercontent.com)
# - Deploy role trusted only for this repository on refs/heads/main:
#   ECR push on the router repo (GetAuthorizationToken on *), Lambda UpdateFunctionCode/GetFunction
#   on the Router, S3 put/delete/list on the site bucket, CloudFront CreateInvalidation
