"""English translations for dynamic UI messages, confirmations, and errors."""

EXACT = {
    # Toasts and session state
    "Track ditambahkan": "Track added",
    "Track diperbarui": "Track updated",
    "Track dihapus": "Track deleted",
    "Track aktif diperbarui": "Active track updated",
    "Pengaturan timing track disimpan": "Track timing settings saved",
    "Sesi Practice ditutup": "Practice session closed",
    "Sesi ini sudah diimpor": "This session was already imported",
    "Sesi lokal dihapus": "Local session deleted",
    "Sesi practice": "Practice session",
    "Sesi race dibuang": "Race session discarded",
    "Sesi dinonaktifkan": "Session deactivated",
    "Sesi direset": "Session reset",
    "Sesi dibuang.": "Session discarded.",
    "Sesi dibuang. Tekan Reset untuk race berikutnya.":
        "Session discarded. Press Reset for the next race.",
    "Sesi tersimpan.": "Session saved.",
    "Sesi tersimpan dan masuk antrean sinkronisasi. Tekan Reset untuk race berikutnya.":
        "Session saved and added to the sync queue. Press Reset for the next race.",
    "Sesi akan masuk ke Hasil Quick Race.": "The session will be added to Quick Race Results.",
    "Sesi selesai. Pilih Simpan / buang sesi sebelum Reset.":
        "Session finished. Choose Save / discard session before Reset.",
    "Simpan atau buang sesi sebelum Reset":
        "Save or discard the session before Reset",
    "Simpan atau buang sesi lalu Reset terlebih dahulu":
        "Save or discard the session, then Reset first",
    "Sesi dihentikan": "Session stopped",
    "Sesi belum dapat diaktifkan": "The session cannot be activated yet",
    "Sesi dihapus dan sinkronisasi penghapusan dijadwalkan":
        "Session deleted and its removal queued for synchronization",
    "Sesi tidak dapat dihapus": "The session cannot be deleted",
    "Sesi aktif. Tekan Start di tab Timing.":
        "Session active. Press Start in the Timing tab.",
    "Sesi berjalan. Lap tercatat dari decoder.":
        "Session running. Laps are recorded from the decoder.",
    "Sesi belum punya hasil. Aktifkan dari tab Sesi.":
        "The session has no result yet. Activate it from the Sessions tab.",
    "Sesi selesai": "Session finished",
    "Sesi selesai · ": "Session finished · ",
    "Sesi berikutnya": "Next session",
    "Sesi Event": "Event session",
    "Status sesi Event": "Event session status",
    "Stop timing Event?": "Stop Event timing?",
    "Stop timing sesi ": "Stop timing for session ",
    "Timing Event sedang berjalan. Setup tidak dapat disimpan sampai sesi selesai.":
        "Event timing is running. Setup cannot be saved until the session ends.",
    "Timing dihentikan. Simpan hasil atau reset sesi.":
        "Timing stopped. Save the result or reset the session.",
    "Timing dilanjutkan tanpa menunggu status decoder.":
        "Timing resumed without waiting for decoder status.",
    "Timing sesi dihentikan. Simpan hasil atau reset sesi.":
        "Session timing stopped. Save the result or reset the session.",
    "Timing sesi dimulai": "Session timing started",
    "Timing sesi selesai · simpan hasil atau reset sesi":
        "Session timing finished · save the result or reset the session",
    "Timing sesi belum berjalan": "Session timing has not started",
    "Mulai timing": "Start timing",
    "Buka timing": "Open timing",
    "SELESAI": "FINISHED",
    "MENUNGGU HASIL": "WAITING FOR RESULT",
    "Siap. Tekan Start untuk memulai countdown.":
        "Ready. Press Start to begin the countdown.",
    "Pilih peserta, lalu Start.": "Select entrants, then press Start.",
    "Pilih peserta dulu": "Select entrants first",
    "Pilih track agar lokasi dan rekor Event benar.":
        "Choose a track so the Event location and records are correct.",
    "Pilih track di menu Track": "Choose a track in the Track menu",
    "Pilih kelas Event": "Choose an Event class",
    "Pilih kelas lalu buat jadwal sesi": "Choose classes, then generate the session schedule",
    "Pilih class dari katalog": "Choose a class from the catalog",
    "Pilih member": "Choose a member",
    "Pilih mobil": "Choose a car",
    "Pilih transponder": "Choose a transponder",
    "Pilih club": "Choose a club",
    "Pilih minimal satu kelas": "Select at least one class",
    "Pilih minimal satu kelas.": "Select at least one class.",
    "Pilih kelas yang tersedia": "Choose an available class",
    "Pilih kelas Event yang tersedia": "Choose an available Event class",
    "Pilih member club atau tambah tamu. Transponder boleh dipakai di beberapa kelas.":
        "Choose a club member or add a guest. A transponder may be used in several classes.",

    # Race actions
    "Hasil disimpan · lanjut ke ": "Result saved · continuing to ",
    "Hasil sesi disimpan": "Session result saved",
    "Sesi masuk ke Hasil Quick Race dan otomatis menunggu sinkronisasi.":
        "The session is added to Quick Race Results and automatically waits to synchronize.",
    "Sesi tersimpan dan masuk antrean sinkronisasi. Tekan Reset untuk race berikutnya.":
        "Session saved and added to the sync queue. Press Reset for the next race.",
    "Sesi tersimpan.": "Session saved.",
    "Sesi sedang berjalan — gain tidak diubah. Selesaikan sesi dulu.":
        "A session is running — gain was not changed. Finish the session first.",
    "Gain disimpan": "Gain saved",
    "Gain disimpan.": "Gain saved.",
    "Ubah gain": "Change gain",
    "Ubah gain decoder?": "Change decoder gain?",
    "Simpan sesi kosong?": "Save an empty session?",
    "Belum ada lap tercatat. Tetap simpan sesi kosong?":
        "No laps recorded. Save an empty session anyway?",
    "Buang sesi?": "Discard session?",
    "Buang sesi ini? Lap yang tercatat akan hilang.":
        "Discard this session? Recorded laps will be lost.",
    "Batal, lanjut race": "Cancel, continue race",
    "Stop quick race?": "Stop Quick Race?",
    "Simpan sesi": "Save session",
    "Masuk ke history & antrean sync": "Add to history & sync queue",
    "Hapus sesi?": "Delete session?",
    "Hapus sesi ini dari perangkat dan website?":
        "Delete this session from the device and website?",
    "Hapus sesi practice?": "Delete practice session?",
    "Hapus sesi practice ini dari komputer?":
        "Delete this practice session from the computer?",
    "Hapus salinan sesi ini dari komputer? Sesi yang sudah tersinkron tetap ada di website.":
        "Delete this session copy from the computer? Sessions already synchronized remain on the website.",
    "Hapus hasil sesi": "Delete session result",
    "Reset hasil": "Reset result",
    "Reset hasil sesi?": "Reset session result?",
    "Reset hasil sesi terlebih dahulu sebelum membuat ulang jadwal":
        "Reset the session result before regenerating the schedule",
    "Reset sesi lebih dahulu untuk mengubah preset":
        "Reset the session before changing the preset",
    "Reset sesi sebelum mengubah track": "Reset the session before changing the track",
    "Reset start": "Reset start",
    "Reset start driver?": "Reset this driver's start?",
    "Reset hasil driver?": "Reset this driver's result?",
    "Reset start driver ini? Semua lap dan baseline driver dihapus; driver menjadi DNS jika race dihentikan.":
        "Reset this driver's start? All laps and the driver's baseline are removed; the driver becomes DNS if the race is stopped.",
    "Reset driver": "Reset driver",
    "Tutup Practice?": "Close Practice?",
    "Tutup semua sesi Practice aktif dan simpan hasilnya sekarang?":
        "Close all active Practice sessions and save the results now?",
    "Tutup sesi": "Close session",

    # Lap corrections and warnings
    "Lap diperiksa": "Lap reviewed",
    "Lap ditandai benar": "Lap marked correct",
    "Lap benar": "Lap correct",
    "gabungan": "merged",
    "terlalu panjang": "too long",
    "terlalu pendek": "too short",
    "nyata": "real",
    "Semua lap pada driver ini ditandai benar":
        "All laps for this driver are marked correct",
    "Tandai semua lap benar": "Mark all laps correct",
    "Tambah satu lap estimasi": "Add one estimated lap",
    "Hapus/gabung lintasan ini": "Remove/merge this crossing",
    "Undo koreksi": "Undo correction",
    "Pratinjau tindakan": "Action preview",
    "Pecah": "Split",
    "Gabung": "Merge",
    "Pecah lap ini menjadi estimasi dan sisa nyata":
        "Split this lap into an estimate and the real remainder",
    "Gabungkan lap ini ke lap berikutnya":
        "Merge this lap into the next lap",
    "Hapus lap terakhir": "Delete the last lap",
    "Pecah tidak tersedia": "Split is not available",
    "Hapus → lap terakhir dihapus": "Delete → the last lap is removed",
    "Tinjau berikutnya": "Review next",
    "Tinjau sekarang": "Review now",
    "Tetap simpan": "Save anyway",
    "Simpan & kunci": "Save & lock",
    "Simpan & kunci hasil?": "Save & lock results?",
    "Hasil akan dikunci.": "The results will be locked.",
    "Setelah disimpan, lap tidak bisa dikoreksi lagi.":
        "Once saved, laps can no longer be corrected.",
    "Penjelasan koreksi": "Correction details",
    "Tindakan lain": "Other actions",
    "Lihat History": "Open History",
    "Koreksi ditutup": "Correction closed",
    "Koreksi langsung": "Live correction",
    "Koreksi sebelum disimpan": "Correct before saving",
    "Hasil tersimpan · masih bisa dikoreksi":
        "Result saved · corrections still open",
    "Koreksi dibuka sampai sesi berikutnya di kelas ini dimulai. Finalisasi Event mengunci semua hasil.":
        "Corrections stay open until the next session in this class starts. Finalizing the Event locks every result.",
    "Perubahan langsung memperbarui klasemen sesi Event. Hasil Event belum final sampai Finalisasi Event.":
        "Changes update the Event session standings immediately. Event results are not final until the Event is finalized.",
    "Perubahan langsung memperbarui klasemen. Menyimpan hasil mengunci sesi ini secara permanen.":
        "Changes update the standings immediately. Saving the result locks this session permanently.",
    "Sesi ini tidak dapat dikoreksi.": "This session cannot be corrected.",
    "Semua lap sudah ditinjau": "Every lap has been reviewed",
    "Lap dipecah menjadi dua": "Lap split into two",
    "Lap digabung ke lap berikutnya": "Lap merged into the next lap",
    "Lap terakhir dihapus": "The last lap was removed",
    "Driver direset (DNS)": "Driver reset (DNS)",
    "Reset start driver (DNS)": "Reset driver start (DNS)",
    "Reset hasil driver (DNS)": "Reset driver result (DNS)",
    "Hasil sudah disimpan & terkunci": "The result is saved & locked",
    "Hasil sudah disimpan & terkunci.": "The result is saved & locked.",
    "Sesi sudah dibuang": "The session has been discarded",
    "Sesi sudah dibuang. Tidak ada hasil yang disimpan.":
        "The session was discarded. No result was saved.",
    "Sesi tersimpan & terkunci. Tekan Reset untuk race berikutnya.":
        "Session saved & locked. Press Reset for the next race.",
    "Hasil tersimpan & terkunci. Lap tidak bisa dikoreksi lagi.":
        "Result saved & locked. Laps can no longer be corrected.",
    "Race masih berjalan. Menyimpan sekarang akan menghentikan sesi dan mengunci hasil.":
        "The race is still running. Saving now stops the session and locks the result.",
    "Sesi sudah dihentikan. Menyimpan sekarang akan mengunci hasil.":
        "The session has stopped. Saving now locks the result.",
    "Belum ada lap tercatat. Tetap simpan sesi kosong dan kunci hasil?":
        "No laps recorded. Save an empty session and lock the result anyway?",
    "Tinjau dulu, atau tetap simpan dan kunci hasil.":
        "Review them first, or save anyway and lock the result.",
    "Hasil masuk History Quick Race dan antrean sinkronisasi. Data tetap aman saat offline, lalu terkirim otomatis saat online dan club terhubung.":
        "The result enters Quick Race History and the sync queue. Data stays safe offline, then uploads automatically when online and the club is connected.",
    "Belum ada lap pada sesi ini.": "There are no laps in this session yet.",
    "Arsip · koreksi ditutup": "Archived · corrections closed",
    "Event final · koreksi ditutup": "Event final · corrections closed",
    "Bisa dikoreksi sampai sesi berikutnya dimulai":
        "Can be corrected until the next session starts",
    "Terkunci · sesi berikutnya sudah dimulai":
        "Locked · the next session has started",
    "Terkunci · Event sudah final": "Locked · the Event is final",
    "Koreksi lap tersedia sebelum disimpan":
        "Lap correction is available before saving",
    "Siap dijalankan": "Ready to run",
    "Belum ada hasil": "No result yet",
    "Semua sesi sudah tersimpan, tetapi Event belum final. Koreksi lap masih dibuka sampai Finalisasi Event. Finalisasi mengunci hasil untuk website dan menutup semua koreksi.":
        "Every session is saved, but the Event is not final yet. Lap corrections stay open until the Event is finalized. Finalizing locks the results for the website and closes every correction.",
    "Hasil sesi sudah tersimpan dan dikunci oleh Finalisasi Event.":
        "The session result is saved and locked by Event finalization.",
    "Hasil sesi sudah tersimpan dan terkunci karena sesi berikutnya sudah dimulai.":
        "The session result is saved and locked because the next session has started.",
    "Koreksi lap dibuka sampai sesi berikutnya di kelas ini dimulai; Finalisasi Event menutup semua koreksi.":
        "Lap corrections stay open until the next session in this class starts; finalizing the Event closes every correction.",
    "Race selesai otomatis. Periksa klasemen, lalu tekan Simpan sesi.":
        "The race finished automatically. Check the standings, then press Save session.",
    "Hasil sesi sudah dihentikan. Simpan sesi atau reset sesi.":
        "The session has stopped. Save the session or reset it.",
    "Simpan sesi atau reset sesi.": "Save the session or reset it.",
    "Simpan sesi untuk melihat klasemen Event. Hasil kualifikasi hanya dipakai untuk grid final.":
        "Save the session to see the Event standings. Qualifying results are only used for the final grid.",
    "Timing dihentikan. Simpan sesi atau reset sesi.":
        "Timing stopped. Save the session or reset it.",
    "Timing sesi dihentikan. Simpan sesi atau reset sesi.":
        "Session timing stopped. Save the session or reset it.",
    "Sesi disimpan · koreksi masih dibuka sampai sesi berikutnya":
        "Session saved · corrections stay open until the next session",
    "Kunci hasil untuk website dan tutup semua koreksi. Event final tidak dapat diubah lagi.":
        "Lock the results for the website and close every correction. A final Event can no longer be changed.",
    "Hasil final & terkunci": "Final result & locked",
    "History bersifat baca-saja. Lap tidak bisa dikoreksi di sini.":
        "History is read-only. Laps cannot be corrected here.",
    "Lap perlu diperiksa sebelum disimpan":
        "lap needs review before saving",
    "lap perlu diperiksa sebelum disimpan":
        "lap needs review before saving",
    "Koreksi lap diterapkan": "Lap correction applied",
    "Koreksi dibatalkan": "Correction undone",
    "Koreksi lap tersedia saat sesi berjalan atau setelah hasil disimpan":
        "Lap correction is available while the session is running or after the results are saved",
    "Koreksi lap sesi ini": "Correct laps in this session",
    "Koreksi lap belum tersedia": "Lap correction is not available yet",
    "Koreksi lap hanya tersedia pada sesi yang sudah tersimpan":
        "Lap correction is only available for a saved session",
    "Reset hasil driver ini? Semua lap tersimpan dihapus dan driver menjadi DNS.":
        "Reset this driver's result? All saved laps are removed and the driver becomes DNS.",
    "Belum ada koreksi untuk dibatalkan":
        "There is no correction to undo",
    "Aksi koreksi tidak dikenal": "Unknown correction action",
    "Belum ada lap untuk dikoreksi": "There are no laps to correct",
    "Lap yang dipilih sudah berubah; muat ulang detail driver":
        "The selected lap has changed; reload the driver details",
    "Pilih lap yang akan dikoreksi": "Choose a lap to correct",
    "Lap yang dipilih tidak ditemukan": "The selected lap was not found",
    "Lap terlalu pendek untuk dibagi": "The lap is too short to split",
    "Sesi ini belum memiliki lap tersimpan.":
        "This session has no saved laps yet.",
    "Sesi tidak ditemukan.": "Session not found.",
    "Lap yang ditinjau sudah berubah":
        "The lap being reviewed has changed",
    "Lap yang ditinjau tidak ditemukan":
        "The lap being reviewed was not found",
    "Sesi belum tersimpan": "The session is not saved yet",
    "Event sudah dipublikasikan atau final":
        "The Event is published or final",
    "Sesi berikutnya sudah dimulai": "The next session has already started",
    "Sesi belum selesai": "The session is not finished yet",
    "Sesi sudah terkunci karena sesi setelahnya sudah dimulai":
        "The session is locked because a later session has already started",
    "Masih ada race Event yang berjalan":
        "Another Event race is still running",
    "id Event, id sesi, dan aksi wajib diisi":
        "Event id, session id, and action are required",
    "Selesaikan race Event sebelum mengoreksi lap":
        "Finish the Event race before correcting laps",
    "Race selesai otomatis. Periksa klasemen, lalu tekan Simpan hasil.":
        "The race finished automatically. Check the standings, then press Save results.",
    "Hasil sesi sudah tersimpan.":
        "The session result is already saved.",
    "Hasil sesi sudah tersimpan. Koreksi lap masih tersedia sampai sesi berikutnya dimulai.":
        "The session result is already saved. Lap correction stays available until the next session starts.",
    "Hasil sesi sudah tersimpan dan terkunci.":
        "The session result is already saved and locked.",
    "Hasil sesi sudah tersimpan dan dipublikasikan.":
        "The session result is already saved and published.",
    "Semua sesi sudah tersimpan. Finalisasi mengunci hasil untuk website dan mematikan semua koreksi.":
        "Every session is saved. Finalizing locks the results for the website and disables all corrections.",
    "Finalisasi Event?": "Finalize the Event?",
    "Finalisasi Event? Hasil akan dikirim sebagai final ke website dan seluruh koreksi dikunci. Tindakan ini tidak dapat dibatalkan.":
        "Finalize the Event? The results are sent to the website as final and every correction is locked. This cannot be undone.",
    "Finalisasi": "Finalize",
    "Finalisasi tersedia setelah semua sesi tersimpan":
        "Finalizing becomes available once every session is saved",
    "Semua sesi harus tersimpan sebelum finalisasi":
        "Every session must be saved before finalizing",
    "Event difinalkan": "Event finalized",
    "Kunci hasil untuk website. Event final tidak dapat diubah lagi.":
        "Lock the results for the website. A final Event can no longer be changed.",
    "Simpan tanpa meninjau lap?": "Save without reviewing laps?",

    # Event messages
    "Event baru dibuat. Lengkapi setup lalu simpan.":
        "New Event created. Complete the setup, then save.",
    "Event diarsipkan": "Event archived",
    "Event diarsipkan. Pulihkan dulu untuk mengubah.":
        "Event archived. Restore it before editing.",
    "Event dipulihkan": "Event restored",
    "Event sedang berjalan. Timing hanya tersedia di menu Event.":
        "An Event is running. Timing is available only in the Event menu.",
    "Event sudah final dan tidak dapat diubah.":
        "The Event is final and cannot be changed.",
    "Event yang sedang berjalan tidak dapat diarsipkan":
        "A running Event cannot be archived",
    "Format Event belum tersedia": "Event format is not available yet",
    "Format Event tidak memiliki fase aktif.":
        "The Event format has no active phase.",
    "Format belum diatur": "Format not set",
    "Format bergiliran mewajibkan semua driver menyelesaikan jumlah lap target.":
        "Staggered format requires every driver to complete the target lap count.",
    "Format terkunci karena jadwal sudah dibuat. Buat Event baru untuk format lain.":
        "The format is locked because the schedule was generated. Create a new Event for another format.",
    "Format lama: 2 heat + final A/B. Tetap terbaca untuk arsip.":
        "Legacy format: 2 heats + A/B finals. Still readable in archives.",
    "Setup Event disimpan": "Event setup saved",
    "Perubahan belum disimpan": "Changes not saved",
    "Semua perubahan tersimpan": "All changes saved",
    "Perubahan setup Event belum disimpan. Kembali ke daftar tanpa menyimpan?":
        "Event setup changes are not saved. Return to the list without saving?",
    "Perubahan setup Event belum disimpan. Tinggalkan Event tanpa menyimpan?":
        "Event setup changes are not saved. Leave the Event without saving?",
    "Batal": "Cancel",
    "Kembali": "Back",
    "Kembali tanpa menyimpan?": "Go back without saving?",
    "Tinggalkan Event?": "Leave the Event?",
    "Ganti format Event?": "Change the Event format?",
    "Ganti data peserta lokal dengan pendaftar online ini?":
        "Replace local entrant data with this online registration?",
    "Pertahankan peserta lokal dan abaikan pendaftaran online ini?":
        "Keep the local entrant and ignore this online registration?",
    "Kamu sudah logout": "You are signed out",
    "Profil akun": "Account profile",
    "Profil akun digunakan untuk sesi berikutnya":
        "The account profile will be used for the next session",
    "Club aktif diperbarui": "Active club updated",
    "Member, track, dan hasil memakai club ini.":
        "Members, tracks, and results use this club.",
    "Belum ada club yang dapat dikelola akun ini.":
        "This account cannot manage any club yet.",
    "Akun YurLaps": "YurLaps account",
    "Pilih club": "Choose a club",
    "Sinkronisasi…": "Synchronizing…",
    "Offline · data tersimpan lokal": "Offline · data saved locally",
    "Online · sinkronisasi otomatis": "Online · automatic synchronization",
    "Offline · login untuk sinkronisasi": "Offline · sign in to synchronize",
    "Offline · 0 sesi menunggu sinkronisasi": "Offline · 0 sessions waiting to sync",
    "Hapus tamu?": "Delete guest?",
    "Hapus tamu lokal ini? Hasil race yang sudah tersimpan tetap ada.":
        "Delete this local guest? Saved race results remain.",
    "Hapus track?": "Delete track?",
    "Hapus track ini? Sesi lama tetap tersimpan dengan nama track-nya.":
        "Delete this track? Old sessions keep the track name.",
    "Hapus preset?": "Delete preset?",
    "Hapus peserta?": "Delete entrant?",
    "Peserta dihapus": "Entrant deleted",
    "Peserta diperbarui": "Entrant updated",
    "Peserta ditambahkan": "Entrant added",
    "Peserta ditandai hadir": "Entrant checked in",
    "Peserta hadir ditandai · ": "Entrant checked in · ",
    "Semua peserta aktif ditandai hadir": "All active entrants checked in",
    "Semua peserta kelas terpilih ditandai hadir":
        "All entrants in the selected class checked in",
    "Mulai tanpa check-in?": "Start without check-in?",
    "Check-in selesai": "Check-in complete",
    "Buka check-in": "Open check-in",
    "Buka listening check-in": "Open listening check-in",
    "Atur sensor check-in per kelas di tab Peserta":
        "Configure sensor check-in per class in the Entrants tab",
    "Bila aktif, transponder peserta di kelas ini dapat menandai check-in race saat listening mode. Mode ini tidak mencatat lap dan bukan Practice.":
        "When active, an entrant's transponder can mark race check-in in listening mode. This mode does not record laps and is not Practice.",
    "Sensor check-in gagal disimpan": "Sensor check-in could not be saved",
    "Jadwal sesi dibuat": "Session schedule generated",
    "Jadwal sesi belum dibuat. Buat jadwal dari tab Setup terlebih dahulu.":
        "The session schedule has not been generated. Generate it from the Setup tab first.",
    "Jadwal kelas ini sudah memiliki hasil. ": "This class schedule already has results. ",
    "Sesi kelas ini sudah berjalan. ": "This class session is already running. ",
    "Peserta baru masuk. Jadwal lama dikosongkan — tekan Buat jadwal untuk menyusun ulang.":
        "New entrants joined. The old schedule was cleared — press Generate schedule to rebuild it.",
    "Hasil sesi disimpan": "Session result saved",
    "Hasil diimpor dan masuk antrean sinkronisasi otomatis":
        "Result imported and added to the automatic sync queue",
    "Impor hasil race?": "Import race result?",
    "Hasil Quick Race dan Practice tidak masuk ke Event.":
        "Quick Race and Practice results do not enter an Event.",
    "Klasemen Event": "Event standings",
    "Klasemen Event tampil setelah hasil final tersedia. Sementara ini urutan kualifikasi yang ditampilkan.":
        "Event standings appear after final results are available. For now the qualifying order is shown.",
    "Klasemen dihitung dari fase terakhir yang tersimpan. Rincian tiap ronde ada di bawah.":
        "Standings are calculated from the last saved phase. Round details are below.",
    "Klasemen dihitung dari hasil final. Rincian tiap ronde dan poin ada di bawah.":
        "Standings are calculated from final results. Round and point details are below.",
    "Klasemen sesi": "Session standings",
    "Klasemen, hasil per ronde, dan best lap valid tampil otomatis begitu sesi pertama disimpan dari aplikasi YurLaps. Tidak perlu tombol publikasi.":
        "Standings, round results, and valid best laps appear automatically once the first session is saved from the YurLaps app. No publish button is needed.",
    "Sesi belum dapat diaktifkan": "The session cannot be activated yet",
    "Sesi aktif. Tekan Start di tab Timing.":
        "Session active. Press Start in the Timing tab.",
    "Sesi berjalan. Lap tercatat dari decoder.":
        "Session running. Laps are recorded from the decoder.",
    "Sesi dihentikan": "Session stopped",
    "Sesi dinonaktifkan": "Session deactivated",
    "Sesi direset": "Session reset",

    # Decoder and device
    "Menunggu passing dari YurLaps Decoder.":
        "Waiting for a passing from YurLaps Decoder.",
    "YurLaps Decoder belum berjalan. Periksa perangkat dan driver USB.":
        "YurLaps Decoder is not running. Check the device and USB driver.",
    "YurLaps Decoder belum terhubung": "YurLaps Decoder is not connected",
    "Decoder belum terhubung": "Decoder not connected",
    "Decoder tidak terhubung": "Decoder not connected",
    "Status driver YurLaps Decoder belum tersedia.":
        "YurLaps Decoder driver status is not available yet.",
    "Status driver belum dapat dipastikan":
        "Driver status cannot be confirmed yet",
    "Driver WinUSB belum terpasang": "WinUSB driver is not installed",
    "Driver WinUSB selesai dipasang.": "WinUSB driver installed.",
    "Driver WinUSB siap": "WinUSB driver ready",
    "Memasang driver membutuhkan izin administrator (UAC).":
        "Installing the driver requires administrator permission (UAC).",
    "Menunggu izin Windows dan memasang driver…":
        "Waiting for Windows permission and installing the driver…",
    "Pemasang driver tidak tersedia.": "Driver installer is not available.",
    "Pemeriksaan perangkat selesai.": "Device check complete.",
    "Serial disimpan. Decoder sedang diaktifkan.":
        "Serial saved. The decoder is being activated.",
    "Terdeteksi, belum aktif": "Detected, not active",
    "Aktif otomatis saat tersambung": "Activates automatically when connected",
    "ID belum terbaca": "ID not read yet",
    "TTS belum diisi": "TTS name not set",
    "Tanpa kelas": "No class",
    "Tanpa detail teknis": "No technical details",

    # Generic controls
    "Simpan": "Save",
    "Batal": "Cancel",
    "Lanjutkan": "Continue",
    "Kembali": "Back",
    "Selesai": "Done",
    "Semua": "All",
    "semua": "all",
    "Semua ronde": "All rounds",
    "Semua lap": "All laps",
    "Semua hasil dihitung": "All results count",
    "Semua grup digabung per ronde": "All groups combined per round",
    "Tiap grup dinilai sendiri per ronde": "Each group is scored separately per round",
    "Semua pembalap memakai horn start yang sama.":
        "All drivers use the same start horn.",
    "Semua peserta · tanpa potong / re-seed":
        "All entrants · no cut / re-seed",
    "Semua tie-breaker sudah dipakai": "All tie-breakers used",
    "Tidak ada": "None",
    "Tidak ada passing dalam 30 detik.": "No passing within 30 seconds.",
    "Tersimpan di perangkat": "Saved on device",
    "Tampilkan semua": "Show all",
    "Tampilkan lagi Event ini di daftar dan website":
        "Show this Event again in the list and on the website",
    "Sembunyikan Event dari daftar aktif dan website tanpa menghapus datanya":
        "Hide the Event from the active list and website without deleting its data",
    "Pulihkan Event": "Restore Event",
    "Nonaktif": "Off",
    "Manual": "Manual",
    "Otomatis": "Automatic",
    "Hapus": "Delete",
    "Ubah": "Edit",
    "Edit": "Edit",
    "Lihat hasil": "View result",
    "Tambah peserta": "Add entrant",
    "Tambah track lokal": "Add local track",
    "Tutup": "Close",
    "Simpan hasil": "Save results",
    "Simpan sesi": "Save session",
    "Buang sesi": "Discard session",
    "Batal, lanjut race": "Cancel, continue race",
    "Gagal membaca file": "Could not read the file",
    "Gagal memuat data dari layanan lokal": "Could not load data from the local service",
    "Tidak bisa menghubungi layanan lokal YurLaps.":
        "Cannot reach the local YurLaps service.",
    "Layanan lokal belum terhubung": "Local service is not connected yet",
    "Tutup lalu jalankan ulang YurLaps.": "Close and restart YurLaps.",
    "Tutup lalu jalankan ulang YurLaps.</div></div></div>":
        "Close and restart YurLaps.</div></div></div>",
    "Permintaan gagal (": "Request failed (",
    "YurLaps: janji gagal": "YurLaps: promise failed",
    "Input tidak valid": "Invalid input",
    "Nilai": "Value",
    "Simpan track": "Save track",
    "Simpan preset": "Save preset",
    "Simpan peserta": "Save entrants",
    "Simpan tamu": "Save guest",
    "Pasang driver": "Install driver",
    "Periksa ulang": "Check again",
    "Mulai ulang": "Restart",
    "Tes suara": "Test sound",
    "Cek pembaruan": "Check for updates",
    "Muat ulang tampilan": "Reload view",
    "Sinkronkan sekarang": "Synchronize now",
    "Keluar": "Sign out",
    "Masuk ke akun": "Sign in to account",
    "Belum login": "Not signed in",
    "Masuk untuk sinkronisasi": "Sign in to synchronize",
    "Login": "Sign in",
    "Email": "Email",
    "Password": "Password",
    "Pengaturan pengumuman": "Announcement settings",
    "Pembaruan aplikasi": "Application update",
    "Memuat status pembaruan…": "Loading update status…",
    "Pembaruan YurLaps": "YurLaps update",

    # API errors and guards ------------------------------------------------
    "Akses ditolak": "Access denied",
    "Aksi check-in harus checkin atau checkout":
        "The check-in action must be checkin or checkout",
    "Aksi konflik harus replace atau keep":
        "The conflict action must be replace or keep",
    "Aksi peserta tidak dikenal": "Unknown entrant action",
    "Aksi registrasi harus open atau close":
        "The registration action must be open or close",
    "Aktifkan sesi di tab Sesi sebelum memulai timing":
        "Activate a session on the Session tab before starting timing",
    "Akun hanya dapat dikelola di komputer YurLaps":
        "Accounts can only be managed on the YurLaps computer",
    "Badan permintaan harus objek JSON":
        "The request body must be a JSON object",
    "Baris hasil harus objek": "Result rows must be objects",
    "Batalkan sesi Event dari kartu Event":
        "Cancel the Event session from the Event card",
    "Check-in hanya tersedia sebelum timing berjalan":
        "Check-in is only available before timing starts",
    "Check-in sensor hanya tersedia sebelum timing":
        "Sensor check-in is only available before timing",
    "Daftar kelas terkunci karena sesi sudah berjalan":
        "The class list is locked because the session has started",
    "Data MP3 tidak valid": "The MP3 data is not valid",
    "Data flyer tidak valid": "The flyer data is not valid",
    "Database tidak aktif": "The database is not active",
    "Decoder ID belum terbaca. Periksa perangkat dan driver USB.":
        "The decoder ID has not been read yet. Check the device and USB driver.",
    "Dokumen Event harus objek": "The Event document must be an object",
    "Event bukan milik club yang dipilih":
        "The Event does not belong to the selected club",
    "Event sedang memakai timing. Selesaikan sesi Event dulu.":
        "The Event is using timing. Finish the Event session first.",
    "Event tidak ditemukan": "Event not found",
    "File MP3 tidak ditemukan": "The MP3 file was not found",
    "File flyer tidak ditemukan": "The flyer file was not found",
    "File harus berformat MP3": "The file must be in MP3 format",
    "Flyer hanya dapat diunggah di komputer YurLaps":
        "Flyers can only be uploaded on the YurLaps computer",
    "Flyer harus JPG, PNG, atau WebP": "The flyer must be JPG, PNG, or WebP",
    "Gain harus 0–49,6 dB.": "Gain must be 0–49.6 dB.",
    "Gain harus berupa angka.": "Gain must be a number.",
    "Gunakan menu Pembaruan aplikasi Electron":
        "Use the Electron application update menu",
    "Hanya tamu lokal yang dapat dihapus": "Only local guests can be deleted",
    "Hasil Event disimpan dari kartu Event":
        "Event results are saved from the Event card",
    "Hasil sesi belum memiliki peserta": "The session result has no entrants yet",
    "Horn kustom belum dipasang": "No custom horn has been installed",
    "Impor hanya dari komputer YurLaps":
        "Imports are only available on the YurLaps computer",
    "Jadwal kelas ini sudah memiliki hasil. Reset hasil dulu sebelum membuat ulang.":
        "This class schedule already has results. Reset the results before rebuilding it.",
    "Jadwal sudah dibuat. Buat ulang jadwal setelah menambah peserta.":
        "The schedule has been created. Rebuild it after adding entrants.",
    "Kelas peserta tidak dapat diubah setelah masuk jadwal.":
        "An entrant's class cannot be changed after being added to the schedule.",
    "Kelas tidak ditemukan": "Class not found",
    "Konflik pendaftaran tidak ditemukan": "Registration conflict not found",
    "Login akun leader agar antrean dapat diunggah":
        "Sign in to the leader account so the queue can be uploaded",
    "Login akun leader untuk sinkronisasi; data tetap tersimpan lokal":
        "Sign in to the leader account to synchronize; data remains saved locally",
    "Login melalui website untuk mengunggah flyer":
        "Sign in through the website to upload a flyer",
    "Masih ada race lain yang berjalan": "Another race is still running",
    "Masih ada sesi Event yang aktif": "An Event session is still active",
    "Masih ada timing Event yang berjalan": "Event timing is still running",
    "Member online dikelola dari website dan tidak dapat dihapus di aplikasi":
        "Online members are managed from the website and cannot be deleted in the app",
    "Nama pembalap wajib diisi": "The driver name is required",
    "Nonaktifkan sesi Event lain dulu": "Deactivate the other Event session first",
    "Nonaktifkan sesi Event sebelum mengubah setup":
        "Deactivate the Event session before changing the setup",
    "Origin tidak diizinkan": "Origin not allowed",
    "Pembaruan hanya dari komputer ini":
        "Updates are only available from this computer",
    "Pembaruan sedang dipasang": "An update is being installed",
    "Pencatatan race hanya menerima passing dari YurLaps Decoder.":
        "Race recording only accepts passings from YurLaps Decoder.",
    "Pendaftaran tidak dapat diubah saat Event berjalan":
        "Registration cannot be changed while the Event is running",
    "Pengaturan decoder terkunci selama sesi berjalan":
        "Decoder settings are locked while a session is running",
    "Peserta Event sedang dipakai; selesaikan sesi dulu":
        "Event entrants are in use; finish the session first",
    "Peserta hasil bukan bagian dari sesi ini":
        "The result entrant is not part of this session",
    "Peserta lama tidak ditemukan": "The previous entrant was not found",
    "Peserta muncul lebih dari sekali": "An entrant appears more than once",
    "Peserta sesi tidak boleh ganda": "Session entrants must be unique",
    "Peserta sudah masuk sesi yang berjalan":
        "The entrant is already in a running session",
    "Peserta sudah mundur atau ditolak":
        "The entrant has already withdrawn or been rejected",
    "Peserta tidak aktif atau bukan anggota kelas sesi ini":
        "The entrant is inactive or not a member of this session's class",
    "Peserta tidak dalam status check-in": "The entrant is not checked in",
    "Peserta tidak dapat disetujui pada status ini":
        "The entrant cannot be approved in this status",
    "Peserta tidak ditemukan": "Entrant not found",
    "Pilih serial dan status aktivasi yang valid.":
        "Choose a valid serial and activation status.",
    "Practice hanya dapat ditutup dari komputer ini":
        "Practice can only be closed from this computer",
    "Race Event sedang dipakai; selesaikan sesi dulu":
        "The Event race is in use; finish the session first",
    "Selesaikan dan simpan race sebelum memasang pembaruan":
        "Finish and save the race before installing an update",
    "Selesaikan race sebelum memulai sesi Event":
        "Finish the race before starting an Event session",
    "Selesaikan race sebelum mengaktifkan sesi":
        "Finish the race before activating a session",
    "Selesaikan race sebelum mengatur peserta":
        "Finish the race before setting up entrants",
    "Selesaikan race sebelum menghapus tamu":
        "Finish the race before deleting a guest",
    "Selesaikan race sebelum mengubah identitas tamu":
        "Finish the race before changing the guest's identity",
    "Selesaikan race sebelum menyiapkan sesi":
        "Finish the race before preparing a session",
    "Selesaikan race sebelum publikasi":
        "Finish the race before publishing",
    "Selesaikan race sebelum reset sesi":
        "Finish the race before resetting the session",
    "Selesaikan race/timing Event sebelum membuat jadwal":
        "Finish the race/Event timing before creating a schedule",
    "Selesaikan sesi Event sebelum mengubah peserta":
        "Finish the Event session before changing entrants",
    "Selesaikan sesi Event sebelum reset Quick Race":
        "Finish the Event session before resetting Quick Race",
    "Selesaikan sesi Event yang sedang berjalan":
        "Finish the running Event session",
    "Selesaikan sesi sebelum memasang driver.":
        "Finish the session before installing the driver.",
    "Selesaikan sesi sebelum mengubah gain atau restart decoder.":
        "Finish the session before changing gain or restarting the decoder.",
    "Sesi Event sudah berjalan. Peserta baru tidak dapat ditambahkan ke Event yang sedang berlangsung.":
        "The Event session has started. New entrants cannot be added to an Event in progress.",
    "Sesi belum aktif": "The session is not active yet",
    "Sesi belum berjalan atau sudah disimpan":
        "The session has not started or has already been saved",
    "Sesi ditutup, tetapi penyimpanan gagal. Coba lagi.":
        "The session closed, but saving failed. Try again.",
    "Sesi hanya dapat dihapus dari komputer ini":
        "Sessions can only be deleted from this computer",
    "Sesi kelas ini sudah berjalan. Selesaikan atau reset dulu.":
        "This class session has started. Finish or reset it first.",
    "Sesi lokal lama belum terikat club; tidak diunggah otomatis":
        "Older local sessions are not linked to a club; they are not uploaded automatically",
    "Sesi tidak ditemukan": "Session not found",
    "Setujui pendaftaran online sebelum check-in":
        "Approve the online registration before check-in",
    "Simpan atau buang sesi lalu Reset sebelum menghapus track":
        "Save or discard the session, then Reset before deleting the track",
    "Simpan atau buang sesi lalu Reset sebelum mengubah track":
        "Save or discard the session, then Reset before changing the track",
    "Simpan race sebelum memasang pembaruan":
        "Save the race before installing an update",
    "Stop dan simpan/reset hasil sebelum menonaktifkan sesi":
        "Stop and save/reset the results before deactivating the session",
    "Stop sesi sebelum reset hasil": "Stop the session before resetting results",
    "Stop timing sebelum mengubah check-in":
        "Stop timing before changing check-in",
    "Susunan fase terkunci karena sesi sudah berjalan":
        "The phase layout is locked because the session has started",
    "Tangkap transponder hanya tersedia saat tidak ada race":
        "Transponder capture is only available when no race is running",
    "Tangkap transponder terlebih dahulu": "Capture a transponder first",
    "Tidak ada peserta yang dipilih": "No entrants are selected",
    "Tidak ada sesi Event yang sedang berjalan":
        "No Event session is running",
    "Tidak ada sesi timing untuk sesi ini":
        "There is no timing session for this session",
    "Tidak ditemukan": "Not found",
    "Token akses salah": "Incorrect access token",
    "Token akses salah. Buka URL dengan ?t=<token>.":
        "Incorrect access token. Open the URL with ?t=<token>.",
    "Token salah": "Incorrect token",
    "Track Event sedang dipakai; selesaikan sesi dulu":
        "The Event track is in use; finish the session first",
    "Ukuran flyer maksimal 5 MB": "The flyer can be at most 5 MB",
    "Ukuran horn maksimal 5 MB": "The horn can be at most 5 MB",
    "gain harus berupa angka (0..49.6 dB)":
        "gain must be a number (0..49.6 dB)",
    "id Event dan id sesi wajib diisi":
        "Event id and session id are required",
    "id Event wajib diisi": "Event id is required",
    "id kelas wajib diisi": "Class id is required",
    "id sesi wajib": "Session id is required",
    "transponder_id harus angka": "transponder_id must be a number",
    "transponder_id wajib": "transponder_id is required",
    "Driver WinUSB sudah siap.": "The WinUSB driver is ready.",
    "Gain disimpan (supervisor decoder tidak aktif).":
        "Gain saved (the decoder supervisor is not active).",
    "manajer decoder tidak aktif": "the decoder manager is not active",
    "updater tidak aktif": "the updater is not active",
}
