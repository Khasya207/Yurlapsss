; ===========================================================================
;  Langkah driver WinUSB untuk installer utama YurLaps (NSIS/electron-builder)
;
;  Semua keputusan memakai exit code mesin YurLaps (bukan menebak path vendor):
;     --driver-status
;       0 = driver siap
;       2 = decoder terhubung, driver belum terpasang
;       3 = decoder belum terhubung
;       4 = status tidak dapat dipastikan
;     --install-driver
;       0 = berhasil
;       3 = decoder tidak terhubung
;       5 = izin administrator (UAC) diperlukan / dibatalkan / waktu habis
;       1 = pemasangan gagal
;
;  Pengguna dapat menghubungkan decoder saat installer masih terbuka lalu
;  memilih Coba Lagi. Pemasangan hanya berjalan setelah pengguna menyetujui;
;  installer utama berjalan per-user sehingga Windows menampilkan UAC. Mode
;  senyap (pembaruan otomatis) tidak menampilkan dialog apa pun.
; ===========================================================================

!include "LogicLib.nsh"

!macro customInstall
  ${IfNot} ${Silent}
    StrCpy $R0 "$INSTDIR\resources\engine\YurLapsEngine.exe"
    ${If} ${FileExists} "$R0"
      yl_driver_check:
        nsExec::ExecToStack '"$R0" --driver-status'
        Pop $R1
        Pop $R2
        ${If} $R1 == "0"
          DetailPrint "Driver WinUSB YurLaps Decoder sudah siap."
          Goto yl_driver_done
        ${ElseIf} $R1 == "2"
          DetailPrint "YurLaps Decoder terdeteksi; driver WinUSB belum terpasang."
          MessageBox MB_YESNO|MB_ICONQUESTION "YurLaps Decoder terdeteksi, tetapi driver WinUSB belum terpasang.$\r$\n$\r$\nPasang driver sekarang? Windows akan meminta izin administrator (UAC)." IDYES yl_driver_install IDNO yl_driver_done
          yl_driver_install:
            DetailPrint "Memasang driver WinUSB YurLaps Decoder..."
            nsExec::ExecToStack '"$R0" --install-driver'
            Pop $R1
            Pop $R2
            ${If} $R1 == "0"
              DetailPrint "Driver WinUSB YurLaps Decoder berhasil dipasang."
              MessageBox MB_OK|MB_ICONINFORMATION "Driver WinUSB berhasil dipasang.$\r$\n$\r$\nJika YurLaps Decoder belum terdeteksi, cabut lalu hubungkan kembali ke port USB, kemudian lanjutkan dan buka YurLaps."
              Goto yl_driver_done
            ${ElseIf} $R1 == "3"
              MessageBox MB_RETRYCANCEL|MB_ICONINFORMATION "YurLaps Decoder tidak terdeteksi saat pemasangan.$\r$\n$\r$\nHubungkan YurLaps Decoder ke port USB, lalu klik Coba Lagi. Klik Batal untuk melewati langkah ini." IDRETRY yl_driver_check IDCANCEL yl_driver_done
            ${ElseIf} $R1 == "5"
              MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Pemasangan driver memerlukan izin administrator (UAC), dibatalkan, atau waktu habis.$\r$\n$\r$\nSetujui dialog izin administrator (UAC) agar Windows menjalankan pemasang driver dengan hak administrator. Klik Coba Lagi untuk mengulang atau Batal untuk melewati langkah ini." IDRETRY yl_driver_install IDCANCEL yl_driver_done
            ${Else}
              MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Pemasangan driver belum berhasil.$\r$\n$\r$\nPastikan YurLaps Decoder terhubung ke port USB dan tutup aplikasi SDR lain, lalu klik Coba Lagi. Detail ada di %APPDATA%\YurLaps\driver-install.log. Klik Batal untuk melewati langkah ini." IDRETRY yl_driver_install IDCANCEL yl_driver_done
            ${EndIf}
        ${ElseIf} $R1 == "3"
          MessageBox MB_RETRYCANCEL|MB_ICONINFORMATION "YurLaps Decoder belum terdeteksi.$\r$\n$\r$\nHubungkan YurLaps Decoder ke port USB, lalu klik Coba Lagi. Klik Batal untuk melewati langkah driver ini." IDRETRY yl_driver_check IDCANCEL yl_driver_done
        ${Else}
          MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Status driver WinUSB belum dapat dipastikan.$\r$\n$\r$\nPastikan YurLaps Decoder terhubung, lalu klik Coba Lagi. Klik Batal untuk melewati langkah driver ini." IDRETRY yl_driver_check IDCANCEL yl_driver_done
        ${EndIf}
    ${EndIf}
  ${EndIf}
  yl_driver_done:
  Nop
!macroend
