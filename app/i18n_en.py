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
    (r"^1 hasil terbaik$", "1 best result"),
    (r"^([0-9]+) hasil terbaik$", "{1} best results"),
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
    ('^(.+?): ([0-9]+) peserta → ([0-9]+) grup$', '{?1}: {2} entrants → {3} groups'),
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

    # Race detail and history summaries (must run before generic sync suffixes)
    ('^(.+?) · (.+?) · durasi (.+) · ([0-9]+) pembalap · ([0-9]+) lap · (tersinkron|menunggu sinkronisasi) · hasil final$', '{?1} · {?2} · duration {3} · {4} drivers · {5} laps · {?6} · final result'),
    ('^(.+?) · (.+?) · durasi (.+) · ([0-9]+) pembalap · ([0-9]+) lap · (tersinkron|menunggu sinkronisasi)$', '{?1} · {?2} · duration {3} · {4} drivers · {5} laps · {?6}'),
    # Sync and account summaries -------------------------------------------
    (r"^([0-9]+) sesi menunggu sinkronisasi$",
     "{1} sessions waiting to sync"),
    (r"^Offline — ([0-9]+) sesi menunggu sinkronisasi$",
     "Offline — {1} sessions waiting to sync"),
    (r"^Offline · ([0-9]+) sesi menunggu sinkronisasi$",
     "Offline · {1} sessions waiting to sync"),
    (r"^Online · ([0-9]+) sesi menunggu sinkronisasi$",
     "Online · {1} sessions waiting to sync"),
    ('^(.+) · ([0-9]+) sesi menunggu sinkronisasi$', '{?1} · {2} sessions waiting to sync'),
    ('^(.+) · ([0-9]+) pembalap · ([0-9]+) lap$', '{?1} · {2} drivers · {3} laps'),
    (r"^([0-9]+) pembalap · ([0-9]+) lap$", "{1} drivers · {2} laps"),
    ('^(.+) · sesi aktif$', '{?1} · active session'),
    ('^(.+) · menunggu sinkronisasi$', '{?1} · waiting to sync'),
    ('^(.+) · mencatat latihan$', '{?1} · recording practice'),

    # Driver / track detail fragments -------------------------------------
    ('^(.+) · transponder belum dipetakan$', '{?1} · transponder not mapped'),
    ('^(.+) · TTS belum diisi$', '{?1} · TTS name not set'),
    (r"^Rekor( .+)?: (.+) · (.+) · lebar loop ([0-9.,]+) m$",
     "Record{1}: {2} · {3} · loop width {4} m"),
    (r"^Rekor( .+)?: (.+) · (.+) · lebar loop belum diisi$",
     "Record{1}: {2} · {3} · loop width not set"),
    (r"^Rekor( .+)?: (.+) · (.+)$", "Record{1}: {2} · {3}"),
    ('^(.+) · lebar loop ([0-9.,]+) m · min lap ([0-9.,]+) detik$', '{?1} · loop width {2} m · min lap {3} seconds'),
    ('^(.+) · lebar loop belum diisi · min lap ([0-9.,]+) detik$', '{?1} · loop width not set · min lap {2} seconds'),
    (r"^Gain: (.+) · Level ([0-9]+)%$", "Gain: {1} · Level {2}%"),
    (r"^Gain: (.+)$", "Gain: {1}"),
    (r"^([0-9]+) ms$", "{1} ms"),

    # Event summaries ------------------------------------------------------
    (r"^Tabel kustom · ([0-9]+) posisi$", "Custom table · {1} positions"),
    (r"^Posisi setelah P([0-9]+) memakai poin terakhir \(([0-9]+(?:\.[0-9]+)?)\)\. (.+) Tabel maksimal 100 posisi\.$",
     "Positions after P{1} use the last score ({2}). {?3} The table is capped at 100 positions."),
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
    ('^(.+) belum dijalankan$', '{?1} has not run yet'),
    ('^(.+) · ([0-9]+) ronde\\. Grafik memakai urutan resmi, bukan urutan tabel\\.$', '{?1} · {2} rounds. The chart uses the official order, not the table order.'),
    (r"^Selisih poin kumulatif ke pemimpin setelah tiap ronde\. Drop diterapkan\. "
     r"0 = pemimpin\. ([0-9]+) pembalap tidak ditampilkan karena hasilnya belum lengkap\.$",
     "Cumulative point gap to the leader after each round. Drop is applied. "
     "0 = leader. {1} drivers are hidden because their results are incomplete."),
    (r"^Selisih poin kumulatif ke pemimpin setelah tiap ronde\. Drop diterapkan\. "
     r"0 = pemimpin\.$",
     "Cumulative point gap to the leader after each round. Drop is applied. "
     "0 = leader."),
    (r"^Warna mengikuti posisi di ronde tersebut\. Bingkai kuning menandai "
     r"hasil terbaik yang menentukan klasifikasi\.$",
     "Colours follow the position in that round. A yellow frame marks the best "
     "result that decides the classification."),
    (r"^Warna mengikuti posisi di ronde tersebut\. Coretan diagonal "
     r"menandai hasil yang dibuang dari total\.$",
     "Colours follow the position in that round. A diagonal strike marks a "
     "result dropped from the total."),
    (r"^Warna mengikuti poin di ronde tersebut\. Coretan diagonal "
     r"menandai hasil yang dibuang dari total\.$",
     "Colours follow the points in that round. A diagonal strike marks a "
     "result dropped from the total."),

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
    ('^Transponder (.+) sudah dipakai (.+) di kelas ini, tetapi akun pendaftar berbeda\\. Selesaikan manual di tab Peserta\\.$', 'Transponder {1} is already used by {2} in this class, but the registrant account is different. Resolve it manually in the Entrants tab.'),
    (r"^Transponder ([0-9]+) sudah dipakai (.+)\.$",
     "Transponder {1} is already used by {2}."),
    (r"^Hapus pemetaan (.+)\? Lap yang sudah tercatat tetap tersimpan dan tetap "
     r"bisa diekspor\.$",
     "Delete the mapping for {1}? Recorded laps remain saved and can still be "
     "exported."),
    (r"^Gagal menyimpan: (.+)$", "Could not save: {1}"),
    ('^(.+) harus true/false$', '{?1} must be true/false'),
    ('^(.+) harus angka valid$', '{?1} must be a valid number'),
    ('^(.+) di luar batas yang diizinkan$', '{?1} is outside the allowed range'),
    ('^(.+) tidak valid$', '{?1} is invalid'),

    # Native desktop definitions and hints --------------------------------
    (r"^Best sesi (.+)$", "Session best {1}"),
    # Composite UI labels built at runtime --------------------------------
    # Positions and compact summaries
    (r"^Naik ([0-9]+) posisi$", "Up {1} positions"),
    (r"^Turun ([0-9]+) posisi$", "Down {1} positions"),
    (r"^([0-9]+(?:[.,][0-9]+)?) detik$", "{1} seconds"),
    ('^(.+) · lebar loop ([0-9.,]+) m$', '{?1} · loop width {2} m'),
    ('^(.+) · lebar loop belum diisi$', '{?1} · loop width not set'),
    (r"^Rata-rata (.+)$", "Average {1}"),
    (r"^Mobil (.+)$", "Car {1}"),

    # Practice history and compact session subtitles
    (r"^Hapus sesi practice (.+) dari komputer$",
     "Delete practice session {1} from this computer"),
    (r"^([0-9]+) mnt ([0-9]+) dtk$", "{1} min {2} sec"),
    (r"^([0-9]+) dtk$", "{1} sec"),
    ('^(.+) · ([0-9]+) lap · NC$', '{?1} · {2} laps · NC'),
    ('^(.+) · 1 lap$', '{?1} · 1 lap'),
    ('^(.+) · ([0-9]+) lap$', '{?1} · {2} laps'),
    ('^(.+) · 1 pembalap$', '{?1} · 1 driver'),
    ('^(.+) · ([0-9]+) pembalap$', '{?1} · {2} drivers'),
    ('^(.+) · 1 peserta$', '{?1} · 1 entrant'),
    (r"^Gain ([0-9.,]+) dB disimpan$", "Gain {1} dB saved"),
    (r"^Preset (.+) dimuat ke (.+)$", "Preset {1} loaded into {?2}"),

    # Lap bar tooltips
    (r"^L([0-9]+) · (.+) · Δ (.+) · estimasi$",
     "L{1} · {2} · Δ {3} · estimated"),
    (r"^L([0-9]+) · (.+) · Δ (.+)$", "L{1} · {2} · Δ {3}"),
    (r"^L([0-9]+) · (.+) · estimasi$", "L{1} · {2} · estimated"),
    (r"^L([0-9]+) · (.+)$", "L{1} · {2}"),

    # Race detail and history summaries
    (r"^Acuan GO decoder: (.+?) ms · \. Data lokal\.$",
     "GO decoder reference: {?1} ms · . Local data."),
    (r"^Acuan GO decoder: (.+?) ms · (.+?)\. Data lokal\.$",
     "GO decoder reference: {?1} ms · {?2}. Local data."),
    (r"^Dari passing duration dan jarak antarkabel (.+) m\.$",
     "From passing duration and distance between cables, {1} m."),

    # Lap modal composite lines: 3 segments (event · stage · driver),
    # then 2 (head · driver), then 1 (driver only)
    (r"^(.+?) · (.+?) · (.+?) · ([0-9]+) lap · ([0-9]+) estimasi · ([0-9]+) lap nyata untuk pace · (.+)$",
     "{1} · {?2} · {3} · {4} laps · {5} estimated · {6} real laps for pace · {?7}"),
    (r"^(.+?) · (.+?) · (.+?) · ([0-9]+) lap · ([0-9]+) estimasi · ([0-9]+) lap nyata untuk pace$",
     "{1} · {?2} · {3} · {4} laps · {5} estimated · {6} real laps for pace"),
    (r"^(.+?) · (.+?) · (.+?) · ([0-9]+) lap · ([0-9]+) lap nyata untuk pace · (.+)$",
     "{1} · {?2} · {3} · {4} laps · {5} real laps for pace · {?6}"),
    (r"^(.+?) · (.+?) · (.+?) · ([0-9]+) lap · ([0-9]+) lap nyata untuk pace$",
     "{1} · {?2} · {3} · {4} laps · {5} real laps for pace"),
    (r"^(.+?) · (.+?) · ([0-9]+) lap · ([0-9]+) estimasi · ([0-9]+) lap nyata untuk pace · (.+)$",
     "{?1} · {2} · {3} laps · {4} estimated · {5} real laps for pace · {?6}"),
    (r"^(.+?) · (.+?) · ([0-9]+) lap · ([0-9]+) estimasi · ([0-9]+) lap nyata untuk pace$",
     "{?1} · {2} · {3} laps · {4} estimated · {5} real laps for pace"),
    (r"^(.+?) · (.+?) · ([0-9]+) lap · ([0-9]+) lap nyata untuk pace · (.+)$",
     "{?1} · {2} · {3} laps · {4} real laps for pace · {?5}"),
    (r"^(.+?) · (.+?) · ([0-9]+) lap · ([0-9]+) lap nyata untuk pace$",
     "{?1} · {2} · {3} laps · {4} real laps for pace"),
    (r"^(.+?) · ([0-9]+) lap · ([0-9]+) estimasi · ([0-9]+) lap nyata untuk pace · (.+)$",
     "{1} · {2} laps · {3} estimated · {4} real laps for pace · {?5}"),
    (r"^(.+?) · ([0-9]+) lap · ([0-9]+) estimasi · ([0-9]+) lap nyata untuk pace$",
     "{1} · {2} laps · {3} estimated · {4} real laps for pace"),
    (r"^(.+?) · ([0-9]+) lap · ([0-9]+) lap nyata untuk pace · (.+)$",
     "{1} · {2} laps · {3} real laps for pace · {?4}"),
    (r"^(.+?) · ([0-9]+) lap · ([0-9]+) lap nyata untuk pace$",
     "{1} · {2} laps · {3} real laps for pace"),
    (r"^· (.+) · Pecah → (.+) estimasi \+ (.+) nyata · Gabung → (.+) ke L([0-9]+)$",
     "· {1} · Split → {2} estimated + {3} real · Merge → {4} into L{5}"),
    (r"^· (.+) · Pecah → (.+) estimasi \+ (.+) nyata · Hapus → lap terakhir dihapus$",
     "· {1} · Split → {2} estimated + {3} real · Delete → last lap deleted"),
    (r"^· (.+) · Pecah tidak tersedia · Gabung → (.+) ke L([0-9]+)$",
     "· {1} · Split not available · Merge → {2} into L{3}"),
    (r"^· (.+) · Pecah tidak tersedia · Hapus → lap terakhir dihapus$",
     "· {1} · Split not available · Delete → last lap deleted"),

    # Sync pill compositions (base labels are translated via {?1})
    (r"^(.+) · ([0-9]+) menunggu$", "{?1} · {2} waiting"),
    (r"^(.+) · ([0-9]+) menunggu · periksa pesan$",
     "{?1} · {2} waiting · check message"),
    (r"^(.+) · periksa pesan$", "{?1} · check message"),

    # Event entrant toolbar, sensor banner, and stage meta
    (r"^1 pendaftar menunggu keputusan\. Pilih data yang dipakai di kelas tersebut\.$",
     "1 registrant awaits a decision. Choose which data to use in the class."),
    (r"^([0-9]+) pendaftar menunggu keputusan\. Pilih data yang dipakai di kelas tersebut\.$",
     "{1} registrants await a decision. Choose which data to use in the class."),
    (r"^Pendaftaran online (ON|OFF)$", "Online registration {1}"),
    (r"^Sensor check-in semua kelas · ([0-9]+) mnt ([0-9]+) dtk$",
     "Sensor check-in all classes · {1} min {2} sec"),
    (r"^Sensor check-in semua kelas · ([0-9]+) dtk$",
     "Sensor check-in all classes · {1} sec"),
    (r"^Sensor check-in (.+) · ([0-9]+) mnt ([0-9]+) dtk$",
     "Sensor check-in {1} · {2} min {3} sec"),
    (r"^Sensor check-in (.+) · ([0-9]+) dtk$",
     "Sensor check-in {1} · {2} sec"),
    (r"^(.+)\. Kendaraan boleh lewat; sistem hanya menandai check-in race, "
     r"tidak mencatat lap atau hasil\.$",
     "{?1}. Vehicles may pass; the system only marks race check-in and does "
     "not record laps or results."),

    # Stage entries modal, generated stage names, and stage card meta
    (r"^Atur peserta · (.+)$", "Manage entrants · {?1}"),
    (r"^Buka (.+)$", "Open {?1}"),
    (r"^1 peserta dipilih$", "1 entrant selected"),
    (r"^([0-9]+) peserta dipilih$", "{1} entrants selected"),
    (r"^1 peserta dipilih · maksimal ([0-9]+)$",
     "1 entrant selected · max {1}"),
    (r"^([0-9]+) peserta dipilih · maksimal ([0-9]+)$",
     "{1} entrants selected · max {2}"),
    (r"^Pindah dari Grup (.+) · otomatis dipindahkan$",
     "Move from Group {1} · moved automatically"),
    (r"^Pindah dari Grup (.+)$", "Move from Group {1}"),
    (r"^Grup (.+) sedang berjalan$", "Group {1} is in progress"),
    (r"^Grup (.+) maksimal ([0-9]+) peserta$",
     "Group {1} allows at most {2} entrants"),
    (r"^Grup ([A-Za-z0-9]+)$", "Group {1}"),
    ('^(.+) · Grup (.+) · Ronde ([0-9]+) · maks ([0-9]+) peserta · min ([0-9]+)$', '{?1} · Group {2} · Round {3} · max {4} entrants · min {5}'),
    ('^(.+) · Grup (.+) · Ronde ([0-9]+) · maks ([0-9]+) peserta$', '{?1} · Group {2} · Round {3} · max {4} entrants'),
    ('^(.+) · Grup (.+) · Ronde ([0-9]+) · min ([0-9]+)$', '{?1} · Group {2} · Round {3} · min {4}'),
    ('^(.+) · Grup (.+) · Ronde ([0-9]+)$', '{?1} · Group {2} · Round {3}'),
    ('^(.+) · (Kualifikasi|Final|Heat) · ([0-9]+) peserta · ([0-9]+) bumper · menunggu final (.+)$', '{?1} · {?2} · {3} entrants · {4} bumpers · waiting for final {5}'),
    ('^(.+) · (Kualifikasi|Final|Heat) · ([0-9]+) peserta · menunggu final (.+)$', '{?1} · {?2} · {3} entrants · waiting for final {4}'),
    ('^(.+) · (Kualifikasi|Final|Heat) · ([0-9]+) peserta · ([0-9]+) bumper$', '{?1} · {?2} · {3} entrants · {4} bumpers'),
    ('^(.+) · (Kualifikasi|Final|Heat) · ([0-9]+) peserta$', '{?1} · {?2} · {3} entrants'),

    # Event session subtitle and check-in warning
    (r"^(Kualifikasi [0-9]+|Final [A-Za-z0-9]+|Grup [A-Za-z0-9]+|Ronde [0-9]+) · Kelas (.+) · ([0-9]+) peserta$",
     "{?1} · Class {2} · {3} entrants"),
    (r"^(Kualifikasi [0-9]+|Final [A-Za-z0-9]+|Grup [A-Za-z0-9]+|Ronde [0-9]+) · ([0-9]+) peserta$",
     "{?1} · {2} entrants"),
    ('^(.+) · Kelas (.+) · ([0-9]+) peserta$', '{?1} · Class {2} · {3} entrants'),
    ('^(.+) · ([0-9]+) peserta$', '{?1} · {2} entrants'),
    (r"^1 peserta belum check-in race: (.+)\. Start tetap bisa dijalankan setelah konfirmasi\.$",
     "1 entrant has not checked in for the race: {1}. The start can still run "
     "after confirmation."),
    (r"^([0-9]+) peserta belum check-in race: (.+)\. Start tetap bisa dijalankan setelah konfirmasi\.$",
     "{1} entrants have not checked in for the race: {2}. The start can still "
     "run after confirmation."),

    # Standalone generated stage labels, after all composites above
    (r"^Kualifikasi ([0-9]+)$", "Qualifying {1}"),
    (r"^Ronde ([0-9]+)$", "Round {1}"),
    (r"^(Kualifikasi [0-9]+|Final [A-Za-z0-9]+|Grup [A-Za-z0-9]+|Ronde [0-9]+) · "
     r"(Kualifikasi [0-9]+|Final [A-Za-z0-9]+|Grup [A-Za-z0-9]+|Ronde [0-9]+)$",
     "{?1} · {?2}"),
    ('^(.+) · (Kualifikasi [0-9]+|Final [A-Za-z0-9]+|Grup [A-Za-z0-9]+|Ronde [0-9]+)$', '{?1} · {?2}'),

    # Saved-session notes in the Event timing tab
    (r"^Hasil sesi sudah tersimpan\. Koreksi lap dibuka sampai sesi berikutnya "
     r"di kelas ini dimulai; Finalisasi Event menutup semua koreksi\.$",
     "The session result is already saved. Lap corrections are open until the "
     "next session in this class starts; Event Finalization closes all corrections."),
    (r"^Hasil sesi sudah tersimpan dan terkunci karena sesi berikutnya sudah "
     r"dimulai\. Koreksi lap dibuka sampai sesi berikutnya di kelas ini dimulai; "
     r"Finalisasi Event menutup semua koreksi\.$",
     "The session result is saved and locked because the next session has "
     "started. Lap corrections are open until the next session in this class "
     "starts; Event Finalization closes all corrections."),
    (r"^Hasil sesi sudah tersimpan dan dikunci oleh Finalisasi Event\. Koreksi "
     r"lap dibuka sampai sesi berikutnya di kelas ini dimulai; Finalisasi Event "
     r"menutup semua koreksi\.$",
     "The session result is saved and locked by Event finalization. Lap "
     "corrections are open until the next session in this class starts; "
     "Event Finalization closes all corrections."),
    (r"^Hasil sesi sudah tersimpan\. Koreksi ditutup: (.+)\.$",
     "The session result is already saved. Correction closed: {?1}."),
    (r"^Hasil sesi sudah tersimpan dan terkunci karena sesi berikutnya sudah "
     r"dimulai\. Koreksi ditutup: (.+)\.$",
     "The session result is saved and locked because the next session has "
     "started. Correction closed: {?1}."),
    (r"^Hasil sesi sudah tersimpan dan dikunci oleh Finalisasi Event\. "
     r"Koreksi ditutup: (.+)\.$",
     "The session result is saved and locked by Event finalization. "
     "Correction closed: {?1}."),

    # Pending-lap strip and lap warning details
    (r"^([0-9]+) lap perlu diperiksa · (.+) — periksa, lalu tandai “Lap benar” "
     r"atau koreksi\.$",
     "{1} laps need review · {2} — check, then mark “Lap correct” or correct."),
    (r"^([0-9]+) lap perlu diperiksa — periksa, lalu tandai “Lap benar” atau "
     r"koreksi\.$",
     "{1} laps need review — check, then mark “Lap correct” or correct."),

    # Standings explanations and rules
    (r"^Tabel kustom (.+)\. (Total kecil menang\.|Total besar menang\.)$",
     "Custom table {1}. {?2}"),
    (r"^Tabel kustom \((poin kecil menang|poin besar menang)\): (.+)$",
     "Custom table ({?1}): {2}"),
    (r"^1 hasil terbaik · (.+)$", "1 best result · {?1}"),
    (r"^Bergiliran otomatis · ([0-9.]+) detik$",
     "Automatic staggered · {1} seconds"),
    (r"^Klasifikasi kualifikasi: (.+)\.$",
     "Qualifying classification: {?1}."),
    (r"^(.+): satu hasil terbaik menentukan urutan\. Poin dan drop tidak dipakai\.$",
     "{?1}: one best result determines the order. Points and drop are not used."),
    (r"^= (.+) · ([0-9]+) poin\.$", "= {1} · {2} points."),
    (r"^Klasifikasi 1 hasil terbaik — (.+)\. Menentukan TQ dan grid final\.$",
     "1 best result classification — {?1}. Sets TQ and the final grid."),
    (r"^Klasifikasi 1 hasil terbaik — (.+)\. Sementara ini urutan kualifikasi "
     r"yang ditampilkan\.$",
     "1 best result classification — {?1}. The qualifying order is shown for now."),
    (r"^Diperbarui otomatis · (.+)$", "Updated automatically · {1}"),
    (r"^Urutkan berdasarkan poin (.+)$", "Sort by points {?1}"),
    (r"^Urutkan berdasarkan posisi (.+)$", "Sort by position {?1}"),
    (r"^finalis A selalu di atas finalis B, lalu C\. Poin dan tie-break "
     r"dihitung di dalam grup masing-masing\. ([0-9]+) driver teratas naik ke "
     r"final di atasnya\.$",
     "finalists A always rank above finalists B, then C. Points and tie-breaks "
     "are calculated within each group. The top {1} drivers advance to the "
     "final above."),
    (r"^finalis A selalu di atas finalis B, lalu C\. Poin dan tie-break "
     r"dihitung di dalam grup masing-masing\.$",
     "finalists A always rank above finalists B, then C. Points and tie-breaks "
     "are calculated within each group."),

    # Championship header, cards, and event counts
    (r"^(.+) · Perubahan belum disimpan$", "{?1} · Unsaved changes"),
    (r"^([0-9]+) kelas · ([0-9]+) terbit$", "{1} classes · {2} published"),
    (r"^([0-9]+) kelas · ([0-9]+) kelas terbit · ([0-9]+) Event final tertaut$",
     "{1} classes · {2} published classes · {3} linked final Events"),
    (r"^([0-9]+) dari ([0-9]+) kelas terbit$",
     "{1} of {2} classes published"),
    (r"^1 kelas terbit$", "1 published class"),
    (r"^([0-9]+) kelas terbit$", "{1} published classes"),
    (r"^1 Event$", "1 Event"),
    (r"^([0-9]+) Event$", "{1} Events"),
    (r"^([0-9]+) Event final · ([0-9]+) Event tertaut · "
     r"([0-9]+) kelas di website$",
     "{1} final Events · {2} linked Events · {3} classes on the website"),

    # Remaining event setup and standings composites
    (r"^Final dijalankan dari tingkat terbawah ke A\. Pemenang ([0-9]+|N) teratas naik ke final di atasnya dan start di belakang\. DNS, DNQ, dan DSQ tidak naik\.$",
     "Finals run from the lowest tier up to A. The top {1} finishers advance to the final above and start at the back. DNS, DNQ, and DSQ do not advance."),
    (r"^Tidak dipakai dalam mode (.+)$", "Not used in mode {?1}"),
    (r"^Jumlah poin dari hasil yang dihitung\. (.+)$",
     "The points from the counted results. {?1}"),
    (r"^Jeda Event (.+)\? Sesi timing yang sedang berjalan akan dihentikan dan decoder dilepas\. Progres sesi tersimpan; Event dapat dilanjutkan kapan saja\.$",
     "Pause Event {1}? The running timing session will be stopped and the decoder released. Session progress is saved; the Event can be resumed at any time."),
    # Batch pattern additions
    ('^Poin posisi ([0-9]+) harus angka$', 'Position {1} points must be a number'),
    ('^Poin posisi ([0-9]+) tidak boleh negatif$', 'Position {1} points must not be negative'),
    ('^Poin posisi ([0-9]+)$', 'Position {1} points'),
    ('^Kelas ([0-9]+)$', 'Class {1}'),
    ('^Poin posisi klasemen akhir Event \\(tabel kustom: (.+)\\)$', 'Final Event standings position points (custom table: {1})'),
    ('^Tidak ikut ronde = poin ronde terlewat: ([0-9]+(?:\\.[0-9]+)?)$', 'Missed round = {1} points'),
    ('^Transponder sudah terdaftar pada (.+)$', 'Transponder is already registered to {1}'),
    ('^Piper gagal membuat suara: (.+)$', 'Piper failed to generate speech: {1}'),
    ('^Piper siap · 1 voice$', 'Piper ready · 1 voice'),
    ('^Piper siap · ([0-9]+) voice$', 'Piper ready · {1} voices'),
    ('^Gagal: (.+)$', 'Failed: {?1}'),
    ('^Unggah gagal \(([0-9]+)\)$', 'Upload failed ({1})'),
    ('^Voice Piper ditambahkan: (.+)$', 'Piper voice added: {1}'),
    ('^Gagal menambah voice: (.+)$', 'Failed to add voice: {?1}'),
    ('^Hapus voice Piper "(.+)"\?$', 'Delete Piper voice "{1}"?'),
    ('^Gagal menghapus voice: (.+)$', 'Failed to delete voice: {?1}'),
    ('^Memutar tes voice: (.+)$', 'Playing voice test: {1}'),
    ('^Sinkronisasi online gagal: (.+)$', 'Online sync failed: {1}'),
    ('^Upload gambar gagal \\(([^)]+)\\)$', 'Image upload failed ({1})'),
    ('^Upload gambar gagal \\(([^)]+)\\) (.+)$', 'Image upload failed ({1}) {2}'),
    ('^([0-9]+) hasil terburuk dibuang \\(termasuk ronde terlewat\\)$', '{1} worst results dropped (missed rounds included)'),
    ('^(.+) harus true atau false$', '{?1} must be true or false'),
    ('^Target ([0-9]+) lap tidak cukup untuk ranking yang dipilih \\(butuh minimal ([0-9]+) lap\\)$', 'A target of {1} laps is not enough for the selected ranking (needs at least {2} laps)'),
    ('^Grup hanya berisi ([0-9]+) driver, minimum ([0-9]+)\\. Ubah min/max atau jumlah grup\\.$', 'A group would contain only {1} drivers, minimum {2}. Change min/max or the group count.'),
    ('^([0-9]+) driver tidak muat dalam ([0-9]+) grup dengan maksimum ([0-9]+) driver$', '{1} drivers do not fit in {2} groups with a maximum of {3} drivers'),
    ('^Grup berisi ([0-9]+) driver, maksimum ([0-9]+)\\. Tambah grup atau ubah maksimum\\.$', 'A group contains {1} drivers, maximum {2}. Add a group or change the maximum.'),
    ('^Final berisi ([0-9]+) driver, maksimum ([0-9]+)$', 'The final contains {1} drivers, maximum {2}'),
    ('^Final berisi ([0-9]+) driver, minimum ([0-9]+)$', 'The final contains {1} drivers, minimum {2}'),
    ('^Final terbawah hanya ([0-9]+) driver, minimum ([0-9]+)\\. Kurangi bump, naikkan max, atau tambah peserta\\.$', 'The bottom final has only {1} drivers, minimum {2}. Reduce bump, raise max, or add entrants.'),
    ('^Jumlah bump harus lebih kecil dari max driver per final$', 'The bump count must be less than the max drivers per final'),
    ('^Jumlah final maksimal 26$', 'The maximum number of finals is 26'),
    ('^Jumlah bump menyisakan terlalu sedikit peserta langsung$', 'The bump count leaves too few direct entrants'),
    ('^(.+) harus disimpan dulu$', '{?1} must be saved first'),
    ('^Grup ([A-Za-z0-9]+) berisi ([0-9]+) driver, harus antara ([0-9]+) dan ([0-9]+)$', 'Group {1} contains {2} drivers, must be between {3} and {4}'),
    ('^(.+) sudah mundur\\. Perbarui jadwal sebelum memulai\\.$', '{?1} has withdrawn. Update the schedule before starting.'),
    ('^(.+) belum disetujui\\. Setujui pendaftaran online dulu\\.$', '{?1} is not approved yet. Approve the online registration first.'),
    ('^1 pendaftar online bentrok transponder; selesaikan di tab Peserta$', '1 online registration has a conflicting transponder; resolve it in the Entrants tab'),
    ('^([0-9]+) pendaftar online bentrok transponder; selesaikan di tab Peserta$', '{1} online registrations have conflicting transponders; resolve them in the Entrants tab'),
    ('^(.+): 1 pendaftar online menunggu approve \\((.*)\\)$', '{?1}: 1 online registration waiting for approval ({2})'),
    ('^(.+): ([0-9]+) pendaftar online menunggu approve \\((.*)\\)$', '{?1}: {2} online registrations waiting for approval ({3})'),
    ('^(.+): 1 peserta belum check-in \\((.*)\\)$', '{?1}: 1 entrant has not checked in ({2})'),
    ('^(.+): ([0-9]+) peserta belum check-in \\((.*)\\)$', '{?1}: {2} entrants have not checked in ({3})'),
    ('^(.+): 1 peserta belum punya transponder$', '{?1}: 1 entrant has no transponder'),
    ('^(.+): (.+) belum punya transponder$', '{?1}: {?2} has no transponder'),
    ('^(.+): transponder ([^ ]+) dipakai (.+) dan (.+)$', '{?1}: transponder {2} is used by {3} and {4}'),
    ('^(.+): belum ada peserta aktif$', '{?1}: no active entrants yet'),
    ('^([^:]+): ((?:Final|Kapasitas|Jumlah bump|Jumlah final|Grup).+)$', '{?1}: {?2}'),
    ('^Semua sesi harus selesai sebelum publikasi: (.+)$', 'All sessions must be finished before publishing: {?1}'),
    ('^Hasil sesi belum tersimpan: (.+)$', 'Session results are not saved yet: {?1}'),
    ('^Practice lokal gagal disimpan: (.+)$', 'Failed to save local Practice: {1}'),
    ('^Pilih transponder untuk (.+)$', 'Choose a transponder for {?1}'),
    ('^(.+) belum punya transponder$', '{?1} has no transponder'),
    ('^Pengaturan fase terkunci karena sesi sudah berjalan$', 'Phase settings are locked because the session is already running'),
    ('^Pengaturan (.+) terkunci karena sesi sudah berjalan$', '{?1} settings are locked because the session is already running'),
    ('^(.+) masih berjalan; selesaikan atau reset sebelum memindahkan peserta$', '{?1} is still running; finish or reset before moving entrants'),
    ('^(.+) sudah memiliki hasil di (.+); hasil tidak dapat dipindahkan$', '{?1} already has results in {?2}; results cannot be moved'),
    ('^Status hasil (.+) tidak dikenal$', 'Unknown result status {1}'),
    ('^Perangkat: (.+)$', 'Device: {?1}'),
    ('^Gain decoder diubah ke ([0-9.,]+) dB$', 'Decoder gain changed to {1} dB'),
    ('^Gain ([0-9.,]+) dB disimpan\\. YurLaps Decoder dijalankan ulang otomatis\\.$', 'Gain {1} dB saved. YurLaps Decoder restarted automatically.'),
    ('^Gain ([0-9.,]+) dB disimpan\\. Decoder tidak sedang dikelola YurLaps, jadi tidak di-restart\\.$', 'Gain {1} dB saved. The decoder is not managed by YurLaps, so it was not restarted.'),
    ('^Menunggu decoder di (.+) …$', 'Waiting for decoder at {1} …'),
    ('^Data decoder diterima dari (.+)$', 'Decoder data received from {1}'),
    ('^Passing gagal diproses; periksa hasil sesi: (.+)$', 'Failed to process passing; check the session results: {1}'),
    ('^Decoder dijalankan di latar belakang: (.+)$', 'Decoder started in the background: {1}'),
    ('^Decoder dijalankan \\(PID ([0-9]+)\\)$', 'Decoder started (PID {1})'),
    ('^Decoder dijalankan ulang \\((.+)\\) …$', 'Decoder restarted ({?1}) …'),
    ('^Restart decoder \\((.+)\\)$', 'Restart decoder ({?1})'),
    ('^Perubahan (.+) — decoder akan dijalankan ulang …$', 'Change {?1} — decoder will restart …'),
    ('^Pemeriksaan decoder gagal: (.+)$', 'Decoder check failed: {1}'),
    ('^Gagal menjalankan decoder: (.+)$', 'Failed to start the decoder: {1}'),
    ('^Decoder keluar tanpa pesan \\(kode (-?[0-9]+)\\)\\. Coba jalankan manual untuk melihat detail\\.$', 'Decoder exited without a message (code {1}). Try running it manually to see details.'),
    ('^Decoder berhenti \\(kode (-?[0-9]+)\\)\\. Mencoba lagi dalam ([0-9]+) s\\.$', 'Decoder stopped (code {1}). Retrying in {2} s.'),
    ('^Decoder berhenti \\(kode (-?[0-9]+)\\); restart dalam ([0-9]+) s$', 'Decoder stopped (code {1}); restarting in {2} s'),
    ('^keluar dengan kode (-?[0-9]+)$', 'exited with code {1}'),
    ('^Decoder keluar: (-?[0-9]+) \\(0x[0-9A-Fa-f]+\\)\\. (.*)$', 'Decoder exited: {1} (0x{1}). {2}'),
    ('^Decoder keluar: (-?[0-9]+)$', 'Decoder exited: {1}'),
    ('^Driver alternatif terpasang \\((.+)\\)\\. Biasanya tetap dapat dipakai decoder\\.$', 'Alternative driver installed ({1}). The decoder can usually still be used.'),
    ('^YurLaps Decoder memakai driver DVB-T bawaan Windows \\((.+)\\)\\. Perlu diganti ke WinUSB supaya decoder dapat membukanya\\.$', 'YurLaps Decoder uses the built-in Windows DVB-T driver ({1}). Change it to WinUSB so the decoder can open it.'),
    ('^Driver terpasang: (.+)\\. Belum bisa dipastikan cocok\\.$', 'Installed driver: {1}. Compatibility cannot be confirmed yet.'),
    ('^Gagal membuka database: (.+)$', 'Failed to open the database: {1}'),
    ('^YurLaps siap · sesi “(.+)”$', 'YurLaps ready · session “{1}”'),
    ('^([0-9]+) stint lama dipulihkan dari sesi sebelumnya$', '{1} old stints restored from the previous session'),
    ('^Pemetaan pembalap untuk #(.+) dihapus$', 'Driver mapping for #{1} deleted'),
    ('^(.+): stint #([0-9]+) dimulai$', '{1}: stint #{2} started'),
    ('^(.+): lintasan ganda diabaikan \\(([0-9]+) ms\\)$', '{1}: duplicate passing ignored ({2} ms)'),
    ('^Gagal menyimpan lap: (.+)$', 'Failed to save lap: {1}'),
    ('^Gagal menyimpan stint: (.+)$', 'Failed to save stint: {1}'),
    ('^(.+): stint #([0-9]+) ditutup \\((.+)\\) · ([0-9]+) lap$', '{1}: stint #{2} closed ({?3}) · {4} laps'),
    ('^(.+): stint #([0-9]+) ditutup \\((.+)\\)$', '{1}: stint #{2} closed ({?3})'),
    ('^Sesi baru dimulai: “(.+)”$', 'New session started: “{1}”'),
    ('^YurLaps berjalan: (.+)$', 'YurLaps is running: {1}'),
    ('^Jendela pywebview gagal \\((.+)\\)\\. Memakai jendela browser\\.$', 'pywebview window failed ({1}). Using the browser window.'),
    ('^YurLaps berjalan di jendela aplikasi\\. Alamat: (.+)$', 'YurLaps is running in the app window. Address: {1}'),
    ('^Membuka di browser default: (.+)$', 'Opening in the default browser: {1}'),
    ('^UI siap di http://localhost:([0-9]+)$', 'UI ready at http://localhost:{1}'),
    ('^Jendela aplikasi: http://127\\.0\\.0\\.1:([0-9]+)/?$', 'App window: http://127.0.0.1:{1}/'),
    ('^Cek perangkat: (.+)$', 'Check device: {1}'),
    ('^YurLaps Decoder terdeteksi: (.*)$', 'YurLaps Decoder detected: {1}'),
    ('^YurLaps Decoder tidak terdeteksi: (.*)$', 'YurLaps Decoder not detected: {1}'),
    ('^Pemeriksaan YurLaps Decoder gagal: (.+)$', 'YurLaps Decoder check failed: {1}'),
    ('^Practice gagal disimpan saat aplikasi ditutup: (.+)$', 'Failed to save Practice when closing the app: {1}'),
    ('^Versi baru tersedia: (.+) \\(sekarang (.+)\\)$', 'New version available: {1} (current {2})'),
    ('^Gagal menyiapkan pembaruan: (.+)$', 'Failed to prepare the update: {1}'),
    ('^Gagal menjalankan pembaruan: (.+)$', 'Failed to start the update: {1}'),
    ('^Gagal menyalin file: (.+)$', 'Failed to copy files: {1}'),
    ('^Peserta ([0-9]+)$', 'Entrant {1}'),
    ('^Transponder (.+) sudah dipakai (.+)\\.$', 'Transponder {1} is already used by {2}.'),
    (r'^(.+) → (.+)$', '{?1} → {?2}'),
    (r'^([^:]+): (.+)$', '{?1}: {?2}'),
    ('^(.+) maksimal ([0-9]+) karakter$', '{?1} must be at most {2} characters'),
    ('^(.+) harus angka$', '{?1} must be a number'),
    ('^(.+) minimal ([0-9]+(?:\\.[0-9]+)?)$', '{?1} must be at least {2}'),
    ('^(.+) maksimal ([0-9]+(?:\\.[0-9]+)?)$', '{?1} must be at most {2}'),
    ('^(.+) harus bilangan bulat (-?[0-9]+) sampai (-?[0-9]+)$', '{?1} must be an integer from {2} to {3}'),
    ('^(.+) dan ([0-9]+) sesi lain$', '{?1} and {2} more sessions'),
    ('^(.+), (.+)$', '{?1}, {?2}'),

]
