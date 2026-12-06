# Phase 1 smoke test for PromptPilot.
# Save as scripts\phase1-smoke-test.ps1 in the repo, then from the repo root:
#   $env:AWS_PROFILE = "promptpilot"
#   .\scripts\phase1-smoke-test.ps1 -UserA "you+a@pitt.edu" -UserB "you+b@pitt.edu" -Password "Test-Pass-2026!"
# Creates and confirms the two test users if they don't exist yet.
# The password needs upper, lower, number, and symbol, and no commas.
# Phase 5: the two recommendation checks accept any catalog model, because the
# agent (not the Phase 1 hard-coded rules) picks the model now.

param(
    [Parameter(Mandatory = $true)] [string]$UserA,
    [Parameter(Mandatory = $true)] [string]$UserB,
    [Parameter(Mandatory = $true)] [string]$Password
)

$ErrorActionPreference = "Continue"
$script:pass = 0
$script:fail = 0

# ---------- Terraform outputs ----------
Push-Location (Join-Path $PSScriptRoot "..\infra")
$pool   = terraform output -raw cognito_user_pool_id
$client = terraform output -raw cognito_client_id
$api    = (terraform output -raw api_url).TrimEnd('/')
Pop-Location
if (-not $api) { Write-Host "Could not read terraform outputs. Run terraform apply first." -ForegroundColor Red; exit 1 }
Write-Host "API: $api`n"

# ---------- Helpers ----------
function New-Ulid {
    $alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    $ms = [long][DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
    $time = ""
    for ($i = 0; $i -lt 10; $i++) {
        $time = [string]$alphabet[[int]($ms % 32)] + $time
        $ms = [long][math]::Floor($ms / 32)
    }
    $rand = -join (1..16 | ForEach-Object { [string]$alphabet[(Get-Random -Maximum 32)] })
    return $time + $rand
}

function Get-Token([string]$User) {
    aws cognito-idp sign-up --client-id $client --username $User --password $Password 2>$null | Out-Null
    aws cognito-idp admin-confirm-sign-up --user-pool-id $pool --username $User 2>$null | Out-Null
    return aws cognito-idp initiate-auth --auth-flow USER_PASSWORD_AUTH --client-id $client `
        --auth-parameters "USERNAME=$User,PASSWORD=$Password" `
        --query AuthenticationResult.AccessToken --output text
}

function Call([string]$Method, [string]$Path, [string]$Token, $Body) {
    $headers = @{}
    if ($Token) { $headers.Authorization = "Bearer $Token" }
    $params = @{ Method = $Method; Uri = "$api$Path"; Headers = $headers; UseBasicParsing = $true }
    if ($Body) { $params.Body = ($Body | ConvertTo-Json -Compress); $params.ContentType = "application/json" }
    try {
        $r = Invoke-WebRequest @params
    } catch {
        $code = 0
        if ($_.Exception.PSObject.Properties["Response"] -and $_.Exception.Response) {
            $code = [int]$_.Exception.Response.StatusCode
        }
        return [pscustomobject]@{ Status = $code; Json = $null }
    }
    # POST goes straight to SQS, which may answer in XML rather than JSON.
    $json = $null
    if ($r.Content) {
        try { $json = $r.Content | ConvertFrom-Json } catch { $json = $null }
    }
    return [pscustomobject]@{ Status = [int]$r.StatusCode; Json = $json }
}

function Wait-Prompt([string]$Id, [string]$Token) {
    $r = $null
    for ($i = 0; $i -lt 15; $i++) {
        $r = Call "GET" "/prompts/$Id" $Token $null
        if ($r.Status -eq 200 -and ($r.Json.status -in @("RECOMMENDED", "FAILED"))) { return $r }
        Start-Sleep -Seconds 2
    }
    return $r
}

function Check([string]$Name, [bool]$Ok, [string]$Detail = "") {
    if ($Ok) { Write-Host "PASS  $Name" -ForegroundColor Green; $script:pass++ }
    else     { Write-Host "FAIL  $Name  $Detail" -ForegroundColor Red; $script:fail++ }
}

# ---------- Tokens ----------
$tokenA = Get-Token $UserA
$tokenB = Get-Token $UserB
Check "got a token for user A" ([bool]$tokenA -and $tokenA -ne "None")
Check "got a token for user B" ([bool]$tokenB -and $tokenB -ne "None")

# ---------- Public and auth checks ----------
$r = Call "GET" "/health" $null $null
Check "GET /health without a token returns 200" ($r.Status -eq 200) "got $($r.Status)"

$r = Call "GET" "/prompts" $null $null
Check "GET /prompts without a token returns 401" ($r.Status -eq 401) "got $($r.Status)"

$r = Call "GET" "/models" $tokenA $null
Check "GET /models returns the 5 catalog models" ($r.Status -eq 200 -and @($r.Json.models).Count -eq 5) "got $($r.Status), $(@($r.Json.models).Count) models"
$catalog = @($r.Json.models | ForEach-Object { $_.modelId })

# ---------- Happy path ----------
$idOk = New-Ulid
$r = Call "POST" "/prompts" $tokenA @{ promptId = $idOk; text = "Summarize this paragraph in two sentences."; preference = "cheapest" }
Check "POST /prompts is accepted" ($r.Status -eq 200) "got $($r.Status)"
$r = Wait-Prompt $idOk $tokenA
Check "prompt reaches RECOMMENDED" ($r.Json.status -eq "RECOMMENDED") "status: $($r.Json.status). If it stays 404, check the Router log for hasUserSub."
$rec = $r.Json.recommendation
Check "the recommendation is a catalog model with a reason and two alternatives" (($catalog -contains $rec.modelId) -and [bool]$rec.reason -and @($rec.alternatives).Count -eq 2) "got $($rec.modelId)"

$idCode = New-Ulid
Call "POST" "/prompts" $tokenA @{ promptId = $idCode; text = "Why does this python function throw an error?"; preference = "balanced" } | Out-Null
$r = Wait-Prompt $idCode $tokenA
Check "coding prompt is RECOMMENDED with the agent's steps saved" ($r.Json.status -eq "RECOMMENDED" -and [bool]$r.Json.agentTrace) "status: $($r.Json.status)"

# ---------- Security ----------
$idSpoof = New-Ulid
Call "POST" "/prompts" $tokenA @{ promptId = $idSpoof; text = "Hello"; preference = "fastest"; userSub = "someone-else" } | Out-Null
$r = Wait-Prompt $idSpoof $tokenA
Check "a userSub in the body is ignored (prompt saved under the real caller)" ($r.Json.status -eq "RECOMMENDED") "status: $($r.Json.status)"

$r = Call "GET" "/prompts/$idOk" $tokenB $null
Check "user B gets 404 for user A's prompt" ($r.Status -eq 404) "got $($r.Status)"

$r = Call "GET" "/prompts" $tokenB $null
$bIds = @($r.Json.prompts | ForEach-Object { $_.promptId })
Check "user B's history doesn't include user A's prompts" (-not ($bIds -contains $idOk)) ""

# ---------- Validation and duplicates ----------
$idBad = New-Ulid
Call "POST" "/prompts" $tokenA @{ promptId = $idBad; text = "Hello"; preference = "free" } | Out-Null
$r = Wait-Prompt $idBad $tokenA
Check "invalid preference is saved as FAILED with an error" ($r.Json.status -eq "FAILED" -and $r.Json.error) "status: $($r.Json.status)"

$idDup = New-Ulid
$dupBody = @{ promptId = $idDup; text = "Say hi"; preference = "cheapest" }
Call "POST" "/prompts" $tokenA $dupBody | Out-Null
Call "POST" "/prompts" $tokenA $dupBody | Out-Null
$r = Wait-Prompt $idDup $tokenA
Start-Sleep -Seconds 3
$list = Call "GET" "/prompts" $tokenA $null
$dupCount = @($list.Json.prompts | Where-Object { $_.promptId -eq $idDup }).Count
Check "sending the same prompt twice stores it once" ($r.Json.status -eq "RECOMMENDED" -and $dupCount -eq 1) "status: $($r.Json.status), copies: $dupCount"

$r = Call "GET" "/prompts" $tokenA $null
$aIds = @($r.Json.prompts | ForEach-Object { $_.promptId })
Check "user A's history lists the new prompts, newest first" ($aIds.Count -ge 2 -and $aIds[0] -gt $aIds[1]) ""

# ---------- Summary ----------
Write-Host ""
Write-Host "$script:pass passed, $script:fail failed"
Write-Host "Router log: aws logs tail /aws/lambda/promptpilot-router --since 10m"
if ($script:fail -gt 0) { exit 1 }
