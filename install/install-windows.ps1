<#
.SYNOPSIS
  Install the skill-library skill on this PC, keep your own switched-off skills inside it,
  then delete the switched-off skills and their backups.

.DESCRIPTION
  Without -Apply this is a dry run: it only lists what it would do.

  With -Apply it:
    1. Installs or updates skill-library: git clone of the private repo rohcol46-dev/claude-skill-library into
       ~\.claude\claude-skill-library, linked as ~\.claude\skills\skill-library. (Or from a zip with -ZipPath.)
    2. Finds the skills switched off with "disable-model-invocation: true" (founder-*, replica-*, caveman*,
       or any skill that has a copy in a skill-bak backup folder) in ~\.claude\skills and ~\.agents\skills,
       plus the skill-bak backup folders under %TEMP%\claude.
    3. Keeps every one the library cannot already supply unchanged: copies it into the library's personal
       folder, checks the copy file by file, and commits and pushes it (repo install).
    4. Sends the switched-off skills and the skill-bak folders to the Recycle Bin (links are just unlinked).
  ~\.claude.json.bak-rea (settings of the removed rea MCP server) is only deleted with -IncludeReaBackup.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\install-windows.ps1
  powershell -ExecutionPolicy Bypass -File .\install-windows.ps1 -Apply
  powershell -ExecutionPolicy Bypass -File .\install-windows.ps1 -Apply -ZipPath $HOME\Downloads\skill-library.zip
#>
[CmdletBinding()]
param(
    [switch]$Apply,
    [switch]$IncludeReaBackup,
    [string]$ZipPath,
    [string]$RepoUrl = 'https://github.com/rohcol46-dev/claude-skill-library.git'
)
$ErrorActionPreference = 'Stop'
$prevEnc = [Console]::OutputEncoding
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }
$env:PYTHONIOENCODING = 'utf-8'

$UserHome = if ($env:USERPROFILE) { $env:USERPROFILE } else { $HOME }
$Claude = Join-Path $UserHome '.claude'
$SkillsDir = Join-Path $Claude 'skills'
$AgentsSkills = Join-Path (Join-Path $UserHome '.agents') 'skills'
$RepoDir = Join-Path $Claude 'claude-skill-library'
$LinkPath = Join-Path $SkillsDir 'skill-library'
$TempRoot = if ($env:TEMP) { $env:TEMP } else { [IO.Path]::GetTempPath() }
$OnWindows = ($PSVersionTable.PSEdition -eq 'Desktop') -or $IsWindows
$KnownNames = '^(founder-|replica-|caveman)'
$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'

function Say($msg, $color = 'Gray') { Write-Host $msg -ForegroundColor $color }

function Find-Python {
    $ErrorActionPreference = 'Continue'
    foreach ($c in @(@('py', '-3'), @('python'), @('python3'))) {
        if (Get-Command $c[0] -ErrorAction SilentlyContinue) {
            $rest = @($c | Select-Object -Skip 1)
            try {
                $v = & $c[0] @rest -c 'import sys; print(sys.version_info >= (3, 8))' 2>$null
                if ($v -eq 'True') { return , $c }
            } catch { }
        }
    }
    return $null
}

function Invoke-Lib([string[]]$LibArgs) {
    $ErrorActionPreference = 'Continue'   # Windows PowerShell 5.1 would stop on any stderr line
    $rest = @($Python | Select-Object -Skip 1)
    $out = & $Python[0] @rest (Join-Path $LibDir 'lib.py') @LibArgs 2>&1
    return @($out | ForEach-Object { "$_" })
}

function Get-SkillText($file) { return [IO.File]::ReadAllText($file, [Text.Encoding]::UTF8) }

function Test-Disabled($skillDir) {
    $sm = Join-Path $skillDir 'SKILL.md'
    if (-not (Test-Path -LiteralPath $sm)) { return $false }
    $t = Get-SkillText $sm
    if ($t -match '(?s)^﻿?---\r?\n(.*?)\r?\n---') {
        return [bool]($Matches[1] -match '(?m)^disable-model-invocation:\s*true\s*$')
    }
    return $false
}

function Get-TreeHash($dir) {
    $base = (Resolve-Path -LiteralPath $dir).Path
    $items = Get-ChildItem -LiteralPath $base -Recurse -File -Force | Sort-Object FullName
    return @($items | ForEach-Object { $_.FullName.Substring($base.Length) + '=' + (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash })
}

function Remove-Safely($path) {
    $item = Get-Item -LiteralPath $path -Force
    if ($item.LinkType) {
        # a junction/symlink: remove only the link, never what it points to
        if ($item.PSIsContainer) { [IO.Directory]::Delete($path, $false) } else { [IO.File]::Delete($path) }
        return 'link removed'
    }
    if ($OnWindows) {
        Add-Type -AssemblyName Microsoft.VisualBasic
        if ($item.PSIsContainer) {
            [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($path, 'OnlyErrorDialogs', 'SendToRecycleBin')
        } else {
            [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($path, 'OnlyErrorDialogs', 'SendToRecycleBin')
        }
        return 'sent to Recycle Bin'
    }
    Remove-Item -LiteralPath $path -Recurse -Force
    return 'deleted'
}

Say ("== skill-library setup: " + $(if ($Apply) { 'APPLY' } else { 'DRY RUN - nothing changes until you add -Apply' })) Cyan

# ---------------------------------------------------------------- 1. tools and library
$Python = Find-Python
if (-not $Python) {
    Say 'Python 3.8+ was not found. Install it (winget install -e --id Python.Python.3.12), open a new terminal and rerun.' Red
    exit 1
}
Say ('python : ' + ($Python -join ' '))
$UseZip = [bool]$ZipPath
if (-not $UseZip -and -not (Get-Command git -ErrorAction SilentlyContinue)) {
    Say 'git was not found. Install it (winget install -e --id Git.Git) or pass -ZipPath <skill-library.zip>.' Red
    exit 1
}

if ($UseZip) {
    $LibDir = $LinkPath
    $PersonalDir = Join-Path $Claude 'skill-library-personal'
    Say "library: install from $ZipPath into $LibDir"
} else {
    $LibDir = Join-Path (Join-Path $RepoDir 'skills') 'skill-library'
    $PersonalDir = Join-Path $RepoDir 'personal'
    Say ("library: " + $(if (Test-Path (Join-Path $RepoDir '.git')) { "update $RepoDir (git pull)" } else { "clone $RepoUrl into $RepoDir" }))
    Say "         link $LinkPath -> $LibDir"
}

if ($Apply) {
    if ($UseZip) {
        $tmp = Join-Path ([IO.Path]::GetTempPath()) ("skl-zip-" + $Stamp)
        Expand-Archive -LiteralPath $ZipPath -DestinationPath $tmp -Force
        $src = Get-ChildItem -LiteralPath $tmp -Recurse -Filter 'SKILL.md' | Where-Object { $_.Directory.Name -eq 'skill-library' } | Select-Object -First 1
        if (-not $src) { Say 'The zip has no skill-library folder with a SKILL.md.' Red; exit 1 }
        if (Test-Path -LiteralPath $LinkPath) { Rename-Item -LiteralPath $LinkPath ("skill-library.old-" + $Stamp) }
        New-Item -ItemType Directory -Force -Path $SkillsDir | Out-Null
        Copy-Item -LiteralPath $src.Directory.FullName -Destination $LinkPath -Recurse
        Remove-Item -LiteralPath $tmp -Recurse -Force
    } else {
        if (Test-Path (Join-Path $RepoDir '.git')) { git -C $RepoDir pull --ff-only } else { git clone $RepoUrl $RepoDir }
        if ($LASTEXITCODE -ne 0) {
            Say 'git failed. Check that the repo exists and that git can sign in to GitHub, or use -ZipPath.' Red
            exit 1
        }
        New-Item -ItemType Directory -Force -Path $SkillsDir | Out-Null
        if (Test-Path -LiteralPath $LinkPath) {
            $it = Get-Item -LiteralPath $LinkPath -Force
            if ($it.LinkType) { [IO.Directory]::Delete($LinkPath, $false) }
            else { Rename-Item -LiteralPath $LinkPath ("skill-library.old-" + $Stamp) }
        }
        $kind = if ($OnWindows) { 'Junction' } else { 'SymbolicLink' }
        New-Item -ItemType $kind -Path $LinkPath -Target $LibDir | Out-Null
    }
    New-Item -ItemType Directory -Force -Path $PersonalDir | Out-Null
    $stats = Invoke-Lib @('stats')
    if ($LASTEXITCODE -ne 0) { Say ('lib.py does not run: ' + ($stats -join ' ')) Red; exit 1 }
    Say 'library: installed and working' Green
} elseif (-not (Test-Path -LiteralPath (Join-Path $LibDir 'lib.py'))) {
    Say '(dry run: the library is not installed yet, so the "already in the library" check is skipped; every skill is listed as kept)' Yellow
}

# ---------------------------------------------------------------- 2. find switched-off skills and backups
$backupDirs = @()
$claudeTemp = Join-Path $TempRoot 'claude'
if (Test-Path -LiteralPath $claudeTemp) {
    $backupDirs = @(Get-ChildItem -LiteralPath $claudeTemp -Directory -Recurse -Depth 5 -Filter 'skill-bak' -ErrorAction SilentlyContinue)
}
$backupEntries = @()
foreach ($b in $backupDirs) {
    foreach ($e in Get-ChildItem -LiteralPath $b.FullName -Force) {
        if ($e.PSIsContainer -and (Test-Path -LiteralPath (Join-Path $e.FullName 'SKILL.md'))) {
            $backupEntries += [pscustomobject]@{ Name = $e.Name; Path = $e.FullName; File = $null }
        } elseif (-not $e.PSIsContainer -and $e.Extension -eq '.md') {
            $n = $e.BaseName -replace '([._-]SKILL)$', ''
            $backupEntries += [pscustomobject]@{ Name = $n; Path = $e.FullName; File = $e.FullName }
        }
    }
}
$backupNames = @($backupEntries | ForEach-Object { $_.Name })

$live = @()
foreach ($root in @($SkillsDir, $AgentsSkills)) {
    if (-not (Test-Path -LiteralPath $root)) { continue }
    foreach ($d in Get-ChildItem -LiteralPath $root -Directory -Force) {
        if ($d.Name -eq 'skill-library' -or $d.Name -like 'skill-library.old-*') { continue }
        if ((Test-Disabled $d.FullName) -and (($d.Name -match $KnownNames) -or ($backupNames -contains $d.Name))) {
            $live += [pscustomobject]@{ Name = $d.Name; Path = $d.FullName; IsLink = [bool]$d.LinkType }
        }
    }
}

Say ''
Say ("switched-off skills found: " + $live.Count + "   backup folders: " + $backupDirs.Count + " (" + $backupEntries.Count + " entries)") Cyan
foreach ($s in $live) { Say ("  " + $s.Name + "  " + $s.Path + $(if ($s.IsLink) { '  (link)' } else { '' })) }
foreach ($b in $backupDirs) { Say ("  backup: " + $b.FullName) }
$rea = Join-Path $UserHome '.claude.json.bak-rea'
$hasRea = Test-Path -LiteralPath $rea
if ($hasRea) { Say ("  rea MCP backup: $rea " + $(if ($IncludeReaBackup) { '(will be deleted)' } else { '(kept; add -IncludeReaBackup to delete)' })) }

# ---------------------------------------------------------------- 3. keep what the library cannot supply
$byName = @{}
foreach ($s in $live) { if (-not $s.IsLink -and -not $byName.ContainsKey($s.Name)) { $byName[$s.Name] = $s.Path } }
foreach ($e in $backupEntries) { if (-not $byName.ContainsKey($e.Name)) { $byName[$e.Name] = $e.Path } }

$verdict = @{}
if ((Test-Path -LiteralPath (Join-Path $LibDir 'lib.py')) -and $byName.Count -gt 0) {
    $paths = @($byName.Values)
    foreach ($row in (Invoke-Lib (@('covered') + $paths))) {
        $parts = $row -split "`t"
        if ($parts.Count -ge 2) { $verdict[$parts[0]] = $parts }
    }
}

$toKeep = @()
Say ''
Say 'In the library already (loads on demand) vs kept as personal skills:' Cyan
foreach ($name in ($byName.Keys | Sort-Object)) {
    $p = $byName[$name]
    $v = $verdict[$p]
    if ($v -and $v[1] -eq 'SAME') { Say ("  in library : $name  = " + $v[2]) }
    else { $toKeep += [pscustomobject]@{ Name = $name; Path = $p }; Say ("  keep       : $name  -> " + (Join-Path $PersonalDir $name)) Yellow }
}

$kept = 0
$keepFailed = @()
if ($Apply) {
    foreach ($k in $toKeep) {
        $dest = Join-Path $PersonalDir $k.Name
        if (Test-Path -LiteralPath $dest) { $dest = Join-Path $PersonalDir ($k.Name + '-local-' + $Stamp) }
        if ((Get-Item -LiteralPath $k.Path).PSIsContainer) {
            Copy-Item -LiteralPath $k.Path -Destination $dest -Recurse
            $ok = ((Compare-Object (Get-TreeHash $k.Path) (Get-TreeHash $dest)) -eq $null)
        } else {
            New-Item -ItemType Directory -Force -Path $dest | Out-Null
            Copy-Item -LiteralPath $k.Path -Destination (Join-Path $dest 'SKILL.md')
            $ok = ((Get-FileHash -LiteralPath $k.Path).Hash -eq (Get-FileHash -LiteralPath (Join-Path $dest 'SKILL.md')).Hash)
        }
        if ($ok) { $kept++ } else { $keepFailed += $k.Name }
    }
    if ($keepFailed.Count -gt 0) {
        Say ('Copy check failed for: ' + ($keepFailed -join ', ') + '. Nothing was deleted.') Red
        exit 1
    }
    if (-not $UseZip -and $kept -gt 0) {
        git -C $RepoDir add personal
        git -C $RepoDir commit -q -m "Keep $kept personal skills from the local cleanup ($Stamp)"
        git -C $RepoDir push -q
        if ($LASTEXITCODE -ne 0) { Say 'Push failed; the skills are committed locally. Run: git -C "$RepoDir" push' Yellow }
    }
    Say "kept $kept personal skills in $PersonalDir" Green
}

# ---------------------------------------------------------------- 4. delete
Say ''
$targets = @()
$targets += @($live | Sort-Object { -[int]$_.IsLink } | ForEach-Object { $_.Path })   # links first
$targets += @($backupDirs | ForEach-Object { $_.FullName })
if ($hasRea -and $IncludeReaBackup) { $targets += $rea }
if (-not $Apply) {
    Say ("Would delete " + $targets.Count + " items (to the Recycle Bin). Run again with -Apply to do it.") Cyan
} else {
    $n = 0
    foreach ($t in $targets) {
        if (-not (Test-Path -LiteralPath $t)) { continue }
        try { $how = Remove-Safely $t; $n++; Say ("  $how : $t") }
        catch { Say ("  could not delete $t : " + $_.Exception.Message) Red }
    }
    Say "deleted $n items" Green
}

# ---------------------------------------------------------------- 5. what else the library now covers
if ($Apply -and (Test-Path -LiteralPath $SkillsDir)) {
    $others = @(Get-ChildItem -LiteralPath $SkillsDir -Directory -Force | Where-Object {
            $_.Name -ne 'skill-library' -and $_.Name -notlike 'skill-library.old-*' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'SKILL.md')) })
    if ($others.Count -gt 0) {
        $same = @(Invoke-Lib (@('covered') + @($others | ForEach-Object { $_.FullName })) | Where-Object { ($_ -split "`t")[1] -eq 'SAME' })
        Say ''
        Say ("Note: $($same.Count) of your other $($others.Count) installed skills are identical to library skills. Removing them would cut the tokens every session starts with; this script did not touch them.") Cyan
    }
}
Say ''
Say 'Done. Restart Claude Code, then try: "use skill-library to find a skill for <task>".' Green
try { [Console]::OutputEncoding = $prevEnc } catch { }
