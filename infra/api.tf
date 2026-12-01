# HTTP API (Owner: Ben. Plan: Steps 1.4 and 1.5)
#
# - HTTP API with a JWT authorizer pointing at the Cognito user pool
# - POST /prompts and POST /prompts/{id}/runs: SQS-SendMessage integrations
#   (message attributes: type, userSub from ${context.authorizer.claims.sub}, promptId)
# - GET /prompts, GET /prompts/{id}, GET /models, GET /health: read Lambda (zip via archive_file)
# - Default route throttling (about 5 requests/second, burst 10)
