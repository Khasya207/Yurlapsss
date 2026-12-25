; ===========================================================================
;  Inno Setup script - installer YurLaps untuk Windows
;
;  Cara pakai:
;    1. Build dulu aplikasinya:  pyinstaller --noconfirm --clean stintlab.spec
;    2. Buka file ini di Inno Setup 6 (https://jrsoftware.org/isdl.php)
;    3. Build > Compile  ->  dist\YurLaps-Setup-<versi>.exe
;
;  Yang dilakukan installer:
;    * meminta hak Administrator HANYA untuk pemasangan (UAC satu kali),
;    * menyalin aplikasi ke Program Files,
;    * membuat shortcut Start Menu + (opsional) Desktop,
;    * mendukung **pembaruan dalam satu klik**: aplikasi mengunduh zip versi baru
;      lalu menjalankan installer ini dengan /UPDATEZIP=<file.zip>, dan installer
;      memasang versi tersebut tanpa unduh ulang,
;    * menawarkan **pasang driver YurLaps Decoder (WinUSB)** - bisa dilewati,
;      dan bisa diulang kapan saja dari dalam aplikasi (halaman Decoder),
;    * mendaftarkan YurLaps di "Apps & features" supaya mudah di-uninstall.
;
;  Yang TIDAK dilakukan installer: menyentuh data pengguna
;  (%APPDATA%\YurLaps tetap utuh saat uninstall/reinstall).
; ===========================================================================

#define AppName "YurLaps"
#define AppVersion "0.6.2"
#define AppPublisher "YurLaps"
#define AppExeName "YurLaps.exe"

; --- path opsional -----------------------------------------------------------
; Ikon hanya dipakai kalau filenya ada. Tanpa cek ini, Inno berhenti dengan
; "The system cannot find the file specified" hanya karena satu file hilang.
#define HasIcon FileExists(SourcePath + "\assets\yurlaps.ico")

[Setup]
AppId={{7C4E1B62-9C3A-4E7B-9A2D-STINTLAB0001}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
OutputDir=..\dist
; Nama sengaja BEDA dari installer utama (electron-builder) supaya tidak
; tertimpa: electron-builder menghasilkan YurLaps-Setup-<versi>.exe lebih dulu,
; Inno menulis sesudahnya. Installer ini hanya dipakai untuk mode pembaruan
; /UPDATEZIP (memasang paket penuh + memperbarui lewat zip).
OutputBaseFilename=YurLaps-Setup-{#AppVersion}-full
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Driver butuh admin; aplikasinya sendiri tidak.
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#AppExeName}
DisableProgramGroupPage=yes
CloseApplications=yes
#if HasIcon
SetupIconFile=..\assets\yurlaps.ico
#endif

[Languages]
; Inno hanya menyediakan pesan bawaan berbahasa Inggris; teks aplikasi tetap
; berbahasa Indonesia.
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Buat shortcut di Desktop"; GroupDescription: "Shortcut:"
Name: "installdriver"; Description: "Pasang driver YurLaps Decoder (WinUSB) - hubungkan decoder lebih dulu"; GroupDescription: "YurLaps Decoder:"; Flags: checkedonce

[Files]
Source: "..\dist\YurLaps\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{group}\Setelan & Data ({#AppName})"; Filename: "{app}\{#AppExeName}"; Parameters: "--open-folder"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
; Driver WinUSB ditangani di [Code] (EnsureDriver) supaya bisa memberi tahu
; pengguna ketika decoder belum terhubung dan melewati mode pembaruan senyap.

; Jalankan aplikasi
;    Saat dipanggil sebagai pembaruan (/UPDATEZIP) aplikasi TIDAK dijalankan:
;    pengguna membuka YurLaps sendiri, jadi tidak ada jendela yang muncul tiba-tiba.
Filename: "{app}\{#AppExeName}"; Description: "Jalankan {#AppName}"; \
  Flags: nowait postinstall skipifsilent; Check: not IsUpdateMode

[UninstallDelete]
; JANGAN hapus %APPDATA%\YurLaps - data sesi & pembalap milik pengguna.
Type: filesandordirs; Name: "{app}\vendor"

[Code]
// Bagian ini hanya memakai komentar "//".

// Mode pembaruan: aplikasi memanggil installer ini dengan /UPDATEZIP=<file.zip>.
// Nilainya dibaca lewat konstanta param:UPDATEZIP.
function IsUpdateMode: Boolean;
begin
  Result := ExpandConstant('{param:UPDATEZIP}') <> '';
end;

// Kutip satu nilai untuk PowerShell: 'teks'
function PsQuote(const S: String): String;
begin
  Result := '''' + S + '''';
end;

// Jalankan mesin YurLaps tanpa jendela dan ambil exit code-nya.
// Exit code CLI: 0 driver siap, 2 perlu dipasang, 3 decoder belum terhubung,
// 4 status tidak dapat dipastikan.
function RunEngine(const Params: String; var Code: Integer): Boolean;
var
  EngineExe: String;
begin
  EngineExe := ExpandConstant('{app}\resources\engine\YurLapsEngine.exe');
  Result := FileExists(EngineExe) and
            Exec(EngineExe, Params, '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

// Tawarkan pemasangan driver hanya jika decoder terhubung. Pemasangan tetap
// memakai mesin YurLaps (wdi-simple), bukan path vendor yang bisa berubah.
procedure EnsureDriver;
var
  Code: Integer;
begin
  if not RunEngine('--driver-status', Code) then
  begin
    MsgBox('Mesin YurLaps tidak ditemukan. Pasang ulang aplikasi, lalu buka ' +
           'YurLaps > Decoder untuk memasang driver.', mbError, MB_OK);
    exit;
  end;
  case Code of
    0: Log('Driver WinUSB sudah siap.');
    2:
      begin
        if MsgBox('Driver WinUSB untuk YurLaps Decoder belum terpasang.' + #13#10 + #13#10 +
                  'Pasang sekarang? Windows akan meminta izin administrator.',
                  mbConfirmation, MB_YESNO) = IDYES then
        begin
          if not RunEngine('--install-driver', Code) then
            MsgBox('Mesin YurLaps tidak dapat menjalankan pemasang driver. ' +
                   'Pasang ulang aplikasi, lalu buka YurLaps > Decoder.',
                   mbError, MB_OK)
          else if Code = 5 then
            MsgBox('Pemasangan driver memerlukan izin administrator (UAC), ' +
                   'dibatalkan, atau waktu habis.' + #13#10 + #13#10 +
                   'Setujui dialog izin administrator (UAC), lalu coba lagi dari ' +
                   'YurLaps > Decoder. Detail ada di ' +
                   '%APPDATA%\YurLaps\driver-install.log.', mbError, MB_OK)
          else if Code <> 0 then
            MsgBox('Pemasangan driver belum berhasil. Pastikan YurLaps Decoder ' +
                   'terhubung ke port USB dan tutup aplikasi SDR lain.' + #13#10 + #13#10 +
                   'Detail ada di %APPDATA%\YurLaps\driver-install.log. Buka ' +
                   'YurLaps > Decoder untuk mencoba lagi.', mbError, MB_OK);
        end;
      end;
    3:
      MsgBox('YurLaps Decoder belum terhubung. Hubungkan decoder ke port USB, ' +
             'lalu buka YurLaps > Decoder > Pasang driver.', mbInformation, MB_OK);
  else
    MsgBox('Status driver WinUSB belum dapat dipastikan. Buka YurLaps > Decoder ' +
           'untuk petunjuk pemasangan.', mbInformation, MB_OK);
  end;
end;

// Catatan: JANGAN memeriksa folder 'dist' di sini.
// Setup.exe yang sudah didistribusikan berada di folder unduhan pengguna,
// sehingga pemeriksaan terhadap folder build akan selalu gagal dan menghalangi
// pemasangan. Kelengkapan file build sudah diperiksa saat compile ([Files]).

// --- mode pembaruan ---------------------------------------------------------
// Aplikasi mengunduh zip rilis baru, lalu menjalankan installer ini dengan
//   YurLaps-Setup.exe /VERYSILENT /UPDATEZIP=<file.zip>
// Installer tetap memasang seluruh paket (pintasan, uninstaller, entri
// "Apps & features" selalu sinkron), lalu menimpa isinya dengan isi zip.
procedure ApplyUpdateZip;
var
  rc: Integer;
  tmp, base, zipFile, psFile, script: String;
begin
  zipFile := ExpandConstant('{param:UPDATEZIP}');
  if not FileExists(zipFile) then
  begin
    Log('Zip pembaruan tidak ditemukan: ' + zipFile);
    exit;
  end;
  tmp  := ExpandConstant('{tmp}\yurlaps-update');
  base := ExpandConstant('{app}');
  ForceDirectories(tmp);
  // Skrip PowerShell ditulis ke file dulu lalu dijalankan dengan -File.
  // Satu baris perintah penuh tanda kutip bertumpuk terlalu mudah salah.
  psFile := tmp + '\extract.ps1';
  script := 'Add-Type -AssemblyName System.IO.Compression.FileSystem' + #13#10 +
            '[System.IO.Compression.ZipFile]::ExtractToDirectory(' +
            PsQuote(zipFile) + ', ' + PsQuote(tmp) + ')' + #13#10;
  SaveStringToFile(psFile, script, False);
  Exec('powershell', '-NoProfile -ExecutionPolicy Bypass -File "' + psFile + '"',
       '', SW_HIDE, ewWaitUntilTerminated, rc);
  // robocopy ada di semua Windows 8/8.1/10/11; data pengguna tidak disentuh
  Exec('robocopy', '"' + tmp + '" "' + base + '" /E /R:2 /W:1 /NFL /NDL /NJH /NJS ' +
       '/XD "' + base + '\data" /XF portable.txt', '', SW_HIDE,
       ewWaitUntilTerminated, rc);
  DelTree(tmp, True, True, True);
  Log('Isi zip pembaruan dipasang (kode ' + IntToStr(rc) + ')');
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    Log('YurLaps ' + '{#AppVersion}' + ' terpasang di ' + ExpandConstant('{app}'));
    if IsUpdateMode() then
      ApplyUpdateZip()
    else if (not WizardSilent()) and WizardIsTaskSelected('installdriver') then
      EnsureDriver();
  end;
end;
