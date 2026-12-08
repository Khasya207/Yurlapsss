; ===========================================================================
;  Langkah driver WinUSB untuk installer utama YurLaps (NSIS/electron-builder)
;
;  Dipanggil otomatis setelah file aplikasi disalin. Semua keputusan memakai
;  exit code mesin YurLaps (bukan menebak path vendor):
;     0 = driver siap
;     2 = decoder terhubung, driver belum terpasang
;     3 = decoder belum terhubung
;     4 = status tidak dapat dipastikan
;
;  Pemasangan hanya berjalan bila pengguna menyetujui. Windows tetap
;  menampilkan UAC karena installer utama YurLaps berjalan per-user.
;  Mode senyap (pembaruan otomatis) tidak menampilkan dialog apa pun.
; ===========================================================================

!include "LogicLib.nsh"

!macro customInstall
  ${IfNot} ${Silent}
    StrCpy $R0 "$INSTDIR\resources\engine\YurLapsEngine.exe"
    ${If} ${FileExists} "$R0"
      nsExec::ExecToStack '"$R0" --driver-status'
      Pop $R1
      Pop $R2
      ${If} $R1 == "0"
        DetailPrint "Driver WinUSB YurLaps Decoder sudah siap."
      ${ElseIf} $R1 == "2"
        MessageBox MB_YESNO|MB_ICONQUESTION "Driver WinUSB untuk YurLaps Decoder belum terpasang.$\r$\n$\r$\nPasang sekarang? Windows akan meminta izin administrator." IDYES yl_driver_install IDNO yl_driver_done
        yl_driver_install:
          DetailPrint "Memasang driver WinUSB YurLaps Decoder..."
          nsExec::ExecToStack '"$R0" --install-driver'
          Pop $R1
          Pop $R2
          ${If} $R1 != "0"
            MessageBox MB_OK|MB_ICONEXCLAMATION "Pemasangan driver belum berhasil. Buka YurLaps, lalu gunakan halaman Decoder > Pasang driver."
          ${EndIf}
          Goto yl_driver_done
      ${ElseIf} $R1 == "3"
        MessageBox MB_OK|MB_ICONINFORMATION "YurLaps Decoder belum terhubung.$\r$\n$\r$\nHubungkan decoder ke port USB, lalu buka YurLaps > Decoder > Pasang driver."
      ${Else}
        MessageBox MB_OK|MB_ICONINFORMATION "Status driver WinUSB belum dapat dipastikan. Buka YurLaps > Decoder untuk petunjuk pemasangan."
      ${EndIf}
    ${EndIf}
  ${EndIf}
  yl_driver_done:
  Nop
!macroend
