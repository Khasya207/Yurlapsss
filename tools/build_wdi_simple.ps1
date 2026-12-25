# Build wdi-simple.exe (libwdi) untuk dibundel ke vendor/win.
#
# Dipakai CI Windows sebelum PyInstaller. Di komputer lokal juga bisa:
#   powershell -ExecutionPolicy Bypass -File tools/build_wdi_simple.ps1
#
# Sumber dipin ke libwdi v1.5.1 (LGPL-3.0). File pendukung diunduh dari rilis
# resmi yang dipakai proyek libwdi sendiri. Hasil build tidak diubah.
#
# Catatan: wdi-simple.exe x64 hasil build libwdi v1.5.1 tidak membawa manifest
# RequireAdministrator (UACExecutionLevel hanya diatur untuk konfigurasi Win32).
# Karena itu seluruh proses wdi-simple wajib dijalankan elevated oleh pemanggil
# (mis. YurLaps lewat PowerShell Start-Process -Verb RunAs); tanpa itu
# wdi_prepare_driver gagal membuat usb_device.cat (-19). Jangan menjalankannya
# untuk sekadar memeriksa hasil build; cukup periksa ukurannya.

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$VendorWin = Join-Path $Root "vendor\win"
$Target = Join-Path $VendorWin "wdi-simple.exe"
$License = Join-Path $VendorWin "LICENSE-libwdi.txt"
$Provenance = Join-Path $VendorWin "WDI-SIMPLE-SOURCE.txt"
$LibwdiVersion = "v1.5.1"

if ((Test-Path $Target) -and (Test-Path $License) -and (Test-Path $Provenance)) {
    Write-Host "OK: wdi-simple.exe dan berkas lisensinya sudah ada di $VendorWin"
    exit 0
}

function Find-MSBuild {
    $cmd = Get-Command msbuild.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
    if (Test-Path $vswhere) {
        $found = & $vswhere -latest -products * -requires Microsoft.Component.MSBuild `
            -find "MSBuild\**\Bin\MSBuild.exe" | Select-Object -First 1
        if ($found -and (Test-Path $found)) { return $found }
    }
    return $null
}

function Find-SevenZip {
    $cmd = Get-Command 7z.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($path in @("$env:ProgramFiles\7-Zip\7z.exe",
                        "${env:ProgramFiles(x86)}\7-Zip\7z.exe")) {
        if (Test-Path $path) { return $path }
    }
    return $null
}

$msbuild = Find-MSBuild
if (-not $msbuild) {
    throw "MSBuild tidak ditemukan. Pasang Visual Studio Build Tools (C++ workload) atau jalankan langkah setup-msbuild di CI."
}
$sevenZip = Find-SevenZip
if (-not $sevenZip) {
    throw "7-Zip tidak ditemukan. Pasang 7-Zip agar arsip libusbK dapat diekstrak."
}

$WorkBase = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [System.IO.Path]::GetTempPath() }
$Work = Join-Path $WorkBase "yurlaps-libwdi"
if (Test-Path $Work) { Remove-Item $Work -Recurse -Force }
New-Item -ItemType Directory -Path $Work | Out-Null
New-Item -ItemType Directory -Path $VendorWin -Force | Out-Null
$Src = Join-Path $Work "libwdi"

Write-Host "Mengunduh libwdi $LibwdiVersion..."
& git clone --depth 1 --branch $LibwdiVersion https://github.com/pbatard/libwdi.git $Src
if ($LASTEXITCODE -ne 0) { throw "git clone libwdi gagal" }
$commit = (& git -C $Src rev-parse HEAD).Trim()

Push-Location $Src
try {
    Write-Host "Menyiapkan WDK, libusb-win32, dan libusbK..."
    Invoke-WebRequest "https://go.microsoft.com/fwlink/p/?LinkID=253170" -OutFile "wdk-redist.msi"
    Invoke-WebRequest "https://github.com/mcuee/libusb-win32/releases/download/release_1.4.0.0/libusb-win32-bin-1.4.0.0.zip" -OutFile "libusb0-redist.zip"
    Invoke-WebRequest "https://github.com/mcuee/libusbk/releases/download/V3.1.0.0/libusbK-3.1.0.0-bin.7z" -OutFile "libusbk-redist.7z"

    $wdkTarget = Join-Path $Src "wdk"
    $msiArgs = @("/a", "`"$Src\wdk-redist.msi`"", "/qn", "TARGETDIR=`"$wdkTarget`"")
    $msi = Start-Process msiexec.exe -ArgumentList $msiArgs -Wait -PassThru
    if ($msi.ExitCode -ne 0) { throw "Ekstraksi WDK gagal (kode $($msi.ExitCode))" }
    if (-not (Test-Path (Join-Path $wdkTarget "Windows Kits\8.0"))) {
        throw "Folder WDK hasil ekstraksi tidak sesuai (Windows Kits\8.0 tidak ada)"
    }

    Expand-Archive -Path "libusb0-redist.zip" -DestinationPath "." -Force
    & $sevenZip x "libusbk-redist.7z" "-o$Src" -y | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Ekstraksi libusbK gagal" }

    $libusb0 = Get-ChildItem -Directory -Filter "libusb-win32*" | Select-Object -First 1
    if (-not $libusb0) { throw "Folder libusb-win32 tidak ditemukan" }
    Move-Item $libusb0.FullName "libusb0"
    $libusbk = Get-ChildItem -Directory -Filter "libusbK*" | Select-Object -First 1
    if (-not $libusbk) { throw "Folder libusbK tidak ditemukan" }
    Move-Item $libusbk.FullName "libusbk"

    Write-Host "Build libwdi (x64 Release)..."
    # Nilai ini sama dengan BUILD_MACROS di workflow resmi libwdi. Harus dikirim
    # lewat /p:BuildMacros, bukan environment variable: buildsettings.props
    # mendefinisikan BuildMacros kosong sehingga nilai env akan tertimpa.
    # Perintah ditulis ke .cmd agar kutip bersarang diteruskan apa adanya.
    $buildCmd = Join-Path $Work "build-libwdi.cmd"
    $buildLine = '@echo off' + "`r`n" +
        '"' + $msbuild + '" "' + (Join-Path $Src "libwdi.sln") + '" /m /v:minimal ' +
        '/p:Configuration=Release /p:Platform=x64 ' +
        '/p:BuildMacros="WDK_DIR=\"../wdk/Windows Kits/8.0\";LIBUSB0_DIR=\"../libusb0\";LIBUSBK_DIR=\"../libusbk/bin\""'
    Set-Content -Path $buildCmd -Value $buildLine -Encoding ASCII
    & $buildCmd
    if ($LASTEXITCODE -ne 0) { throw "msbuild libwdi gagal" }

    $built = Join-Path $Src "x64\Release\examples\wdi-simple.exe"
    if (-not (Test-Path $built)) { throw "wdi-simple.exe tidak dihasilkan" }
    if ((Get-Item $built).Length -lt 1MB) {
        throw "wdi-simple.exe hasil build terlalu kecil; file pendukung driver tidak ter-embed"
    }

    Copy-Item $built $Target -Force
    Copy-Item (Join-Path $Src "COPYING-LGPL") $License -Force
    # Jangan beri nama variabel ini $provenance: PowerShell tidak membedakan
    # huruf besar/kecil, sehingga nilainya akan menimpa $Provenance (path).
    $provenanceText = @(
        "wdi-simple.exe - contoh CLI resmi libwdi",
        "Sumber: https://github.com/pbatard/libwdi",
        "Tag: $LibwdiVersion",
        "Commit: $commit",
        "Lisensi: LGPL-3.0 (lihat LICENSE-libwdi.txt)",
        "Dibangun oleh tools/build_wdi_simple.ps1; tidak dimodifikasi.",
        "wdi-simple x64 (libwdi v1.5.1) tidak membawa manifest RequireAdministrator;",
        "pemanggil wajib menjalankan seluruh proses wdi-simple elevated (UAC).",
        ""
    ) -join "`r`n"
    Set-Content -Path $Provenance -Value $provenanceText -Encoding UTF8
    Write-Host "OK: wdi-simple.exe -> $Target"
}
finally {
    Pop-Location
}
