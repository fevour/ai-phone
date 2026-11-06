# Set the Twilio voice webhook without using the console UI.
#
# Run:
#   powershell -ExecutionPolicy Bypass -File "C:\Users\USER\Downloads\AI PHONE\server\set_twilio_webhook.ps1"
#
# It asks for your Account SID and Auth Token (the token is hidden and never
# leaves this window). Then it points every number you choose at the Render app.

param(
    [string]$AccountSid = "",
    [string]$PublicUrl = "https://ai-phone-call-ydzp.onrender.com/voice"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

Write-Host ""
Write-Host "=== AI PHONE - set the Twilio webhook ===" -ForegroundColor Cyan
Write-Host ""

if (-not $AccountSid) {
    $AccountSid = (Read-Host "1) Account SID (starts with AC)").Trim()
}
if ($AccountSid -notmatch '^AC[0-9a-fA-F]{32}$') {
    Write-Host "That does not look like an Account SID (AC + 32 characters)." -ForegroundColor Red
    exit 1
}

$secure = Read-Host "2) Auth Token (typing is hidden)" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $token = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}
if (-not $token) {
    Write-Host "No token entered." -ForegroundColor Red
    exit 1
}

$auth = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("${AccountSid}:${token}"))
$headers = @{ Authorization = "Basic $auth" }
$api = "https://api.twilio.com/2010-04-01/Accounts/$AccountSid"

Write-Host ""
Write-Host "Reading your numbers..." -ForegroundColor Yellow
try {
    $response = Invoke-RestMethod -Uri "$api/IncomingPhoneNumbers.json?PageSize=50" -Headers $headers -TimeoutSec 30
} catch {
    Write-Host "Could not read the account. Check the SID and token." -ForegroundColor Red
    Write-Host $_.Exception.Message
    exit 2
}

$numbers = @($response.incoming_phone_numbers)
if ($numbers.Count -eq 0) {
    Write-Host "This account has no phone number yet." -ForegroundColor Red
    Write-Host "Buy one: Phone Numbers -> Manage -> Buy a number (tick Voice)."
    exit 3
}

Write-Host ""
Write-Host "Your numbers:" -ForegroundColor Cyan
$i = 0
foreach ($n in $numbers) {
    Write-Host ("  [{0}] {1}   capabilities: voice={2} sms={3}" -f $i, $n.phone_number, $n.capabilities.voice, $n.capabilities.sms)
    Write-Host ("       SID: {0}   current webhook: {1}" -f $n.sid, $(if ($n.voice_url) { $n.voice_url } else { "(empty)" }))
    $i++
}

$target = $null
if ($numbers.Count -eq 1) {
    $target = $numbers[0]
    Write-Host ""
    Write-Host "Using the only number: $($target.phone_number)" -ForegroundColor Yellow
} else {
    $sid = (Read-Host "Type the SID (PN...) of the number to use").Trim()
    $target = $numbers | Where-Object { $_.sid -eq $sid }
    if (-not $target) {
        Write-Host "That SID is not in the list." -ForegroundColor Red
        exit 4
    }
}

if (-not $target.capabilities.voice) {
    Write-Host ""
    Write-Host "WARNING: this number has no Voice capability. Buy a number with Voice." -ForegroundColor Red
}

Write-Host ""
Write-Host "About to set:" -ForegroundColor Cyan
Write-Host "  number : $($target.phone_number)"
Write-Host "  webhook: $PublicUrl"
Write-Host "  method : POST"
$confirm = (Read-Host "Type YES to apply").Trim()
if ($confirm -ne "YES") {
    Write-Host "Cancelled. Nothing changed."
    exit 0
}

try {
    Invoke-RestMethod -Method Post -Uri "$api/IncomingPhoneNumbers/$($target.sid).json" `
        -Headers $headers `
        -Body @{ VoiceUrl = $PublicUrl; VoiceMethod = "POST"; VoiceFallbackMethod = "POST" } `
        -TimeoutSec 30 | Out-Null
} catch {
    Write-Host "Twilio rejected the change:" -ForegroundColor Red
    Write-Host $_.Exception.Message
    exit 5
}

$check = Invoke-RestMethod -Uri "$api/IncomingPhoneNumbers/$($target.sid).json" -Headers $headers -TimeoutSec 30
Write-Host ""
Write-Host "DONE" -ForegroundColor Green
Write-Host "  number : $($check.phone_number)"
Write-Host "  webhook: $($check.voice_url)"
Write-Host "  method : $($check.voice_method)"
Write-Host ""
Write-Host "Now call $($check.phone_number) and answer on the iWire." -ForegroundColor Cyan
