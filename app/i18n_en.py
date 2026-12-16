"""English dictionary merged from the static labels and dynamic messages.

Pattern replacements use ``{1}``, ``{2}`` … placeholders instead of regex
backreferences so the exact same rules can run in Python (API/native) and in
the browser (``/api/i18n``).  Patterns are anchored and deliberately simple so
they behave identically in both engines.
"""
from __future__ import annotations

from .i18n_en_core import EXACT as _CORE
from .i18n_en_messages import EXACT as _MESSAGES

# Dynamic messages win over static labels when a key appears in both files.
EXACT = {**_CORE, **_MESSAGES}

# Composed/dynamic UI text.  The web DOM translator and the native renderer
# both normalise whitespace before matching, so patterns never deal with
# newlines or double spaces.
PATTERNS: list[tuple[str, str]] = [
    # Counts and units -----------------------------------------------------
    (r"^([0-9]+) lap$", "{1} laps"),
    (r"^([0-9]+) putaran$", "{1} laps"),
    (r"^([0-9]+) lintasan$", "{1} passings"),
    (r"^([0-9]+) pembalap$", "{1} drivers"),
    (r"^([0-9]+) peserta$", "{1} entrants"),
    (r"^([0-9]+) kelas$", "{1} classes"),
    (r"^([0-9]+) class$", "{1} classes"),
    (r"^([0-9]+) track$", "{1} tracks"),
    (r"^([0-9]+) driver$", "{1} drivers"),
    (r"^([0-9]+) ronde$", "{1} rounds"),
    (r"^([0-9]+) leg$", "{1} legs"),
    (r"^([0-9]+) sesi$", "{1} sessions"),
    (r"^([0-9]+) sesi latihan$", "{1} practice sessions"),
    (r"^([0-9]+) hasil terbaik$", "best {1} results"),
    (r"^([0-9]+) hasil terburuk dibuang$", "{1} worst results dropped"),
    (r"^([0-9]+) poin$", "{1} points"),
    (r"^dari ([0-9]+) lap$", "of {1} laps"),
    (r"^([0-9]+) lap total$", "{1} laps total"),
    (r"^([0-9]+) lap nyata untuk pace$", "{1} real laps for pace"),
    (r"^([0-9]+) lap estimasi tidak dihitung untuk pace$",
     "{1} estimated laps not counted for pace"),
    (r"^([0-9]+) lap perlu diperiksa$", "{1} laps need review"),
    (r"^([0-9]+) lap perlu diperiksa sebelum disimpan$",
     "{1} laps need review before saving"),
    (r"^([0-9]+) lap belum ditinjau\.$", "{1} laps have not been reviewed."),
    (r"^([0-9]+) peserta disiapkan$", "{1} entrants ready"),
    (r"^([0-9]+) peserta → ([0-9]+) grup$",
     "{1} entrants → {2} groups"),
    (r"^(.+?): ([0-9]+) peserta → ([0-9]+) grup$",
     "{1}: {2} entrants → {3} groups"),
    (r"^([0-9]+) grup × maks ([0-9]+)$", "{1} groups × max {2}"),
    (r"^([0-9]+) sesi di track ini$", "{1} sessions on this track"),
    (r"^([0-9]+) sesi · ([0-9]+) tersimpan$",
     "{1} sessions · {2} saved"),
    (r"^([0-9]+) peserta · ([0-9]+) sesi$", "{1} entrants · {2} sessions"),
    (r"^([0-9]+) peserta · ([0-9]+) hadir · ([0-9]+) check-in race$",
     "{1} entrants · {2} present · {3} race check-ins"),
    (r"^([0-9]+) aktif · ([0-9]+) menunggu approve · ([0-9]+) bentrok$",
     "{1} active · {2} awaiting approval · {3} conflicts"),
    (r"^([0-9]+) pembalap · ([0-9]+) ronde\. Grafik memakai urutan resmi, "
     r"bukan urutan tabel\.$",
     "{1} drivers · {2} rounds. The chart uses the official order, not the "
     "table order."),
    (r"^([0-9]+) pembalap tidak ditampilkan karena hasilnya belum lengkap\.$",
     "{1} drivers are hidden because their results are incomplete."),
    (r"^([0-9]+) lap perlu diperiksa pada hasil tersimpan — tinjau lap panjang/pendek sebelum hasil dikunci\.$",
     "{1} laps need review in the saved results — check long/short laps before locking the results."),
    (r"^([0-9]+) lap perlu diperiksa — tinjau lap panjang/pendek sebelum hasil dikunci\.$",
     "{1} laps need review — check long/short laps before locking the results."),
    (r"^([0-9]+) lap perlu diperiksa", "{1} laps need review"),

    # Time and session summaries ------------------------------------------
    (r"^Batas waktu (.+)$", "Time limit {1}"),
    (r"^([0-9]+) detik$", "{1} seconds"),
    (r"^([0-9]+) menit$", "{1} minutes"),
    (r"^([0-9]+) menit ([0-9]+) detik$", "{1} minutes {2} seconds"),
    (r"^Sesi ditutup setelah ([0-9]+) detik tanpa passing driver$",
     "The session closes after {1} seconds without a driver passing"),
    (r"^Sesi selesai · (.+)$", "Session finished · {1}"),
    (r"^Sesi dihentikan \((.+)\)$", "Session stopped ({1})"),
    (r"^Sesi dihentikan \(([0-9]+) lap\)$", "Session stopped ({1} laps)"),
    (r"^Hasil disimpan · lanjut ke (.+)$", "Result saved · continuing to {1}"),
    (r"^Sesi disimpan · lanjut ke (.+)$", "Session saved · continuing to {1}"),
    (r"^Tersimpan: (.+)$", "Saved: {1}"),
    (r"^Tersimpan & terkunci: (.+)$", "Saved & locked: {1}"),
    (r"^Tinjau berikutnya \(([0-9]+)\)$", "Review next ({1})"),
    (r"^Koreksi ditutup: (.+)\.$", "Correction closed: {1}."),
    (r"^Fokus L([0-9]+)$", "Focus L{1}"),
    (r"^Pecah → (.+) estimasi \+ (.+) nyata$",
     "Split → {1} estimated + {2} real"),
    (r"^Gabung → (.+) ke L([0-9]+)$", "Merge → {1} into L{2}"),
    (r"^Preset aktif: (.+)$", "Active preset: {1}"),
    (r"^Class aktif: (.+)$", "Active class: {1}"),
    (r"^Track: (.+)$", "Track: {1}"),
    (r"^Stop timing sesi (.+)\?$", "Stop timing for session {1}?"),
    (r"^Stop timing sesi (.+)\? Hasil belum masuk Event sampai tombol Simpan sesi ditekan\.$",
     "Stop timing for session {1}? The result does not enter the Event until Save session is pressed."),
    (r"^Listening check-in dibuka ([0-9]+) menit$",
     "Listening check-in opened for {1} minutes"),
    (r"^Timing sesi selesai · (.+)$", "Session timing finished · {1}"),
    (r"^Sesi selesai · simpan hasil atau reset sesi$",
     "Session finished · save the result or reset the session"),

    # Sync and account summaries -------------------------------------------
    (r"^([0-9]+) sesi menunggu sinkronisasi$",
     "{1} sessions waiting to sync"),
    (r"^Offline — ([0-9]+) sesi menunggu sinkronisasi$",
     "Offline — {1} sessions waiting to sync"),
    (r"^Offline · ([0-9]+) sesi menunggu sinkronisasi$",
     "Offline · {1} sessions waiting to sync"),
    (r"^Online · ([0-9]+) sesi menunggu sinkronisasi$",
     "Online · {1} sessions waiting to sync"),
    (r"^(.+) · ([0-9]+) sesi menunggu sinkronisasi$",
     "{1} · {2} sessions waiting to sync"),
    (r"^(.+) · ([0-9]+) pembalap · ([0-9]+) lap$",
     "{1} · {2} drivers · {3} laps"),
    (r"^([0-9]+) pembalap · ([0-9]+) lap$", "{1} drivers · {2} laps"),
    (r"^(.+) · sesi aktif$", "{1} · active session"),
    (r"^(.+) · menunggu sinkronisasi$", "{1} · waiting to sync"),
    (r"^(.+) · mencatat latihan$", "{1} · recording practice"),

    # Driver / track detail fragments -------------------------------------
    (r"^(.+) · transponder belum dipetakan$",
     "{1} · transponder not mapped"),
    (r"^(.+) · TTS belum diisi$", "{1} · TTS name not set"),
    (r"^Rekor( .+)?: (.+) · (.+)$", "Record{1}: {2} · {3}"),
    (r"^(.+) · lebar loop ([0-9.,]+) m · min lap ([0-9.,]+) detik$",
     "{1} · loop width {2} m · min lap {3} seconds"),
    (r"^(.+) · lebar loop belum diisi · min lap ([0-9.,]+) detik$",
     "{1} · loop width not set · min lap {2} seconds"),
    (r"^Gain: (.+) · Level ([0-9]+)%$", "Gain: {1} · Level {2}%"),
    (r"^Gain: (.+)$", "Gain: {1}"),
    (r"^([0-9]+) ms$", "{1} ms"),

    # Event summaries ------------------------------------------------------
    (r"^Tabel kustom · ([0-9]+) posisi$", "Custom table · {1} positions"),
    (r"^Posisi setelah P([0-9]+) memakai poin terakhir \(([0-9]+(?:\.[0-9]+)?)\)\. Tabel maksimal 100 posisi\.$",
     "Positions after P{1} use the last score ({2}). The table is capped at 100 positions."),
    (r"^Kapasitas ([0-9]+) final hanya ([0-9]+) driver; dibutuhkan ([0-9]+)$",
     "{1} finals only hold {2} drivers; {3} are required"),
    (r"^Final terbawah berisi ([0-9]+) driver, maksimum ([0-9]+)$",
     "The lowest final has {1} drivers, maximum {2}"),
    (r"^DNS/DNQ = ([0-9]+) poin$", "DNS/DNQ = {1} points"),
    (r"^Urutan tampilan: (.+) (menurun|menaik)\. Posisi resmi tidak berubah\.$",
     "Display order: {1} {2}. Official positions do not change."),
    (r"^Urutan ronde memakai (.+)\.$", "Round order uses {1}."),
    (r"^(.+) belum dijalankan$", "{1} has not run yet"),
    (r"^(.+) · ([0-9]+) ronde\. Grafik memakai urutan resmi, bukan urutan "
     r"tabel\.$",
     "{1} · {2} rounds. The chart uses the official order, not the table order."),
    (r"^Selisih poin kumulatif ke pemimpin setelah tiap ronde\. Drop diterapkan\. "
     r"0 = pemimpin\.( .+)?$",
     "Cumulative point gap to the leader after each round. Drop is applied. "
     "0 = leader.{1}"),
    (r"^Warna mengikuti (posisi|poin) di ronde tersebut\. Coretan diagonal "
     r"menandai hasil yang dibuang dari total\.$",
     "Colours follow the {1} in that round. A diagonal strike marks a result "
     "dropped from the total."),

    # Confirmations with variable names -----------------------------------
    (r"^Hapus preset \"(.+)\"\? Hasil race lama tetap tersimpan\.$",
     "Delete preset \"{1}\"? Old race results remain saved."),
    (r"^Hapus (.+) dari Event\?$", "Remove {1} from the Event?"),
    (r"^Arsipkan Event (.+)\? Hasil Event, medali, dan rekor Event "
     r"disembunyikan dari website\. Data tetap tersimpan dan dapat dipulihkan\.$",
     "Archive Event {1}? Event results, medals, and records are hidden from the "
     "website. The data stays saved and can be restored."),
    (r"^Reset hasil (.+)\? Sesi kembali siap dijalankan\.$",
     "Reset the result for {1}? The session will be ready to run again."),
    (r"^Masih ada ([0-9]+) lap mencurigakan yang belum ditinjau\. Simpan sesi tetap\? Setelah disimpan, koreksi masih bisa dilakukan sampai sesi berikutnya di kelas ini dimulai\.$",
     "There are {1} suspicious laps that have not been reviewed. Save the session anyway? After saving, corrections remain available until the next session in this class starts."),
    (r"^Ubah gain ke (.+) dB\?$", "Change gain to {1} dB?"),
    (r"^Ganti format ke \"(.+)\"\? Pengaturan fase saat ini akan diganti "
     r"dengan template\.$",
     "Change the format to \"{1}\"? The current phase settings will be replaced "
     "by the template."),
    (r"^Impor (.+) ke club (.+), track (.+)\? Tanggal: (.+) Passing pertama "
     r"tiap driver dibuang\. Nama dipertahankan; akun belum ditautkan\.$",
     "Import {1} into club {2}, track {3}? Date: {4} The first passing of each "
     "driver is discarded. Names are kept; accounts are not linked yet."),
    (r"^Pasang driver WinUSB untuk YurLaps Decoder\?$",
     "Install the WinUSB driver for YurLaps Decoder?"),
    (r"^Belum check-in race: (.+)\. Tetap mulai\?$",
     "Not checked in for the race: {1}. Start anyway?"),
    (r"^Transponder ([0-9]+) sudah dipakai (.+)\.$",
     "Transponder {1} is already used by {2}."),
    (r"^Hapus pemetaan (.+)\? Lap yang sudah tercatat tetap tersimpan dan tetap "
     r"bisa diekspor\.$",
     "Delete the mapping for {1}? Recorded laps remain saved and can still be "
     "exported."),
    (r"^Gagal menyimpan: (.+)$", "Could not save: {1}"),
    (r"^Tersimpan: (.+)$", "Saved: {1}"),
    (r"^(.+) harus true/false$", "{1} must be true/false"),
    (r"^(.+) harus angka valid$", "{1} must be a valid number"),
    (r"^(.+) di luar batas yang diizinkan$",
     "{1} is outside the allowed range"),
    (r"^(.+) tidak valid$", "{1} is invalid"),

    # Native desktop definitions and hints --------------------------------
    (r"^Best sesi (.+)$", "Session best {1}"),
]
