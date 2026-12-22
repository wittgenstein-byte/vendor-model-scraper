param([string]$OnlyHost, [switch]$ListOnly)
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$srsPath = (Join-Path $repoRoot 'docs/SRS-vendor-model-scraper.md')
$section = (Get-Content -Encoding utf8 -Raw -LiteralPath $srsPath).Split("### 4.3 OpenAI")[1].Split("## 5.")[0]
$urls = [System.Collections.Generic.List[string]]::new()
foreach ($line in ($section -split "\r?\n")) {
  if ($line.StartsWith('|')) {
    foreach ($urlMatch in [regex]::Matches($line, 'https://[^\s|`]+')) {
      $url = $urlMatch.Value
      if ($url.Contains('{slug}') -and $url.StartsWith('https://deepmind.google/')) {
        $url = $url.Replace('{slug}', 'gemini-4-carbon')
      }
      if (!$url.Contains('{') -and !$urls.Contains($url)) { $urls.Add($url) }
    }
  }
}
$officialHosts = @(
  'developers.openai.com', 'aistudio.google.com', 'ai.google.dev', 'deepmind.google',
  'platform.claude.com', 'docs.perplexity.ai', 'www.alibabacloud.com',
  'docs.byteplus.com', 'api-docs.deepseek.com', 'docs.grok.com'
)
if ($OnlyHost -and $OnlyHost -notin $officialHosts) {
  throw "Unknown Phase 0 host: $OnlyHost"
}
if ($ListOnly) {
  $urls | Where-Object { !$OnlyHost -or ([uri]$_).Host -eq $OnlyHost }
  return
}
$runId = [datetime]::UtcNow.ToString('yyyyMMdd-HHmmss-fffffff')
$phaseDir = Join-Path $repoRoot "phase0-output/$runId"
New-Item -Path $phaseDir -ItemType Directory -Force | Out-Null
Write-Output "Output: $phaseDir"
$robots = @{}
$paused = @('www.alibabacloud.com','docs.byteplus.com')
$handler = [System.Net.Http.HttpClientHandler]::new()
$handler.AllowAutoRedirect = $false
$handler.UseCookies = $false
$handler.AutomaticDecompression = [System.Net.DecompressionMethods]::All
$client = [System.Net.Http.HttpClient]::new($handler)
$client.Timeout = [TimeSpan]::FromSeconds(18)
$client.DefaultRequestHeaders.UserAgent.ParseAdd('VendorModelScraper')
function Get-ProbeResponse([uri]$url, [switch]$Robots) {
  try {
    $response = $client.GetAsync($url).GetAwaiter().GetResult()
    try {
      $body = $response.Content.ReadAsByteArrayAsync().GetAwaiter().GetResult()
      $target = if ($response.Headers.Location) { [uri]::new($url, $response.Headers.Location) }
      $rules = if ($Robots) { [Text.Encoding]::UTF8.GetString($body) }
      [pscustomobject]@{
        status = [int]$response.StatusCode
        type = [string]$response.Content.Headers.ContentType
        bytes = $body.Length
        sha256 = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($body)).ToLowerInvariant()
        target = $target
        rules = $rules
        error = $null
      }
    } finally {
      $response.Dispose()
    }
  } catch {
    [pscustomobject]@{status=$null; type=$null; bytes=0; sha256=$null; target=$null; rules=$null; error=$_.Exception.GetType().Name}
  }
}
try {
$robotsResults = foreach ($domain in $officialHosts) {
  if ($domain -in $paused -or ($OnlyHost -and $domain -ne $OnlyHost)) { continue }
  Start-Sleep -Milliseconds 1050
  $utc = [datetime]::UtcNow.ToString('o')
  $probe = Get-ProbeResponse "https://$domain/robots.txt" -Robots
  if (!$probe.error) { $robots[$domain] = $probe }
  [pscustomobject]@{domain=$domain; status=$probe.status; type=$probe.type; sha256=$probe.sha256; utc=$utc; error=$probe.error}
}
ConvertTo-Json -InputObject @($robotsResults) | Set-Content -Encoding utf8 -LiteralPath (Join-Path $phaseDir 'robots.json')
function Test-DocPath([uri]$url) {
  if (!$robots.ContainsKey($url.Host) -or $url.Scheme -ne 'https' -or !$url.IsDefaultPort) { return $false }
  $response = $robots[$url.Host]
  if ($response.status -in @(404,410) -or ($response.status -eq 200 -and $response.type -like 'text/html*')) { return $true }
  if ($response.status -ne 200 -or $response.type -notlike 'text/plain*') { return $false }
  $group = [System.Collections.Generic.List[string]]::new()
  $rulesStarted = $false
  $bestLength = -1
  $allowed = $true
  foreach ($line in ($response.rules -split '\r?\n')) {
    $directive = ($line -split '#',2)[0].Trim()
    if ($directive -match '^User-agent:\s*(.+)$') {
      if ($rulesStarted) { $group.Clear(); $rulesStarted = $false }
      $group.Add($Matches[1].Trim())
    } elseif ($directive -match '^(Allow|Disallow):\s*(.+)$') {
      $rulesStarted = $true
      if (!$group.Contains('*')) { continue }
      $action = $Matches[1]
      $pattern = $Matches[2].Trim()
      $regex = '^' + [regex]::Escape($pattern).Replace('\*','.*')
      if ($pattern.EndsWith('$')) { $regex = $regex.Substring(0,$regex.Length - 2) + '$' }
      if ($url.PathAndQuery -cmatch $regex) {
        $length = $pattern.Replace('*','').TrimEnd('$').Length
        if ($length -gt $bestLength -or ($length -eq $bestLength -and $action -eq 'Allow')) {
          $bestLength = $length
          $allowed = $action -eq 'Allow'
        }
      }
    }
  }
  return $allowed
}
$logName = if ($OnlyHost) { "sources-$OnlyHost.jsonl" } else { 'sources.jsonl' }
$logPath = Join-Path $phaseDir $logName
$sourceNumber = 0
foreach ($source in $urls) {
  $sourceNumber++
  $current = [uri]$source
  if ($OnlyHost -and $current.Host -ne $OnlyHost) { continue }
  $hops = [System.Collections.Generic.List[object]]::new()
  $stop = ''
  for ($hop = 0; $hop -lt 6; $hop++) {
    if ($current.Host -in $paused) { $stop = 'terms'; break }
    if (!(Test-DocPath $current)) { $stop = 'robots-or-allowlist'; break }
    Start-Sleep -Milliseconds 1050
    $utc = [datetime]::UtcNow.ToString('o')
    $probe = Get-ProbeResponse $current
    $target = $probe.target
    $redirectHost = if ($target) { $target.Host }
    $hops.Add([pscustomobject]@{url=$current.GetLeftPart([UriPartial]::Path); utc=$utc; status=$probe.status; type=$probe.type; redirect_host=$redirectHost; bytes=$probe.bytes; sha256=$probe.sha256; error=$probe.error})
    if ($probe.error) { $stop = 'transport'; break }
    if ($probe.status -in @(403,429)) { $stop = 'blocked-or-rate-limited'; break }
    if ($probe.status -lt 300 -or $probe.status -ge 400 -or !$target) { break }
    $sourceHosts = if ($current.Host -in @('aistudio.google.com','ai.google.dev','deepmind.google')) { @('aistudio.google.com','ai.google.dev','deepmind.google') } else { @($current.Host) }
    if ($target.Host -notin $sourceHosts) { $stop = 'cross-vendor-redirect'; break }
    $current = $target
    if ($hop -eq 5) { $stop = 'redirect-limit' }
  }
  $result = [pscustomobject]@{ id=$sourceNumber; source=$source; stop=$stop; hops=$hops }
  $result | ConvertTo-Json -Depth 5 -Compress | Add-Content -Encoding utf8 -LiteralPath $logPath
  $statuses = ($hops | ForEach-Object { $_.status }) -join '->'
  Write-Output "$sourceNumber $statuses $stop $source"
}
} finally {
  $client.Dispose()
}

