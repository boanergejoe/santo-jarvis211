<#
.SYNOPSIS
  Locate the JDK and Android SDK used by the wrapper, and optionally create the
  release keystore without requiring Java to be on PATH.

.EXAMPLES
  # Just report the toolchain and set it for this PowerShell session:
  .\android\tools\release-toolchain.ps1

  # Tools in a non-standard place (pass the roots, not the binaries):
  .\android\tools\release-toolchain.ps1 `
      -JavaHome 'E:\path\to\jdk-17' -AndroidHome 'E:\path\to\android-sdk'

  # Create the one-time signing key and a file with the four Actions secrets:
  .\android\tools\release-toolchain.ps1 -CreateKeystore `
      -KeystoreDir "$env:USERPROFILE\.santo-release"
#>
[CmdletBinding()]
param(
    [string] $JavaHome,
    [string] $AndroidHome,
    [switch] $CreateKeystore,
    [string] $KeystoreDir = (Join-Path $env:USERPROFILE '.santo-release'),
    [string] $Alias = 'santo'
)

$ErrorActionPreference = 'Stop'

function Find-Binary {
    param(
        [string[]] $Patterns,
        [string] $CommandName,
        [switch] $PreferPatterns
    )

    if ($PreferPatterns) {
        foreach ($pattern in $Patterns) {
            $item = Get-Item -Path $pattern -ErrorAction SilentlyContinue |
                Where-Object { -not $_.PSIsContainer } | Select-Object -First 1
            if ($item) { return $item.FullName }
        }
    }
    $found = Get-Command $CommandName -ErrorAction SilentlyContinue
    if ($found) { return $found.Source }
    if (-not $PreferPatterns) {
        foreach ($pattern in $Patterns) {
            $item = Get-Item -Path $pattern -ErrorAction SilentlyContinue |
                Where-Object { -not $_.PSIsContainer } | Select-Object -First 1
            if ($item) { return $item.FullName }
        }
    }
    return $null
}

$keyPatterns = @(
    $(if ($JavaHome) { Join-Path $JavaHome 'bin\keytool.exe' }),
    $(if ($env:JAVA_HOME) { Join-Path $env:JAVA_HOME 'bin\keytool.exe' }),
    (Join-Path $env:ProgramFiles 'Java\*\bin\keytool.exe'),
    (Join-Path $env:ProgramFiles 'Android\Android Studio\jbr\bin\keytool.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Java\*\bin\keytool.exe'),
    $(if ($env:ANDROID_HOME) { Join-Path $env:ANDROID_HOME 'jdk-*\bin\keytool.exe' })
) | Where-Object { $_ }

$adbPatterns = @(
    $(if ($AndroidHome) { Join-Path $AndroidHome 'platform-tools\adb.exe' }),
    $(if ($env:ANDROID_HOME) { Join-Path $env:ANDROID_HOME 'platform-tools\adb.exe' }),
    (Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools\adb.exe')
) | Where-Object { $_ }

# Explicit roots win over PATH: callers pass them precisely to avoid a stray
# system JDK/SDK. Key generation itself needs no adb.
$keytool = Find-Binary -PreferPatterns -CommandName 'keytool' -Patterns $keyPatterns
$adb = Find-Binary -PreferPatterns -CommandName 'adb' -Patterns $adbPatterns

if (-not $keytool) {
    throw 'No JDK 17 keytool found. Install a JDK or pass -JavaHome with the JDK root.'
}
if (-not $adb -and -not $CreateKeystore) {
    throw 'No Android SDK adb found. Install platform-tools or pass -AndroidHome with the SDK root.'
}

if ($JavaHome -and (Test-Path (Join-Path $JavaHome 'bin\keytool.exe'))) {
    $resolvedJava = $JavaHome
} else {
    $resolvedJava = Split-Path (Split-Path $keytool -Parent) -Parent
}
$resolvedSdk = ''
if ($adb) {
    if ($AndroidHome -and (Test-Path (Join-Path $AndroidHome 'platform-tools\adb.exe'))) {
        $resolvedSdk = $AndroidHome
    } else {
        $resolvedSdk = Split-Path (Split-Path $adb -Parent) -Parent
    }
}

# Set them for this session so gradlew works immediately afterwards.
$env:JAVA_HOME = $resolvedJava
$env:PATH = "$resolvedJava\bin;$env:PATH"
if ($resolvedSdk) {
    $env:ANDROID_HOME = $resolvedSdk
    $env:PATH = "$resolvedSdk\platform-tools;$env:PATH"
}

Write-Host "JAVA_HOME=$resolvedJava"
Write-Host "ANDROID_HOME=$resolvedSdk"
Write-Host "keytool=$keytool"
Write-Host "adb=$adb"
if ($resolvedSdk) {
    Write-Host 'PATH and SDK variables updated for this PowerShell session. Run .\gradlew assembleDebug from android/.'
} else {
    Write-Host 'PATH and JAVA_HOME updated for this PowerShell session. adb is not needed for -CreateKeystore.'
}

if (-not $CreateKeystore) { return }

$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$target = [IO.Path]::GetFullPath($KeystoreDir)
if ($target.StartsWith($repo, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Refusing to write signing material inside the repository: $target"
}

New-Item -ItemType Directory -Path $target -Force | Out-Null
$keystore = Join-Path $target 'santo-release.jks'
if (Test-Path $keystore) {
    throw "Keystore already exists: $keystore. Back it up; do not overwrite it."
}

function New-RandomPassword {
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    ([BitConverter]::ToString($bytes) -replace '-', '')
}

$storePassword = New-RandomPassword
$keyPassword = New-RandomPassword
& $keytool -genkeypair -v -keystore $keystore -alias $Alias `
    -storetype JKS -keyalg RSA -keysize 2048 -validity 10000 `
    -storepass $storePassword -keypass $keyPassword `
    -dname 'CN=S.A.N.T.O Remote, OU=Release, O=Santo, C=US'
if ($LASTEXITCODE -ne 0) { throw "keytool failed with exit code $LASTEXITCODE" }

$base64 = [Convert]::ToBase64String([IO.File]::ReadAllBytes($keystore))
$secrets = Join-Path $target 'github-secrets.txt'
$lines = @(
    "SANTO_KEYSTORE_BASE64=$base64",
    "SANTO_KEYSTORE_PASSWORD=$storePassword",
    "SANTO_KEY_ALIAS=$Alias",
    "SANTO_KEY_PASSWORD=$keyPassword"
)
[IO.File]::WriteAllLines($secrets, $lines)

Write-Host ''
Write-Host "Keystore: $keystore"
Write-Host "Secrets file: $secrets"
Write-Host 'Copy the four values into GitHub Actions secrets. Never commit them.'
Write-Host 'Back up the keystore and both passwords; later updates must use the same key.'
