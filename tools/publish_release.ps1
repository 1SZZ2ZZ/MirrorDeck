param(
    [switch]$DryRun,
    [switch]$SkipCommit
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Fail($msg) {
    Write-Host "[x] $msg" -ForegroundColor Red
    exit 1
}

Write-Host "=== MirrorDeck 发版 ===" -ForegroundColor Cyan

# ---------- 1. 版本号 ----------
$pathsPy = Join-Path $root 'app\paths.py'
$m = Select-String -Path $pathsPy -Pattern '^\s*VERSION\s*=\s*"([^"]+)"' | Select-Object -First 1
if (-not $m) { Fail "app\paths.py 里没找到 VERSION" }
$ver = $m.Matches[0].Groups[1].Value

$gradle = Join-Path $root 'android\app\build.gradle.kts'
$mg = Select-String -Path $gradle -Pattern 'versionName\s*=\s*"([^"]+)"' | Select-Object -First 1
$verApk = if ($mg) { $mg.Matches[0].Groups[1].Value } else { "" }

Write-Host "PC 版本: $ver    Android 版本: $verApk"
if ($verApk -and $verApk -ne $ver) {
    Fail "两端版本号不一致（PC $ver / Android $verApk），先统一再发版"
}
$tag = "v$ver"

# ---------- 2. 产物 ----------
$setup = Join-Path $root "dist\MirrorDeck-Setup-v$ver.exe"
$zip = Join-Path $root "dist\MirrorDeck-PC-v$ver.zip"
$apk = Join-Path $root "dist\MirrorDeck-v$ver.apk"
$apkBuild = Join-Path $root 'android\app\build\outputs\apk\release\app-release.apk'

if (-not (Test-Path $apk) -and (Test-Path $apkBuild)) {
    Copy-Item $apkBuild $apk -Force
    Write-Host "已从 Gradle 产物复制 APK: dist\MirrorDeck-v$ver.apk"
}

$missing = @()
if (-not (Test-Path $setup)) { $missing += "dist\MirrorDeck-Setup-v$ver.exe（跑 build_installer.bat）" }
if (-not (Test-Path $zip)) { $missing += "dist\MirrorDeck-PC-v$ver.zip（跑 build_pc.bat）" }
if (-not (Test-Path $apk)) { $missing += "dist\MirrorDeck-v$ver.apk（跑 gradle assembleRelease）" }
if ($missing.Count -gt 0) {
    Write-Host "缺少安装包：" -ForegroundColor Red
    $missing | ForEach-Object { Write-Host "  - $_" }
    exit 1
}

Write-Host ("安装包: Setup {0:N2} MB / ZIP {1:N2} MB / APK {2:N2} MB" -f ((Get-Item $setup).Length / 1MB), ((Get-Item $zip).Length / 1MB), ((Get-Item $apk).Length / 1MB))

# ---------- 3. git 提交 + tag ----------
$git = (Get-Command git -ErrorAction SilentlyContinue).Source
if (-not $git) {
    $candidates = @("C:\Program Files\Git\cmd\git.exe", "$env:LOCALAPPDATA\Programs\Git\cmd\git.exe")
    $git = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $git) { Fail "没找到 git.exe" }

if ($DryRun) {
    Write-Host "[DryRun] 将执行: git add/commit/push，打 tag $tag，创建 Release 并上传三个包"
    & $git -c core.quotepath=false status --short
    exit 0
}

& $git add -A
$dirty = ((& $git status --porcelain) | Measure-Object).Count
if ($dirty -gt 0 -and -not $SkipCommit) {
    & $git commit -q -m "MirrorDeck $ver"
    Write-Host "已提交 $dirty 处改动"
} else {
    Write-Host "工作区干净，跳过提交"
}

& $git push origin main 2>&1 | Select-Object -Last 2

& $git fetch --tags --quiet 2>&1 | Out-Null
$hasTag = & $git tag -l $tag
if (-not $hasTag) {
    & $git tag -a $tag -m "MirrorDeck $ver"
    & $git push origin $tag 2>&1 | Select-Object -Last 2
    if ($LASTEXITCODE -eq 0) {
        Write-Host "已创建并推送 tag $tag"
    } else {
        Write-Host "tag $tag 已在远程存在，跳过"
    }
} else {
    Write-Host "tag $tag 已存在"
}

# ---------- 4. GitHub Release ----------
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class MirrorDeckCred {
  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
  public struct CREDENTIAL {
    public uint Flags; public uint Type;
    public IntPtr TargetName; public IntPtr Comment;
    public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
    public uint CredentialBlobSize; public IntPtr CredentialBlob;
    public uint Persist; public uint AttributeCount; public IntPtr Attributes;
    public IntPtr TargetAlias; public IntPtr UserName;
  }
  [DllImport("advapi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
  public static extern bool CredRead(string target, uint type, uint flags, out IntPtr credential);
  [DllImport("advapi32.dll")] public static extern void CredFree(IntPtr cred);
}
"@

$p = [IntPtr]::Zero
if (-not [MirrorDeckCred]::CredRead("git:https://github.com", 1, 0, [ref]$p)) {
    Fail "读不到 GitHub 凭据，先用 git push 登录一次（Git Credential Manager）"
}
$c = [System.Runtime.InteropServices.Marshal]::PtrToStructure($p, [type][MirrorDeckCred+CREDENTIAL])
$bytes = New-Object byte[] $c.CredentialBlobSize
[System.Runtime.InteropServices.Marshal]::Copy($c.CredentialBlob, $bytes, 0, $c.CredentialBlobSize)
$tok = ($([System.Text.Encoding]::UTF8.GetString($bytes)) -replace "[^\x21-\x7E]", "").Trim()
[MirrorDeckCred]::CredFree($p)
if ($tok.Length -lt 20) { Fail "凭据内容不像 token" }

$repo = (& $git remote get-url origin) -replace '^git@github\.com:', '' -replace '\.git$', ''
Write-Host "目标仓库: $repo"

$h = @{
    Authorization          = "Bearer $tok"
    Accept                 = "application/vnd.github+json"
    "X-GitHub-Api-Version" = "2022-11-28"
    "User-Agent"           = "MirrorDeck-publish"
}

$notesFile = Join-Path $root "docs\release-notes-v$ver.md"
if (Test-Path $notesFile) {
    $note = [System.IO.File]::ReadAllText($notesFile, [System.Text.Encoding]::UTF8)
    $han = [regex]::Matches($note, "[\u4e00-\u9fff]").Count
    Write-Host "Release 说明: docs\release-notes-v$ver.md（$han 字）"
} else {
    Write-Host "未找到 docs\release-notes-v$ver.md，使用简短说明"
    $note = @"
## 下载

| 平台 | 文件 |
| --- | --- |
| Windows 10/11 | ``MirrorDeck-Setup-v$ver.exe`` |
| Android 8.0+ | ``MirrorDeck-v$ver.apk`` |

两端版本号需一致（当前 $ver）。
"@
}

$payload = @{
    tag_name         = $tag
    target_commitish = "main"
    name             = "MirrorDeck $ver"
    body             = $note
    draft            = $false
    prerelease       = $false
} | ConvertTo-Json -Depth 3

$existing = $null
try { $existing = Invoke-RestMethod "https://api.github.com/repos/$repo/releases/tags/$tag" -Headers $h -TimeoutSec 30 } catch {}

if ($existing) {
    $rel = Invoke-RestMethod -Method Patch "https://api.github.com/repos/$repo/releases/$($existing.id)" -Headers $h -Body $payload -ContentType 'application/json' -TimeoutSec 60
    Write-Host "复用已有 Release #$($rel.id)"
} else {
    $rel = Invoke-RestMethod -Method Post "https://api.github.com/repos/$repo/releases" -Headers $h -Body $payload -ContentType 'application/json' -TimeoutSec 60
    Write-Host "新建 Release #$($rel.id)"
}

$have = @()
try { $have = (Invoke-RestMethod "https://api.github.com/repos/$repo/releases/$($rel.id)/assets" -Headers $h -TimeoutSec 30).name } catch {}

foreach ($f in @($setup, $zip, $apk)) {
    $leaf = Split-Path $f -Leaf
    if ($have -contains $leaf) { Write-Host "已存在，跳过: $leaf"; continue }
    $up = "https://uploads.github.com/repos/$repo/releases/$($rel.id)/assets?name=$([uri]::EscapeDataString($leaf))"
    $r = Invoke-RestMethod -Method Post $up -Headers $h -ContentType 'application/octet-stream' -InFile $f -TimeoutSec 900
    Write-Host ("上传完成: {0}  {1:N2} MB" -f $r.name, ($r.size / 1MB))
}

Write-Host ""
Write-Host "发布页: $($rel.html_url)" -ForegroundColor Green
