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
$robotsResults = foreach ($domain in $officialHosts) {
  $file = Join-Path $phaseDir "$domain.robots"
  Start-Sleep -Milliseconds 1050
  $utc = [datetime]::UtcNow.ToString('o')
  $meta = curl.exe --disable --silent --show-error --max-time 18 --user-agent VendorModelScraper --compressed --output $file --write-out '%{http_code}|%{content_type}|%{redirect_url}|%{size_download}' "https://$domain/robots.txt"
  $exit = $LASTEXITCODE
  if ($exit -eq 0) { $robots[$domain] = "$meta".Split('|') }
  [pscustomobject]@{domain=$domain; meta=$meta; utc=$utc; exit=$exit}
}
ConvertTo-Json -InputObject @($robotsResults) | Set-Content -Encoding utf8 -LiteralPath (Join-Path $phaseDir 'robots.json')
function Test-DocPath([uri]$url) {
  if (!$robots.ContainsKey($url.Host) -or $url.Scheme -ne 'https' -or !$url.IsDefaultPort) { return $false }
  $response = $robots[$url.Host]
  if ($response[0] -in @('200','404','410') -and $response[1] -like 'text/html*') { return $true }
  if ($response[0] -ne '200' -or $response[1] -notlike 'text/plain*') { return $false }
  $group = [System.Collections.Generic.List[string]]::new()
  $rulesStarted = $false
  $bestLength = -1
  $allowed = $true
  foreach ($line in Get-Content -Encoding utf8 -LiteralPath (Join-Path $phaseDir ($url.Host + '.robots'))) {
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
$paused = @('www.alibabacloud.com','docs.byteplus.com')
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
    $file = Join-Path $phaseDir ("source-{0:d2}-{1}.body" -f $sourceNumber,$hop)
    Start-Sleep -Milliseconds 1050
    $utc = [datetime]::UtcNow.ToString('o')
    $meta = curl.exe --disable --silent --show-error --max-time 18 --user-agent VendorModelScraper --compressed --output $file --write-out '%{http_code}|%{content_type}|%{redirect_url}|%{size_download}' $current.AbsoluteUri
    $exit = $LASTEXITCODE
    $detail = "$meta".Split('|')
    $hash = if (Test-Path -LiteralPath $file) { (Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash.ToLowerInvariant() } else { '' }
    $hops.Add([pscustomobject]@{url=$current.AbsoluteUri; utc=$utc; status=$detail[0]; type=$detail[1]; redirect=$detail[2]; bytes=$detail[3]; sha256=$hash; file=[IO.Path]::GetFileName($file); exit=$exit})
    if ($exit -ne 0) { $stop = 'transport'; break }
    if ($detail[0] -in @('403','429')) { $stop = 'blocked-or-rate-limited'; break }
    if ($detail[0] -notlike '3*' -or !$detail[2]) { break }
    $target = [uri]$detail[2]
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

