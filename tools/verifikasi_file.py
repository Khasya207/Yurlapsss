"""Cek cepat: apakah file di repo sudah versi terbaru?

Dijalankan di CI sebelum tes. Kalau ada file lama yang tertinggal (mis. karena
penyalinan gagal / nama file berubah), skrip ini berhenti dengan daftar yang
jelas — bukan error membingungkan jauh di dalam tes.

Jalankan manual:  python tools/verifikasi_file.py
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (file, penanda yang HARUS ada, keterangan)
CHECKS = [
    ("app/static/quickrace.html", 'id="view-practice"', "halaman Practice produksi"),
    ("app/static/quickrace.html", 'id="view-settings"', "pengaturan global Umum/Overlay/Suara/Aplikasi"),
    ("app/static/quickrace.html", 'id="view-track"', "pengaturan Track"),
    ("app/static/quickrace.html", 'id="driverCard"', "kartu status driver WinUSB"),
    ("desktop/build/driver.nsh", "customInstall", "langkah driver NSIS"),
    ("tools/build_wdi_simple.ps1", "libwdi", "build wdi-simple dari sumber"),
    ("app/devices.py", "DRIVER_STATUS_NEEDS_INSTALL", "status driver untuk installer"),
    ("app/static/quickrace.js", "/api/cloud/password-login", "login API nyata"),
    ("app/static/sounds.js", "speechSynthesis", "TTS perangkat"),
    ("app/club.py", "BEGIN IMMEDIATE", "migrasi SQLite transaksional"),
    ("app/practice.py", "class PracticeRecorder", "recorder Practice"),
    ("app/race_config.py", "random_go", "kontrak preset Random GO"),
    ("app/race_config.py", "lap_finish_mode", "kontrak finish target lap"),
    ("app/race_upload.py", "user_id", "identitas akun peserta race"),
    ("app/decoder_manager.py", "YurLapsDecoder.exe", "decoder bundel otomatis"),
    ("app/decoder_manager.py", "_vendor_dirs", "decoder di bundel PyInstaller"),
    ("app/webapp.py", "_MEIPASS", "UI dari bundel PyInstaller"),
    ("app/webapp.py", '"/api/races/delete"', "sinkron penghapusan race"),
    ("desktop/src/main/index.js", "startEngine", "shell Electron menjalankan mesin"),
    ("desktop/src/main/updates.js", "prepare", "pembaruan menunggu penyimpanan"),
    ("desktop/src/preload/index.js", "contextBridge", "preload terisolasi"),
    ("tools/engine.spec", "app/static", "UI dibundel bersama mesin"),
    ("tools/engine.spec", "app/tts_voices", "folder aset Supertonic bawaan ikut dibundel"),
    ("tools/engine.spec", "vendor/decoder", "decoder ikut installer"),
    ("run_stintlab.py", '"--app-window"', "launcher menggunakan UI lengkap"),
    (".github/workflows/build-windows.yml", "DECODER_RELEASE_TAG", "decoder release terpin"),
    ("decoder/NOTICES.txt", "librtlsdr", "atribusi decoder dan librtlsdr"),
    ("decoder/LICENSE", "Copyright (c) 2026 YurLaps contributors.",
     "lisensi MIT YurLapsDecoder"),
    ("decoder/NOTICES.txt", "rtlsdr.dll", "nama DLL librtlsdr aktual"),
    ("decoder/NOTICES.txt", "MPL-2.0", "lisensi libzmq MPL-2.0"),
    ("decoder/licenses/SOURCES.md", "librtlsdr-source.tar.gz",
     "sumber & SHA-256 komponen decoder"),
    ("tools/siapkan_lisensi_decoder.py", "--verify-only",
     "verifikasi lisensi decoder sebelum/sesudah PyInstaller"),
    ("THIRD-PARTY.md", "decoder/licenses/SOURCES.md",
     "atribusi pihak ketiga decoder"),
    ("decoder/native/src/main.cpp", "YURLAPS_YLP1=1", "decoder YLP-1"),
    ("decoder/native/src/main.cpp", "YURLAPS_RC3=1", "decoder AMB/RC3"),
    ("decoder/native/src/rc3.cpp", "decode_rc3", "dekoder RC3"),
    ("decoder/native/src/rtl.cpp", "rtlsdr_get_usb_strings(device", "deteksi V4/V4L via handle terbuka"),
    ("decoder/docs/RC3-AMB-NOTES.md", "AmbBlacklist", "catatan protokol RC3"),
    ("decoder/native/CMakeLists.txt", "YurLapsDecoder", "build native decoder"),
    ("app/static/assets/yurlaps-logo.png", None, "logo aplikasi"),
    ("assets/yurlaps.ico", None, "ikon installer"),
    # v1.0.4: Supertonic 3 bundel Windows, R2, login hardening, detail lap Event.
    (".github/workflows/build-windows.yml", "tools/fetch_tts_assets.py",
     "aset Supertonic diunduh sebelum PyInstaller"),
    (".github/workflows/build-windows.yml", "python tools/build_tts_bank.py",
     "bank TTS dirender sebelum PyInstaller"),
    (".github/workflows/build-windows.yml",
     "--verify-only --dest desktop/engine/_internal/app/tts_voices/bank",
     "bank TTS diverifikasi di bundel mesin"),
    (".github/workflows/build-windows.yml", "tools/smoke_supertonic.py",
     "smoke test TTS Supertonic di mesin Windows"),
    (".github/workflows/build-windows.yml", "node --check app/static/auth.js",
     "cek sintaks auth.js di CI"),
    (".github/workflows/build-windows.yml", "node tools/publish_release.mjs",
     "publikasi rilis ke Cloudflare R2"),
    ("tools/fetch_tts_assets.py", "vector_estimator.onnx",
     "pin model Supertonic 3"),
    ("tools/fetch_tts_assets.py", "voice_styles/F1.json",
     "pin 4 suara Supertonic 3"),
    ("tools/fetch_tts_assets.py", "voice_styles/F2.json", "pin suara F2"),
    ("tools/fetch_tts_assets.py", "voice_styles/M1.json", "pin suara M1"),
    ("tools/fetch_tts_assets.py", "voice_styles/M2.json", "pin suara M2"),
    ("tools/fetch_tts_assets.py",
     "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c",
     "SHA-256 model Supertonic 3"),
    ("tools/engine.spec", "SUPERTONIC_ASSET_FILES",
     "aset Supertonic ikut PyInstaller"),
    ("tools/publish_release.mjs", "r2.cloudflarestorage.com",
     "unggah installer ke Cloudflare R2"),
    ("tools/publish_release.mjs", "latest.yml",
     "manifest domain YurLaps menunjuk URL R2"),
    ("app/static/auth.js", "window.YurLapsAuth",
     "bootstrap token sesi browser"),
    ("app/webapp.py", "_hostname_allowed", "validasi Host/Origin"),
    ("app/webapp.py", "SameSite=Lax", "cookie sesi SameSite"),
    ("app/webapp.py", "/api/session", "endpoint sesi HttpOnly"),
    ("app/static/quickrace.js", "whenAuth",
     "UI menunggu sesi aman sebelum API"),
    ("app/static/quickrace.html", "/static/auth.js",
     "auth.js dimuat di UI"),
    ("app/static/quickrace.js", "function renderEventSesiLapsModal",
     "modal detail lap Event di desktop"),
    ("app/static/quickrace.js", "eventLapPaceStats",
     "statistik pace detail lap Event"),
    ("app/static/quickrace.html", "sesiLapsStats",
     "statistik detail lap Event"),
    ("app/events.py", "def _published_lap_stats",
     "statistik pace Event publik"),
    ("app/events.py", '"lap_details": driver_laps',
     "lap_details Event publik"),
    ("app/event_lap_backfill.py", "def build_backfill_patch",
     "patch backfill lap Event"),
    ("tools/export_event_lap_backfill.py", "mode=ro",
     "ekspor backfill hanya-baca"),
    ("app/static/sounds.js", "soundTestIgnore",
     "tes beep diabaikan terpisah"),
    ("app/static/sounds.js", "soundTestTts",
     "tes TTS terpisah"),
    ("app/decoder_manager.py", "_retry_delay",
     "backoff decoder 5-60 detik"),
    ("app/signal_quality.py", "def snr_db", "sinyal decoder dalam dB"),
    # v1.0.5: countdown presisi + prewarm, sanitasi TTS, sinkron SSE UI.
    ("app/race.py", "def next_tick_delay", "deadline tick countdown"),
    ("app/tts.py", "def sanitize_tts_text", "sanitasi teks TTS"),
    ("app/static/sounds.js", "COUNTDOWN_PREWARM_VALUES", "prewarm countdown"),
    ("app/static/quickrace.js", "function reconcileRaceUi", "rekonsiliasi UI SSE"),
    # v1.0.6: fitur impor eksternal dihapus, lisensi/sumber decoder lengkap.
    (".github/workflows/build-windows.yml", "tools/siapkan_lisensi_decoder.py",
     "lisensi decoder disalin sebelum PyInstaller"),
    ("tools/engine.spec", "THIRD-PARTY.md", "lisensi aplikasi ikut dibundel"),
    # v1.0.7: Event hanya qualifying/final, target waktu tanpa DNF (gain 49 dB
    # dikunci di v2.0.0 lalu dibuka kembali menjadi 0-49 dB di v2.0.1).
    ("app/events.py", "LEGACY_HEAT_MESSAGE", "penolakan format heat/2h-final"),
    ("app/race_results.py", "def canonical_status", "status hasil kanonik tanpa DNF target waktu"),
    # v2.0.0: Layar Live, Pengaturan global, overlay MP4, timeline, FFmpeg GPL.
    ("app/live.py", "def live_payload", "payload Layar Live realtime"),
    ("app/timeline.py", "class TimelineRecorder", "recorder timeline sesi"),
    ("app/overlay.py", '"-movflags", "+faststart"', "mux MP4 faststart"),
    ("app/overlay_tts.py", "def build_tts_cues", "cue TTS overlay video"),
    ("app/club.py", "SCHEMA_VERSION = 22", "skema SQLite 22"),
    ("app/club.py", "CREATE TABLE IF NOT EXISTS overlay_timeline", "tabel timeline overlay"),
    ("app/club.py", "CREATE TABLE IF NOT EXISTS overlay_video", "tabel metadata video overlay"),
    ("app/webapp.py", "self.live_bus", "EventBus Layar Live"),
    ("app/webapp.py", '"/api/live/state"', "endpoint state Layar Live"),
    ("app/webapp.py", "TimelineRecorder(", "timeline aktif selama timing"),
    ("app/static/quickrace.html", 'id="view-settings"', "halaman Pengaturan global"),
    ("app/static/quickrace.html", 'data-settings-tab="overlay"', "tab Overlay"),
    ("app/static/quickrace.html", 'id="liveOpen"', "tombol Buka Layar Live"),
    ("app/static/quickrace.html", 'id="ovPreviewCanvas"', "pratinjau overlay 16:9"),
    ("app/static/quickrace.html", "/static/overlay-client.js", "klien aksi Simpan overlay"),
    ("app/static/quickrace.html", "/static/overlay-canvas.js", "renderer kanvas bersama"),
    ("app/static/live.html", "/static/live.js", "UI Layar Live"),
    ("app/static/live.js", "live_state", "Layar Live membaca SSE live_state"),
    ("app/static/overlay-canvas.js", "#00b140", "latar kroma hijau overlay"),
    ("app/static/overlay-render.html", "/static/overlay-render.js", "halaman renderer video"),
    ("app/static/overlay-render.js", "VideoEncoder", "encoder H.264 WebCodecs"),
    ("app/static/overlay-client.js", "data-overlay-action", "widget Simpan overlay"),
    ("desktop/src/main/index.js", "live-display.json", "preferensi monitor Layar Live"),
    ("desktop/src/main/index.js", "yurlaps:overlay-render", "IPC renderer overlay"),
    ("desktop/src/preload/index.js", "overlayRender", "jembatan preload overlay"),
    ("tools/fetch_ffmpeg.py", "BtbN/FFmpeg-Builds", "unduhan FFmpeg GPL BtbN"),
    (".github/workflows/build-windows.yml", "python tools/fetch_ffmpeg.py",
     "FFmpeg diunduh setelah PyInstaller"),
    (".github/workflows/build-windows.yml", "node --check app/static/live.js",
     "cek sintaks live.js di CI"),
    ("tools/engine.spec", '"app.overlay"', "modul overlay ikut PyInstaller"),
    ("THIRD-PARTY.md", "GPL-3.0-or-later", "pemberitahuan lisensi FFmpeg GPL"),
    # v2.0.1: bank suara TTS 4 suara, kecepatan saat pemutaran, gain 0-49 dB.
    ("app/config.py", "DECODER_GAIN_MIN_DB = 0.0", "gain decoder minimum 0 dB"),
    ("app/config.py", "DECODER_GAIN_MAX_DB = 49.0", "gain decoder maksimum 49 dB"),
    ("app/config.py", "DECODER_GAIN_DEFAULT_DB = 20.0", "gain decoder default 20 dB"),
    ("app/config.py", "def clamp_decoder_gain", "penjepit gain decoder 0-49 dB"),
    ("app/tts.py", "BANK_FORMAT_VERSION = 1", "versi format bank TTS"),
    ("app/tts.py", "def bank_version", "versi bank suara TTS"),
    ("app/tts.py", "COUNTDOWN_MAX_CLIP = 15", "klip countdown bank 0-15"),
    ("app/overlay_tts.py", "def _stretch_pcm_mono16", "peregangan tempo WSOLA offline"),
    ("app/decoder_manager.py", "def apply_gain", "simpan gain + restart decoder"),
    ("app/webapp.py", '"/api/decoder/gain"', "endpoint pengaturan gain decoder"),
    ("app/static/quickrace.html", 'id="gainRange"', "slider gain tuner 0-49 dB"),
    ("app/static/quickrace.html", 'id="soundRate"', "input kecepatan bicara"),
    ("app/static/sounds.js", "/api/tts/assemble", "pemutaran klip bank TTS"),
    ("app/static/sounds.js", "preservesPitch", "kecepatan pemutaran menjaga nada"),
    ("tools/build_tts_bank.py", "def build_bank", "alat build/verifikasi bank TTS"),
]


STALE = [
    ("tools/buat_update_manifest.py", "→",
     "karakter panah -> crash cp1252 (harus dihapus)"),
    ("tests/test_smoke.py", 'rx_counts["P"] >= 2',
     "syarat lama >= 2 (bikin gagal kalau hanya 1 pesan masuk)"),
    ("installer/stintlab.iss", 'Name: "id"; MessagesFile',
     "dua bahasa dengan file pesan sama (ditolak Inno 6.7)"),
    ("app/static/quickrace.html", 'id="view-sound"',
     "tab Suara mandiri sudah digabung ke Pengaturan (v2.0.0)"),
    ("app/static/quickrace.html", 'data-view="sound"',
     "tampilan Suara mandiri sudah dihapus (v2.0.0)"),
    ("app/config.py", "DECODER_GAIN_DB = 49.0",
     "konstanta gain terkunci lama sudah diganti (v2.0.1)"),
    ("app/static/quickrace.html", "Gain decoder dikunci",
     "teks gain terkunci lama sudah diganti (v2.0.1)"),
    ("app/static/quickrace.html", "Detail teknis decoder",
     "panel detail teknis decoder harus tetap hilang (v2.0.1)"),
    ("app/static/quickrace.html", "F1–F5",
     "katalog 10 suara lama sudah diganti 4 suara (v2.0.1)"),
    ("app/static/sounds.js", "SUPERTONIC_FETCH_TIMEOUT_MS",
     "timeout fetch TTS lama sudah dihapus (v2.0.1)"),
]


def installer_no_dist_check(text: str) -> bool:
    """[Code] tidak boleh memeriksa folder 'dist' (bug installer 0.2.7).

    Setup.exe yang sudah didistribusikan ada di folder unduhan pengguna, jadi
    pemeriksaan path build relatif terhadap folder setup akan selalu gagal
    dan menghalangi pemasangan.
    """
    code = text.split("[Code]", 1)[-1]
    for line in code.splitlines():
        clean = line.strip()
        if clean.startswith("//"):
            continue
        if "{src}" in clean and "dist" in clean.lower():
            return False
        if "InitializeSetup" in clean and "dist" in clean.lower():
            return False
    return True


def icon_guarded(text: str) -> bool:
    """SetupIconFile hanya aman kalau didahului '#if HasIcon'."""
    for m in re.finditer(r"^SetupIconFile=", text, re.MULTILINE):
        before = text[:m.start()]
        if "#if HasIcon" not in before.splitlines()[-3:][0] and \
           "#if HasIcon" not in "\n".join(before.splitlines()[-3:]):
            return False
    return True


# Modul yang wajib ada. Kalau salah satu hilang, aplikasi tidak bisa jalan
# (mis. karena folder app/ tertimpa paket pembaruan yang tidak lengkap).
REQUIRED = [
    "app/__init__.py", "app/__main__.py", "app/config.py", "app/decoder.py",
    "app/decoder_manager.py", "app/desktop.py", "app/devices.py", "app/engine.py",
    "app/main.py", "app/net.py", "app/online.py", "app/storage.py",
    "app/updater.py", "app/webapp.py",
    "app/static/quickrace.html", "app/static/quickrace.js", "app/static/sounds.js",
    "app/static/auth.js", "app/static/i18n.js",
    "app/static/live.html", "app/static/live.js",
    "app/static/overlay-canvas.js", "app/static/overlay-client.js",
    "app/static/overlay-render.html", "app/static/overlay-render.js",
    "app/live.py", "app/timeline.py", "app/overlay.py", "app/overlay_tts.py",
    "app/practice.py", "app/race.py", "app/race_results.py", "app/race_config.py",
    "app/cloud.py", "app/club.py", "app/member_sync.py", "app/race_upload.py",
    "app/tts.py", "app/signal_quality.py", "app/events.py", "app/event_laps.py",
    "app/event_lap_backfill.py",
    "app/tts_voices/README.md",
    "tools/fetch_tts_assets.py", "tools/build_tts_bank.py",
    "tools/smoke_supertonic.py", "tools/fetch_ffmpeg.py",
    "tools/publish_release.mjs",
    "tools/export_event_lap_backfill.py",
    "tools/siapkan_lisensi_decoder.py",
    "decoder/LICENSE", "decoder/NOTICES.txt",
    "decoder/licenses/SOURCES.md",
    "decoder/licenses/librtlsdr-source.tar.gz",
    "decoder/licenses/libusb-1.0.30-source.tar.gz",
    "decoder/licenses/libzmq-4.3.5-source.tar.gz",
    "THIRD-PARTY.md",
    "docs/PRODUCTION-CHECKLIST.md",
    "app/static/assets/yurlaps-logo.png", "app/static/assets/yurlaps.ico",
    "app/static/assets/favicon.png",
    "assets/yurlaps.ico",
    "run_stintlab.py", "stintlab.spec", "requirements.txt",
    "tests/test_smoke.py", "tests/test_integration.py", "tests/test_manager.py",
    "tests/test_auth_security.py", "tests/test_tts_assets.py",
    "tests/test_event_lap_backfill.py", "tests/test_i18n.py",
    "tests/test_recovery.py", "tests/test_decoder_selection.py",
    "tests/test_overlay.py", "tests/test_ffmpeg_assets.py",
]


def check_workflow_quotes() -> bool:
    """Blok `run: |` itu string literal YAML — `\\"` akan sampai apa adanya ke
    PowerShell dan memicu ParserError "Unexpected token". Ini pernah kejadian."""
    bad = []
    for wf in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        for i, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), 1):
            if '\\"' in line:
                bad.append(f"{wf.name}:{i}")
    if bad:
        print(f"  GAGAL    escape kutip ganda di blok run: {', '.join(bad)}")
        print("           tulis kutip apa adanya; blok run: | tidak butuh escape")
        return False
    print("  ok       workflow: tidak ada escape kutip ganda di blok run")
    return True


def check_installer_names() -> bool:
    """Dua jalur build menghasilkan installer; namanya HARUS beda.

    electron-builder -> YurLaps-Setup-<versi>.exe   (installer utama)
    Inno Setup      -> YurLaps-Setup-<versi>-full.exe (alat pembaruan /UPDATEZIP)

    Kalau namanya sama, yang kedua menimpa yang pertama dan pengguna bingung
    (pernah terjadi: dua file "installer" di artifact).
    """
    iss = ROOT / "installer" / "stintlab.iss"
    pkg = ROOT / "desktop" / "package.json"
    if not iss.is_file() or not pkg.is_file():
        print("  HILANG  installer/stintlab.iss atau desktop/package.json")
        return False
    import json

    base = ""
    for line in iss.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.strip().startswith("OutputBaseFilename="):
            base = line.split("=", 1)[1].strip()
    eb = json.loads(pkg.read_text(encoding="utf-8")).get("build", {}).get("artifactName", "")
    if not base:
        print("  GAGAL    OutputBaseFilename tidak ada di installer/stintlab.iss")
        return False
    inno_name = base.replace("{#AppVersion}", "X")
    if not inno_name.lower().endswith(".exe"):
        inno_name += ".exe"          # Inno menambahkan .exe sendiri
    eb_name = eb.replace("${version}", "X").replace("${ext}", "exe")
    if inno_name.lower() == eb_name.lower():
        print("  GAGAL    installer Inno dan electron-builder memakai nama sama")
        print("           beri akhiran berbeda, mis. -full untuk Inno")
        return False
    print("  ok       dua installer bernama beda (tidak saling menimpa)")
    return True


def check_nsis_hooks() -> bool:
    """Hook NSIS hanya boleh berisi perintah yang berjalan saat install.

    Perintah `File` di dalam hook dieksekusi oleh makensis (saat build), bukan
    di komputer pengguna. Berkas aplikasi tetap dititipkan lewat extraResources
    electron-builder; driver.nsh hanya memanggil mesin YurLaps saat install.
    """
    bad = []
    for hook in sorted((ROOT / "desktop" / "build").glob("*.nsh")):
        for i, line in enumerate(hook.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            low = line.strip().lower()
            if low.startswith("file ") or low.startswith("file\t"):
                bad.append(f"{hook.name}:{i}")
    if bad:
        print(f"  GAGAL    hook NSIS memakai File di {', '.join(bad)}")
        print("           File dieksekusi saat kompilasi -> pakai extraResources")
        return False
    print("  ok       hook NSIS: tidak ada File bersyarat")
    return True


KEYWORDS = {
    "if", "then", "else", "begin", "end", "for", "to", "do", "not", "and", "or",
    "while", "repeat", "until", "case", "of", "function", "procedure", "var",
    "const", "result", "exit", "div", "mod", "in", "with", "record", "array",
}


def _workflow_jobs_steps(text: str) -> dict[str, list[tuple[int, str, str, str]]]:
    """Baca workflow tanpa pyyaml (skrip ini jalan sebelum dependensi dipasang).

    Kembalian: {job: [(baris, nama_langkah, uses, shell), ...]}

    Aturan pembacaan: setiap entri daftar ("- ") memulai langkah baru; kunci
    `name`, `uses`, `shell` di dalam entri itu mengisi langkah tersebut.
    Komentar dan baris blok `run: |` diabaikan karena tidak berisi kunci itu
    pada indentasi yang sama.
    """
    jobs: dict[str, list[tuple[int, str, str, str]]] = {}
    job = ""
    cur: tuple[int, str, str, str] | None = None

    def flush():
        nonlocal cur
        if cur and job:
            jobs[job].append(cur)
        cur = None

    for i, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        if not stripped or stripped.startswith("#"):
            continue

        # kunci job: dua spasi, diakhiri ":", bukan kunci metadata workflow
        if indent == 2 and stripped.endswith(":") and not stripped.startswith("-"):
            flush()
            kandidat = stripped[:-1].strip()
            if kandidat not in ("on", "permissions", "env", "jobs", "concurrency"):
                job = kandidat
                jobs.setdefault(job, [])
            else:
                job = ""
            continue
        if not job:
            continue

        if stripped.startswith("- "):
            flush()
            cur = (i, "", "", "")
            stripped = stripped[2:].strip()

        if cur is None:
            continue
        line_no, name, uses, shell = cur
        if stripped.startswith("name:"):
            name = stripped.split(":", 1)[1].strip().strip('"\'')
        elif stripped.startswith("uses:"):
            uses = stripped.split(":", 1)[1].strip().strip('"\'')
        elif stripped.startswith("shell:"):
            shell = stripped.split(":", 1)[1].strip().strip('"\'')
        cur = (line_no, name, uses, shell)
    flush()
    return jobs


def check_workflow_tools() -> bool:
    """Alat harus DIPASANG sebelum dipakai di workflow.

    Kegagalan nyata di proyek ini:
      * "msys2: command not found" -> langkah `shell: msys2 {0}` diletakkan
        sebelum `msys2/setup-msys2`,
      * "File ... no files found"  -> NSIS memakai berkas yang belum dibuat.
    """
    wf = ROOT / ".github" / "workflows" / "build-windows.yml"
    if not wf.is_file():
        print("  HILANG  .github/workflows/build-windows.yml")
        return False

    jobs = _workflow_jobs_steps(wf.read_text(encoding="utf-8", errors="replace"))
    masalah = []
    for job, steps in jobs.items():
        setup_done = False
        for line_no, name, uses, shell in steps:
            if "setup-msys2" in uses:
                setup_done = True
            elif shell.startswith("msys2") and not setup_done:
                masalah.append(
                    f"{job}: '{name or '(tanpa nama)'}' (baris {line_no}) "
                    f"memakai msys2 sebelum msys2/setup-msys2")
    if masalah:
        for m in masalah:
            print(f"  GAGAL    urutan alat: {m}")
        return False
    print("  ok       workflow: msys2 dipasang sebelum dipakai (tanpa pyyaml)")
    return True


def check_app_offline() -> bool:
    """Aplikasi Quick Race nyata (app/) harus tetap full offline & konsisten.

    Yang dijaga di sini adalah kesalahan yang sudah pernah benar-benar terjadi:
    - UI menyimpan data club di localStorage (harus SQLite lewat API),
    - state sesi disimpan di handler HTTP sehingga hilang tiap permintaan,
    - pesan tombol Unggah menjanjikan pengiriman padahal belum ada jaringan,
    - pencatatan race kehilangan timestamp decoder atau acuan GO.
    """
    import re as _re
    ok = True
    perlu = {
        "app/club.py": ["class ClubStore", "def simpan_race", "def races",
                        "BEGIN IMMEDIATE", "AS n_race"],
        "app/race.py": ["class RaceEngine", "def catat", "def klasemen",
                        "def simpan", "decoder_ts", "start_decoder_ts"],
        "app/static/quickrace.html": ['id="cdLayer"', 'id="modalSave"',
                                      'id="view-history"', 'id="modalPeserta"',
                                      'id="view-track"', "quickrace.js"],
        "app/static/quickrace.js": ["/api/race/start", "/api/race/go",
                                    "/api/race/finish", "/api/race/save",
                                    "/api/club/bootstrap", "RUTE_POST"],
        "app/webapp.py": ["/api/race/state", "/api/race/pass",
                          "/api/tracks/sync", "self._club_lock"],
    }
    for rel, tanda in perlu.items():
        f = ROOT / rel
        if not f.is_file():
            print(f"  HILANG  {rel}")
            ok = False
            continue
        t = f.read_text(encoding="utf-8", errors="replace")
        kurang = [x for x in tanda if x not in t]
        if kurang:
            print(f"  GAGAL   {rel:28s} belum memuat: {', '.join(kurang)}")
            ok = False

    js = ROOT / "app" / "static" / "quickrace.js"
    if js.is_file():
        t = js.read_text(encoding="utf-8", errors="replace")
        # data club tidak boleh disimpan di peramban
        for pola, sebab in (
            (r"localStorage\.setItem", "menyimpan data club di localStorage"),
            (r"sessionStorage\.", "menyimpan state di sessionStorage"),
            (r"https?://(?!127\.0\.0\.1|localhost)", "memanggil alamat internet"),
        ):
            if _re.search(pola, t):
                print(f"  GAGAL   quickrace.js {sebab}")
                ok = False
        # kelas CSS harus benar-benar ada (baris log pernah memakai .pline
        # yang tidak punya gaya -> teks berdesakan)
        html = (ROOT / "app" / "static" / "quickrace.html").read_text(
            encoding="utf-8", errors="replace")
        for kelas in ("pline",):
            if f'class="{kelas}"' in t or f"class=\"{kelas}" in t:
                print(f"  GAGAL   quickrace.js memakai kelas CSS .{kelas} yang tidak ada")
                ok = False
        # nilai halaman Decoder harus dibaca dari /api/state, bukan ditulis tetap
        if "segarkanDecoder" not in t:
            print("  GAGAL   halaman Decoder tidak membaca keadaan mesin (/api/state)")
            ok = False
        # v2.0.1: kontrol gain decoder kembali ada; panel detail teknis lama
        # tetap dihapus. Noise realtime tetap tampil di ringkasan.
        for ident in ("gainRange", "gainVal", "gainStatus", "gainDev", "decGain"):
            if f'id="{ident}"' not in html:
                print(f"  GAGAL   quickrace.html tidak memuat kontrol gain decoder ({ident})")
                ok = False
        for ident in ("decGainState", "gainHealth", "decoderDetails",
                      "decDiagnostic", "noiseChart"):
            if f'id="{ident}"' in html:
                print(f"  GAGAL   quickrace.html masih memuat panel lama ({ident})")
                ok = False
        for pola, sebab in (
            (r"Detail teknis decoder", "detail teknis decoder"),
        ):
            if _re.search(pola, t):
                print(f"  GAGAL   quickrace.js masih memuat {sebab}")
                ok = False
        for pola, sebab in (
            (r"/api/decoder/gain", "penyimpanan gain decoder"),
            (r"gainRange", "slider gain decoder"),
        ):
            if not _re.search(pola, t):
                print(f"  GAGAL   quickrace.js tidak memuat {sebab}")
                ok = False
        for ident in ("decNoise", "decNoiseMeta"):
            if f'id="{ident}"' not in html:
                print(f"  GAGAL   quickrace.html tidak memuat noise decoder realtime ({ident})")
                ok = False
        if "Kekuatan sinyal" not in html:
            print("  GAGAL   quickrace.html tidak memakai kolom Kekuatan sinyal")
            ok = False
        # membuka ulang aplikasi di tengah balapan tidak boleh memaksa SIAP
        if "setInterval(refreshRace" not in t or "Jangan menimpa keadaan sesi" not in t:
            print("  GAGAL   init memaksa status SIAP walau sesi masih berjalan")
            ok = False
        # Tombol Unggah hanya menjadwalkan antrean; server mengonfirmasi sukses.
        if '"queued": True' not in (ROOT / "app" / "webapp.py").read_text(
                encoding="utf-8", errors="replace"):
            print("  GAGAL   kontrak antrean unggah hilang dari app/webapp.py")
            ok = False
    if ok:
        print("  ok      aplikasi Quick Race offline (SQLite + API lokal, tanpa localStorage)")
    return ok



def check_gitignore() -> bool:
    """Arsip repo tidak boleh ikut membawa dependensi & hasil build.

    Pernah terjadi: zip paket ikut menyeret ``desktop/node_modules`` sampai
    205 MB. Untuk repo GitHub akibatnya lebih buruk (riwayat membengkak dan
    tidak bisa ditarik kembali), jadi aturannya dijaga di sini.
    """
    f = ROOT / ".gitignore"
    if not f.is_file():
        print("  HILANG  .gitignore")
        return False
    t = f.read_text(encoding="utf-8", errors="replace")
    wajib = ["node_modules/", "*.sqlite3", "__pycache__/", "build/", "dist/",
             "desktop/engine/"]
    kurang = [w for w in wajib if w not in t]
    if kurang:
        print(f"  GAGAL   .gitignore belum mengecualikan: {', '.join(kurang)}")
        return False
    print("  ok      .gitignore menahan node_modules, database & hasil build")
    return True

def check_data_update_rules() -> bool:
    """Aturan data saat update harus tertulis DAN tidak dilanggar installer.

    Risiko nyata: pembaruan/uninstall menghapus %APPDATA%\\YurLaps dan seluruh
    hasil balapan pengguna ikut hilang.
    """
    doc = ROOT / "docs" / "PRODUCTION-CHECKLIST.md"
    ok = True
    if not doc.is_file():
        return False
    teks = doc.read_text(encoding="utf-8", errors="replace")
    wajib = ["backup", "%APPDATA%", "SQLite", "DPAPI"]
    kurang = [k for k in wajib if k.lower() not in teks.lower()]
    if kurang:
        print(f"  GAGAL    aturan data/update belum membahas: {', '.join(kurang)}")
        ok = False

    iss = ROOT / "installer" / "stintlab.iss"
    if iss.is_file():
        t = iss.read_text(encoding="utf-8", errors="replace")
        # tidak boleh ada DeleteDir ke folder data
        for baris in t.splitlines():
            b = baris.strip().lower()
            if b.startswith("deletedir") and "appdata" in b.replace("{%appdata}", "appdata"):
                print(f"  GAGAL    installer menghapus folder data: {baris.strip()}")
                ok = False
    if ok:
        print("  ok       aturan data saat update tertulis & installer tidak menghapus data")
    return ok


def check_single_workflow() -> bool:
    """Hanya boleh ada satu workflow build; jalur Windows 8 sudah dihapus.

    Keputusan 2026-11: YurLaps untuk Windows 10+ saja. Job/jalur Windows 7/8/8.1
    di CI dibuang supaya tidak ada build yang menjanjikan sesuatu yang tidak
    bisa dijalankan Electron (Chromium butuh Windows 10+).
    """
    wd = ROOT / ".github" / "workflows"
    files = sorted(p.name for p in wd.glob("*.yml"))
    ok = True
    if len(files) > 1:
        print(f"  GAGAL    ada {len(files)} workflow: {', '.join(files)}")
        print("           cukup satu: build-windows.yml")
        ok = False
    wf = wd / "build-windows.yml"
    if not wf.is_file():
        print("  GAGAL    build-windows.yml tidak ada")
        return False
    teks = wf.read_text(encoding="utf-8", errors="replace")
    for kata in ("build-legacy-native", "YurLaps-Windows-Tk", "stintlab-win8"):
        if kata in teks:
            print(f"  GAGAL    build-windows.yml masih memuat '{kata}'")
            ok = False
    if ok:
        print("  ok       satu workflow build, tanpa jalur Windows 8")
    return ok


def check_decoder_workflow() -> bool:
    """Workflow harus mengunduh release YLP-1 dan menyertakan lisensi decoder."""
    ok = True
    wf = (ROOT / ".github" / "workflows" / "build-windows.yml").read_text(
        encoding="utf-8", errors="replace")
    for marker in ("DECODER_RELEASE_TAG", "protocol-check", "vendor/decoder", "NOTICES.txt",
                   "Khasya207/Yurlaps-Decoder", "build_wdi_simple.ps1", "wdi-simple.exe",
                   "tools/siapkan_lisensi_decoder.py"):
        if marker not in wf:
            print(f"  GAGAL    workflow tidak memuat {marker}")
            ok = False
    wf_low = wf.lower()
    if any(marker in wf_low for marker in ("openstint", "liquid-dsp", "libfec", "decoder/patch")):
        print("  GAGAL    workflow masih memuat decoder lama")
        ok = False
    if ok:
        print("  ok       workflow rilis YLP-1 + lisensi librtlsdr Blog")
    return ok


def check_no_external_imports() -> bool:
    """Skrip verifikasi harus jalan TANPA paket luar.

    Di CI ia dipanggil sebelum `pip install`. Pernah gagal karena mengimpor
    pyyaml ("ModuleNotFoundError: No module named 'yaml'"). Yang diizinkan
    hanya standard library.
    """
    path = Path(__file__).resolve()
    teks = path.read_text(encoding="utf-8", errors="replace")
    stdlib = {
        "argparse", "ast", "hashlib", "json", "os", "pathlib", "re", "shutil",
        "subprocess", "sys", "textwrap", "time", "typing", "io", "collections",
        "dataclasses", "functools", "itertools", "zipfile", "urllib", "tempfile",
        "__future__",
    }
    luar = set()
    for m in re.finditer(r"^\s*(?:import|from)\s+([a-zA-Z_][\w.]*)", teks, re.M):
        root = m.group(1).split(".")[0]
        if root not in stdlib:
            luar.add(root)
    luar.discard("__future__")
    luar.discard("app")          # paket proyek sendiri, ada di repo
    if luar:
        print(f"  GAGAL    verifikasi_file.py mengimpor paket luar: {', '.join(sorted(luar))}")
        return False
    print("  ok       verifikasi_file.py hanya memakai standard library")
    return True


def check_package_marker() -> bool:
    """Zip yang diunggah harus membawa penanda versi terbaru.

    Riwayat nyata: dua kali build gagal karena zip LAMA yang diunggah, bukan
    karena kode. Penanda ini membuat CI berhenti di detik pertama.
    """
    marker = ROOT / "VERSI-PAKET.txt"
    if not marker.is_file():
        print("  HILANG  VERSI-PAKET.txt (penanda paket)")
        return False
    text = marker.read_text(encoding="utf-8", errors="replace")
    if "driver-wdi-simple" not in text:
        print("  LAMA    VERSI-PAKET.txt: penanda driver wdi-simple tidak cocok")
        return False
    hook = ROOT / "desktop" / "build" / "installer-hooks.nsh"
    if hook.exists():
        print("  LAMA    desktop/build/installer-hooks.nsh masih ada (harus dihapus)")
        return False
    driver_nsh = ROOT / "desktop" / "build" / "driver.nsh"
    if not driver_nsh.is_file():
        print("  HILANG  desktop/build/driver.nsh (langkah driver installer)")
        return False
    driver_text = driver_nsh.read_text(encoding="utf-8", errors="replace")
    for needle, label in (("--driver-status", "status driver"),
                          ("--install-driver", "pemasangan driver"),
                          ("MB_RETRYCANCEL", "opsi Coba Lagi/Batal"),
                          ("IDRETRY yl_driver_check", "deteksi ulang decoder"),
                          ('$R1 == "5"', "kode batal UAC")):
        if needle not in driver_text:
            print(f"  LAMA    driver.nsh tidak memuat {needle} ({label})")
            return False
    if ("buka YurLaps > Decoder" in driver_text
            or "Buka YurLaps, lalu gunakan halaman Decoder" in driver_text):
        print("  LAMA    driver.nsh masih menyuruh membuka halaman Decoder")
        return False
    if "${IfNot} ${Silent}" not in driver_text:
        print("  LAMA    driver.nsh harus melewati langkah driver saat mode senyap")
        return False
    inno = (ROOT / "installer" / "stintlab.iss").read_text(encoding="utf-8", errors="replace")
    for needle in ("--driver-status", "--install-driver", "WizardSilent()"):
        if needle not in inno:
            print(f"  LAMA    installer/stintlab.iss tidak memuat {needle}")
            return False
    try:
        package = json.loads((ROOT / "desktop" / "package.json").read_text(encoding="utf-8"))
        include = package.get("build", {}).get("nsis", {}).get("include")
    except Exception:
        include = None
    if include != "build/driver.nsh":
        print(f"  LAMA    nsis.include seharusnya build/driver.nsh (ditemukan: {include})")
        return False
    print("  ok       penanda paket: driver-wdi-simple + driver.nsh")
    return True


def check_installer() -> bool:
    """Installer dikompilasi ISCC di CI — tidak bisa diuji di sandbox Linux.
    Jadi periksa hal-hal yang dulu benar-benar membuat build merah:

    * istilah terlarang ("dongle", "RTL-SDR") yang tak boleh muncul di UI,
    * tanda kutip kosong `""` di dalam Parameters [Run] -> "Mismatched or
      misplaced quotes",
    * baris yang diawali #13#10 -> "Unknown preprocessor directive" (ISPP
      mengira itu direktif, bukan konstanta Pascal),
    * fungsi [Code] yang dipanggil sebelum dideklarasikan -> "Unknown
      identifier" (persis seperti UseZadig/UseZadigAndNotUpdate).
    """
    path = ROOT / "installer" / "stintlab.iss"
    if not path.is_file():
        print("  HILANG  installer/stintlab.iss")
        return False
    text = path.read_text(encoding="utf-8", errors="replace")
    problems = []

    low = text.lower()
    for word in ("dongle", "rtl-sdr"):
        if word in low:
            problems.append(f'kata terlarang "{word}" muncul di installer')

    for i, line in enumerate(text.splitlines(), 1):
        if line.strip().lower().startswith("parameters:") and '""' in line:
            problems.append(f"baris {i}: Parameters memuat kutip ganda bersarang")
        # ISPP memperlakukan SETIAP baris yang diawali '#' sebagai direktif.
        # String Pascal yang dipecah sehingga baris berikutnya diawali #13#10
        # membuat ISCC berhenti dengan "Unknown preprocessor directive".
        if re.match(r"\s*#[0-9]", line):
            problems.append(
                f"baris {i}: baris diawali '{line.lstrip()[:3]}' - ISPP "
                f"menganggapnya direktif; satukan #13#10 dengan baris sebelumnya")

    # Typo klasik: ewWaitUntilTerminate (kurang 'd') -> "Unknown identifier".
    if re.search(r"ewWaitUntilTerminate\b", text):
        problems.append("ewWaitUntilTerminate salah tulis (harus ewWaitUntilTerminated)")

    if "[Code]" in text:
        code = text.split("[Code]", 1)[1]
        # Komentar Pascal ({ ... }) berakhir pada "}" pertama, jadi kurung
        # kurawal di dalam komentar memotongnya -> syntax error. Di [Code]
        # kita hanya memakai komentar "//".
        for i, line in enumerate(code.splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith("{") and not stripped.startswith("{#"):
                problems.append(
                    f"[Code] baris {i}: komentar {{...}} dipakai; pakai // "
                    f"(kurung kurawal di dalam komentar memotong komentar)")
        defs: dict[str, int] = {}
        for i, line in enumerate(code.splitlines()):
            m = re.match(r"\s*(?:function|procedure)\s+(\w+)", line)
            if m:
                defs.setdefault(m.group(1).lower(), i)
        for i, line in enumerate(code.splitlines()):
            if re.match(r"\s*(?:function|procedure)\s+", line):
                continue
            for name in re.findall(r"(\w+)\s*\(", line):
                key = name.lower()
                if key in KEYWORDS or key not in defs:
                    continue
                if defs[key] > i:
                    problems.append(
                        f"[Code] '{name}' dipanggil sebelum dideklarasikan "
                        f"(pindahkan fungsinya ke atas)")
        if "param:UPDATEZIP" not in text:
            problems.append("[Code] /UPDATEZIP tidak dibaca lewat {param:UPDATEZIP}")

    if problems:
        for msg in problems:
            print(f"  GAGAL    installer: {msg}")
        return False
    print("  ok       installer: istilah, kutip [Run], urutan [Code] bersih")
    return True


def check_workflow_order() -> bool:
    """Inno packages win-unpacked produced by electron-builder."""
    wf = ROOT / ".github" / "workflows" / "build-windows.yml"
    text = wf.read_text(encoding="utf-8")
    npm, copy, inno = (text.find(marker) for marker in
                       ("run: npm run dist", "Copy-Item dist-electron", "ISCC.exe"))
    if not (0 <= npm < copy < inno):
        print("  GAGAL    urutan build harus Electron -> salin aplikasi -> Inno")
        return False
    print("  ok       workflow: Electron -> salin aplikasi -> Inno")
    return True


def check_required() -> bool:
    missing = [r for r in REQUIRED if not (ROOT / r).is_file()]
    if not missing:
        print(f"  ok      {len(REQUIRED)} file wajib lengkap")
        return True
    print("  HILANG  file wajib berikut tidak ada di repo:")
    for m in missing:
        print(f"            - {m}")
    print("          -> paket pembaruan sepertinya menimpa folder app/ secara")
    print("             tidak lengkap. Salin ULANG seluruh folder app/ (bukan")
    print("             hanya beberapa file), lalu push lagi.")
    return False


def check_imports() -> bool:
    """Setiap 'from .x import' / 'from app.x import' harus punya file-nya."""
    ok = True
    for f in sorted((ROOT / "app").glob("*.py")):
        text = f.read_text(encoding="utf-8", errors="replace")
        for target in re.findall(r"from \.([a-z_]+) import", text):
            if not (ROOT / "app" / f"{target}.py").is_file():
                print(f"  PATAH   {f.name}: 'from .{target} import ...' "
                      f"tetapi app/{target}.py tidak ada")
                ok = False
        for target in re.findall(r"from app\.([a-z_]+) import", text):
            if not (ROOT / "app" / f"{target}.py").is_file():
                print(f"  PATAH   {f.name}: 'from app.{target} import ...' "
                      f"tetapi app/{target}.py tidak ada")
                ok = False
    if ok:
        print("  ok      semua impor internal utuh")
    return ok


def fingerprint(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    except Exception:
        return "(tidak ada)"


def check_versions() -> bool:
    code = (ROOT / "app/config.py").read_text(encoding="utf-8")
    version = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', code, re.M).group(1)
    package = json.loads((ROOT / "desktop/package.json").read_text())
    lock = json.loads((ROOT / "desktop/package-lock.json").read_text())
    versions = [package.get("version"), lock.get("version"),
                lock.get("packages", {}).get("", {}).get("version")]
    if any(value != version for value in versions):
        print(f"  GAGAL    versi mesin {version} tidak sama dengan Electron/lock: {versions}")
        return False
    installer = (ROOT / "installer/stintlab.iss").read_text(encoding="utf-8")
    if f'#define AppVersion "{version}"' not in installer:
        print(f"  GAGAL    installer/stintlab.iss: AppVersion harus {version}")
        return False
    if version not in (ROOT / "VERSI-PAKET.txt").read_text(encoding="utf-8"):
        print("  GAGAL    penanda paket tidak memuat versi aplikasi")
        return False
    print(f"  ok       versi mesin, Electron, lockfile, installer, dan paket: {version}")
    return True


def check_update_url() -> bool:
    """Rilis harus menunjuk domain publik, bukan URL deployment Vercel."""
    package_text = (ROOT / "desktop/package.json").read_text(encoding="utf-8")
    package = json.loads(package_text)
    urls = [entry.get("url", "") for entry in package.get("build", {}).get("publish", [])
            if isinstance(entry, dict)]
    expected = "https://www.yurlaps.com/releases/"
    ok = expected in [url.rstrip("/") + "/" for url in urls]
    if not ok:
        print(f"  GAGAL    publish.url Electron harus {expected} (ditemukan: {urls})")
    if "vercel" in package_text.lower():
        print("  GAGAL    desktop/package.json masih menyebut URL deployment Vercel")
        ok = False
    updater = (ROOT / "app/updater.py").read_text(encoding="utf-8")
    if 'DEFAULT_MANIFEST_URL = "https://www.yurlaps.com/releases/manifest.json"' not in updater:
        print("  GAGAL    DEFAULT_MANIFEST_URL harus https://www.yurlaps.com/releases/manifest.json")
        ok = False
    if ok:
        print(f"  ok       URL pembaruan memakai domain publik {expected}")
    return ok

def check_v201_features() -> bool:
    """Guard rilis v2.0.1: bank TTS 4 suara, kecepatan saat pemutaran, gain 0-49 dB."""
    ok = True

    def fail(message: str):
        nonlocal ok
        print(f"  GAGAL    {message}")
        ok = False

    def read(rel: str) -> str:
        return (ROOT / rel).read_text(encoding="utf-8", errors="replace")

    # ---- Gain decoder 0-49 dB (menggantikan kunci 49 dB v2.0.0) ----------
    config = read("app/config.py")
    for marker in ("DECODER_GAIN_MIN_DB = 0.0", "DECODER_GAIN_MAX_DB = 49.0",
                   "DECODER_GAIN_DEFAULT_DB = 20.0", "def clamp_decoder_gain",
                   "decoder_gain: float = DECODER_GAIN_DEFAULT_DB",
                   "def effective_decoder_args", "legacy_gain", "raw_gain",
                   "clean_devices"):
        if marker not in config:
            fail(f"app/config.py: belum memuat kontrak gain v2.0.1 ({marker!r})")
    if "DECODER_GAIN_DB = 49.0" in config:
        fail("app/config.py: konstanta gain terkunci 49 dB lama masih ada")
    if '"%g" % gain' not in config:
        fail('app/config.py: effective_decoder_args harus memakai "-g", "%g" % gain')

    manager = read("app/decoder_manager.py")
    for marker in ("def apply_gain", "clamp_decoder_gain",
                   "effective_decoder_args", "gain {gain:g} dB"):
        if marker not in manager:
            fail(f"app/decoder_manager.py: belum memuat kontrak gain ({marker!r})")

    webapp_py = read("app/webapp.py")
    for marker in ('"/api/decoder/gain"',
                   '"/api/decoder/gain", "/api/decoder/restart", "/api/decoder/select"',
                   "Selesaikan sesi sebelum mengubah gain atau restart decoder.",
                   "Pengaturan decoder terkunci selama sesi berjalan",
                   '"decoder_gain": (0.0, 49.0)',
                   '"decoder_gain": float',
                   'if "gain" in data and "decoder_gain" not in data:',
                   'if "gain" in data or "decoder_gain" in data:',
                   "gain harus berupa angka (0–49 dB)",
                   "Gain harus 0–49 dB.",
                   "mgr.apply_gain(gain)",
                   "ctx.cfg.decoder_gain = gain",
                   'snap["decoder"]["gain"] = cfg.decoder_gain',
                   '"decoder_gain": cfg.decoder_gain'):
        if marker not in webapp_py:
            fail(f"app/webapp.py: belum memuat kontrak gain v2.0.1 ({marker!r})")

    signal = read("app/signal_quality.py")
    for banned in ("gain_status", "def grade"):
        if banned in signal:
            fail(f"app/signal_quality.py: penilaian gain ({banned}) harus dihapus")
    native = read("app/native.py")
    for banned in ("decoder_gain", "lbl_gain", "def _set_gain"):
        if banned in native:
            fail(f"app/native.py: kontrol/tampilan gain ({banned}) harus dihapus")
    if "lbl_noise" not in native or "Realtime dari status decoder" not in native:
        fail("app/native.py: noise decoder realtime harus tampil")
    if "KEKUATAN SINYAL" not in native:
        fail("app/native.py: kolom Lintasan terakhir harus KEKUATAN SINYAL")

    html = read("app/static/quickrace.html")
    for ident in ("gainRange", "gainVal", "gainStatus", "gainDev", "decGain"):
        if f'id="{ident}"' not in html:
            fail(f"quickrace.html: kontrol gain {ident} harus ada kembali")
    for ident in ("decGainState", "gainHealth", "decoderDetails",
                  "decDiagnostic", "noiseChart"):
        if f'id="{ident}"' in html:
            fail(f"quickrace.html: panel lama {ident} harus tetap dihapus")
    for marker in ("Gain penerima", "Gain tuner", "dibaca dari pengaturan",
                   'min="0" max="49" step="0.1"'):
        if marker not in html:
            fail(f"quickrace.html: belum memuat kontrak gain v2.0.1 ({marker!r})")

    qr_js = read("app/static/quickrace.js")
    for marker in ("/api/decoder/gain", "gainRange", "gainSibuk",
                   "uiConfirm('Ubah gain ke '", "sedangJalan()",
                   "disimpan · decoder dijalankan ulang",
                   "disimpan · decoder tidak sedang dikelola YurLaps",
                   "gagal disimpan"):
        if marker not in qr_js:
            fail(f"quickrace.js: belum memuat kontrak gain v2.0.1 ({marker!r})")

    messages = read("app/i18n_en_messages.py")
    for marker in ('"Gain penerima": "Receiver gain"',
                   '"disimpan · decoder dijalankan ulang":',
                   '"Selesaikan sesi sebelum mengubah gain atau restart decoder.":'):
        if marker not in messages:
            fail(f"app/i18n_en_messages.py: terjemahan gain v2.0.1 hilang ({marker!r})")
    i18n_patterns = read("app/i18n_en.py")
    for marker in ("Ubah gain ke (.+) dB", "Pemanasan TTS gagal dimulai"):
        if marker not in i18n_patterns:
            fail(f"app/i18n_en.py: pola terjemahan v2.0.1 hilang ({marker!r})")

    # ---- TTS v2.0.1: 4 suara, bank pra-render, kecepatan saat pemutaran ---
    tts_py = read("app/tts.py")
    for marker in ("BANK_FORMAT_VERSION = 1", 'BANK_DIR_NAME = "bank"',
                   "COUNTDOWN_MAX_CLIP = 15", "ASSEMBLE_PART_GAP_MS = 80",
                   "ASSEMBLE_WORD_GAP_MS = 30", "MAX_ASSEMBLE_PARTS = 64",
                   "MAX_TTS_TEXT_LENGTH = 600", "def bank_version",
                   "def bank_roots", "def runtime_bank_root",
                   "def bundled_bank_dir", "def static_bank_clips",
                   "def _bank_clip_or_synth", "def assemble(",
                   "def warmup(", "def warmup_status(",
                   "_synthesize_uncached(text, voice_id, 1.0, language)",
                   'if kind in ("name", "text"):', 'if kind == "phrase":',
                   'if kind == "countdown":', 'if kind == "number":',
                   'if kind == "time":', 'if kind == "remaining":',
                   "Bagian TTS tidak valid", "Teks TTS kosong",
                   "Teks TTS terlalu panjang",
                   "Jenis klip bank TTS tidak valid",
                   "Kunci klip bank TTS tidak valid"):
        if marker not in tts_py:
            fail(f"app/tts.py: belum memuat kontrak bank/parts v2.0.1 ({marker!r})")
    for voice in ("F1", "F2", "M1", "M2"):
        if f'"id": "{voice}"' not in tts_py:
            fail(f"app/tts.py: katalog 4 suara kehilangan {voice}")
    for retired, replacement in (("F3", "F1"), ("F4", "F1"), ("F5", "F1"),
                                 ("M3", "M1"), ("M4", "M1"), ("M5", "M1")):
        if f'"{retired}": "{replacement}"' not in tts_py:
            fail(f"app/tts.py: migrasi suara {retired}->{replacement} hilang")
        if f'{{"id": "{retired}"' in tts_py:
            fail(f"app/tts.py: suara lama {retired} masih ada di katalog")
    start = tts_py.find("def bank_version()")
    end = tts_py.find("def _bundled_bank_roots()", start)
    if start < 0 or end <= start:
        fail("app/tts.py: bank_version tidak dapat diperiksa")
    elif "rate" in tts_py[start:end].split('"""')[-1]:
        fail("app/tts.py: tts_rate tidak boleh masuk ke bank_version")
    try:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from app import tts as tts_module
        counts = {lang: len(tts_module.static_bank_clips(lang))
                  for lang in ("id-ID", "en-US")}
        if counts != {"id-ID": 54, "en-US": 66}:
            fail(f"app/tts.py: jumlah klip statis salah ({counts})")
        if tuple(tts_module.VOICE_IDS) != ("F1", "F2", "M1", "M2"):
            fail(f"app/tts.py: VOICE_IDS salah ({tts_module.VOICE_IDS})")
    except Exception as exc:
        fail(f"app/tts.py: gagal memuat kontrak bank ({exc})")

    overlay_tts = read("app/overlay_tts.py")
    for marker in ("AUDIO_GAP_MS = 90", "def build_tts_cues",
                   "def default_assemble", "def _stretch_pcm_mono16",
                   '"parts": parts',
                   "tts.synthesize(text, voice_id=voice, rate=1.0, language=language)",
                   "tts.assemble(parts, voice_id=voice, language=language)",
                   "frames = _stretch_pcm_mono16(frames, target_rate, rate)"):
        if marker not in overlay_tts:
            fail(f"app/overlay_tts.py: belum memuat kontrak v2.0.1 ({marker!r})")

    sounds = read("app/static/sounds.js")
    for marker in ("decoder_noise", "onDecoderNoise",
                   "function pickBrowserVoice(language)",
                   "langOf(voice)===target", "langOf(voice)===prefix",
                   "Never fall back to a browser voice without the matching locale",
                   "No client-side fetch timeout",
                   "SUPERTONIC_AUDIO_TIMEOUT_MS", "preservesPitch",
                   "playbackRate", "/api/tts/assemble",
                   "function bankReady()", "ttsBankVersion",
                   "const LEGACY_VOICE_MAP={F3:'F1',F4:'F1',F5:'F1',M3:'M1',M4:'M1',M5:'M1'}"):
        if marker not in sounds:
            fail(f"app/static/sounds.js: belum memuat kontrak TTS v2.0.1 ({marker!r})")
    if "SUPERTONIC_FETCH_TIMEOUT_MS" in sounds:
        fail("app/static/sounds.js: timeout fetch TTS lama masih ada")

    for marker in ("Kecepatan bicara", 'id="soundRate"',
                   'min="0.7" max="1" step="0.1"',
                   "Empat suara bawaan Supertonic 3"):
        if marker not in html:
            fail(f"quickrace.html: belum memuat kontrol TTS v2.0.1 ({marker!r})")

    build_tool = read("tools/build_tts_bank.py")
    for marker in ("def build_bank", "def verify_bank", "--verify-only",
                   "tts._synthesize_uncached(text, voice, 1.0, language)"):
        if marker not in build_tool:
            fail(f"tools/build_tts_bank.py: belum memuat {marker!r}")

    fetch_tool = read("tools/fetch_tts_assets.py")
    for voice in ("F1", "F2", "M1", "M2"):
        if f'"voice_styles/{voice}.json"' not in fetch_tool:
            fail(f"tools/fetch_tts_assets.py: pin voice_styles/{voice}.json hilang")
    for retired in ("F3", "F4", "F5", "M3", "M4", "M5"):
        if f'"voice_styles/{retired}.json"' in fetch_tool:
            fail(f"tools/fetch_tts_assets.py: masih memin suara lama {retired}")

    workflow = read(".github/workflows/build-windows.yml")
    for marker in ("Yang berubah di 2.0.1", "python tools/build_tts_bank.py",
                   "--verify-only --dest desktop/engine/_internal/app/tts_voices/bank"):
        if marker not in workflow:
            fail(f"workflow: belum memuat kontrak v2.0.1 ({marker!r})")
    bank_build = workflow.find("python tools/build_tts_bank.py")
    pyinstaller_pos = workflow.find("pyinstaller --noconfirm --clean tools/engine.spec")
    bank_verify = workflow.find(
        "--verify-only --dest desktop/engine/_internal/app/tts_voices/bank")
    if not (0 <= bank_build < pyinstaller_pos < bank_verify):
        fail("urutan workflow harus build bank -> PyInstaller -> verifikasi bank")

    bat = read("build_exe.bat")
    if not (0 <= bat.find("tools\\fetch_tts_assets.py")
            < bat.find("tools\\build_tts_bank.py") < bat.find("tools\\engine.spec")):
        fail("build_exe.bat harus fetch aset -> build bank -> PyInstaller")

    orange = read("docs/ORANGE-PI-4-PRO.md")
    for marker in ("4 suara", "11 berkas", "tools/build_tts_bank.py",
                   "supertonic-3-bc1ccad98fce"):
        if marker not in orange:
            fail(f"docs/ORANGE-PI-4-PRO.md: belum memuat v2.0.1 ({marker!r})")
    third = read("THIRD-PARTY.md")
    for marker in ("11 berkas aset", "tools/build_tts_bank.py"):
        if marker not in third:
            fail(f"THIRD-PARTY.md: belum memuat v2.0.1 ({marker!r})")

    if ok:
        print("  ok       fitur rilis 2.0.1: bank TTS 4 suara + kecepatan pemutaran, fallback locale ketat, gain decoder 0-49 dB")
    return ok


def check_event_contract() -> bool:
    """Kontrak Event: hanya qualifying/final, heat ditolak, target waktu tanpa DNF."""
    ok = True

    def fail(message: str):
        nonlocal ok
        print(f"  GAGAL    {message}")
        ok = False

    def read(rel: str) -> str:
        return (ROOT / rel).read_text(encoding="utf-8", errors="replace")

    events_py = read("app/events.py")
    if 'PHASE_KINDS = ("qualifying", "final")' not in events_py:
        fail("app/events.py: PHASE_KINDS harus hanya qualifying dan final")
    if "LEGACY_HEAT_MESSAGE" not in events_py:
        fail("app/events.py: LEGACY_HEAT_MESSAGE hilang")
    if "heat / 2h-final" not in events_py:
        fail("app/events.py: pesan penolakan format heat/2h-final hilang")
    for banned in ("DSQ tidak naik", "and DSQ do not advance"):
        if banned in events_py:
            fail(f"app/events.py: aturan bump masih menyebut DSQ ({banned})")
    quickrace_js = read("app/static/quickrace.js")
    if "DSQ tidak naik" in quickrace_js or "DNS, DNQ, dan DSQ" in quickrace_js:
        fail("app/static/quickrace.js: aturan bump masih menyebut DSQ")
    quickrace_html = read("app/static/quickrace.html")
    for label, text in (("app/static/quickrace.js", quickrace_js),
                        ("app/static/quickrace.html", quickrace_html)):
        for banned in ("2h-final", "Klasemen Heat", "kind === 'heat'"):
            if banned in text:
                fail(f"{label}: template masih memuat format/fase lama ({banned})")
    if "khusus target jumlah lap" not in quickrace_html:
        fail("app/static/quickrace.html: tooltip DNF harus menyebut khusus target jumlah lap")
    if "Pada target waktu" not in quickrace_html:
        fail("app/static/quickrace.html: dialog Stop harus menjelaskan target waktu")

    try:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from app.events import EventError, normalize_format
        for legacy in ("2h-final", {"id": "2h-final", "phases": []},
                       {"phases": [{"kind": "heat"}]}):
            try:
                normalize_format(legacy)
            except EventError as exc:
                if "heat / 2h-final" not in str(exc):
                    fail(f"normalize_format menolak legacy tanpa pesan jelas: {exc}")
            else:
                fail(f"normalize_format harus menolak format lama: {legacy!r}")

        from app.race_results import canonical_status
        cases = [
            (("DNF",), {"started": True, "finished": False, "eligible": True,
                        "target": "time", "live": False}, "FIN"),
            (("DNQ",), {"started": True, "finished": False, "eligible": False,
                        "target": "time", "live": False}, "DNQ"),
            (("",), {"started": False, "finished": False, "eligible": False,
                     "target": "time", "live": False}, "DNS"),
            (("",), {"started": True, "finished": False, "eligible": True,
                     "target": "time", "live": True}, "LIVE"),
            (("DNF",), {"started": True, "finished": False, "eligible": True,
                        "target": "laps", "live": False}, "DNF"),
            (("DNF",), {"started": True, "finished": False, "eligible": False,
                        "target": "laps", "live": False}, "DNQ"),
        ]
        for args, kwargs, expected in cases:
            actual = canonical_status(*args, **kwargs)
            if actual != expected:
                fail(f"canonical_status{args} {kwargs}: {actual!r} != {expected!r}")
    except Exception as exc:
        fail(f"cek kontrak Event dinamis gagal: {exc}")

    if ok:
        print("  ok       kontrak Event: hanya qualifying/final, heat/2h-final ditolak, target waktu tanpa DNF")
    return ok


def check_v103_features() -> bool:
    """Guard perilaku rilis v1.0.4 (termasuk kontrak v1.0.3) yang tidak cukup dibuktikan satu penanda file."""
    ok = True

    def fail(message: str):
        nonlocal ok
        print(f"  GAGAL    {message}")
        ok = False

    # Signal readings stay in physical dB units, never a percentage score.
    signal = (ROOT / "app" / "signal_quality.py").read_text(
        encoding="utf-8", errors="replace")
    for banned in ("signal_percent", "quality_percent", "signal_score"):
        if banned in signal:
            fail(f"app/signal_quality.py masih memuat skor persen ({banned})")
    quickrace_js = (ROOT / "app" / "static" / "quickrace.js").read_text(
        encoding="utf-8", errors="replace")
    for needle in ("mer_db", "snr_db", "dBFS"):
        if needle not in quickrace_js:
            fail(f"quickrace.js tidak menampilkan sinyal dalam dB ({needle})")

    # Five separate sound test buttons; no combined "Tes suara" button.
    html = (ROOT / "app" / "static" / "quickrace.html").read_text(
        encoding="utf-8", errors="replace")
    for ident in ("soundTestPassing", "soundTestIgnore", "soundTestCountdown",
                  "soundTestHorn", "soundTestTts"):
        if f'id="{ident}"' not in html:
            fail(f"quickrace.html tidak memuat tombol tes suara terpisah {ident}")
    if 'id="soundTestAll"' in html or ">Tes suara<" in html:
        fail("quickrace.html masih memuat tombol Tes suara gabungan")

    # Supertonic 3 runtime + pinned assets actually ship in the Windows build.
    workflow = (ROOT / ".github" / "workflows" / "build-windows.yml").read_text(
        encoding="utf-8", errors="replace")
    if "DECODER_RELEASE_TAG: decoder-v0.2.1" not in workflow:
        fail("workflow tidak memin decoder-v0.2.1")
    positions = [workflow.find(marker) for marker in (
        "tools/fetch_tts_assets.py", "python tools/build_tts_bank.py",
        "pyinstaller --noconfirm --clean tools/engine.spec",
        "tools/smoke_supertonic.py --engine")]
    if not all(position >= 0 for position in positions) or positions != sorted(positions):
        fail("urutan workflow harus unduh aset Supertonic -> bangun bank -> PyInstaller -> smoke TTS")
    requirements = (ROOT / "requirements.txt").read_text(
        encoding="utf-8", errors="replace")
    for package in ("supertonic", "onnxruntime", "soundfile"):
        if not re.search(
                rf'^{re.escape(package)}==\S+ ; sys_platform == "win32"',
                requirements, re.MULTILINE):
            fail(f"requirements.txt tidak memin {package} untuk Windows saja")

    # Local login hardening.
    webapp = (ROOT / "app" / "webapp.py").read_text(
        encoding="utf-8", errors="replace")
    for marker in ("_parse_host_header", "_hostname_allowed",
                   "_origin_matches_host", "_tokens_equal",
                   "secrets.compare_digest", "HttpOnly; SameSite=Lax"):
        if marker not in webapp:
            fail(f"app/webapp.py belum memuat pengerasan login ({marker})")
    for script in ("/static/auth.js", "/static/i18n.js", "/static/quickrace.js"):
        if script not in html:
            fail(f"quickrace.html tidak memuat {script}")
    if not (0 <= html.find("/static/auth.js") < html.find("/static/i18n.js")
            < html.find("/static/quickrace.js")):
        fail("auth.js harus dimuat sebelum i18n.js dan quickrace.js")
    desktop_main = (ROOT / "desktop" / "src" / "main" / "index.js").read_text(
        encoding="utf-8", errors="replace")
    for marker in ("will-navigate", "will-redirect", "will-attach-webview",
                   "X-YurLaps-Token", "#t="):
        if marker not in desktop_main:
            fail(f"desktop main belum membatasi/mentransfer sesi ({marker})")

    # Event lap detail in desktop + translation + backfill exporter.
    events_py = (ROOT / "app" / "events.py").read_text(
        encoding="utf-8", errors="replace")
    for marker in ('"lap_details": driver_laps', "def _published_lap_stats",
                   "published_best_laps"):
        if marker not in events_py:
            fail(f"app/events.py belum memuat proyeksi detail lap ({marker})")
    for marker in ("function renderEventSesiLapsModal", "data-ev-sesi-stage",
                   "eventLapPaceStats"):
        if marker not in quickrace_js:
            fail(f"quickrace.js belum memuat detail lap Event ({marker})")
    for marker in ("sesiLapsStats", "sesiLapsRows"):
        if marker not in html:
            fail(f"quickrace.html belum memuat modal detail lap ({marker})")
    messages = (ROOT / "app" / "i18n_en_messages.py").read_text(
        encoding="utf-8", errors="replace")
    for marker in ("Lihat lap dan statistik", "View laps and statistics",
                   "3 lap berurutan", "5 lap berurutan"):
        if marker not in messages:
            fail(f"terjemahan Inggris detail lap belum lengkap ({marker})")

    if ok:
        print("  ok       fitur rilis: sinyal dB, tes suara terpisah, Supertonic, login aman, detail lap Event")
    return ok


def check_v105_features() -> bool:
    """Guard perilaku rilis v1.0.5: countdown presisi, TTS bersih, sinkron SSE UI."""
    ok = True

    def fail(message: str):
        nonlocal ok
        print(f"  GAGAL    {message}")
        ok = False

    def read(rel: str) -> str:
        return (ROOT / rel).read_text(encoding="utf-8", errors="replace")

    race_py = read("app/race.py")
    if not re.search(r"^COUNTDOWN_STEP_S\s*=\s*1\.5\b", race_py, re.M):
        fail("app/race.py: COUNTDOWN_STEP_S harus tetap 1.5 detik")
    for marker in ("self.on_event", "def next_tick_delay("):
        if marker not in race_py:
            fail(f"app/race.py belum memuat event/deadline countdown ({marker})")

    main_py = read("app/main.py")
    for marker in ("race.next_tick_delay(limit=delay)",
                   "self._stop.wait(max(0.005, delay))"):
        if marker not in main_py:
            fail(f"app/main.py belum memakai deadline tick countdown ({marker})")

    webapp_py = read("app/webapp.py")
    for marker in ("def _publish_race_event(", '"kind": "race_event"',
                   "race.on_event = self._publish_race_event"):
        if marker not in webapp_py:
            fail(f"app/webapp.py belum menyiarkan race_event lewat SSE ({marker})")

    tts_py = read("app/tts.py")
    for marker in ("def sanitize_tts_text(", "text = sanitize_tts_text(text)",
                   "def _indexer_supported_chars(", "unicode_indexer.json",
                   "mapped >= 0"):
        if marker not in tts_py:
            fail(f"app/tts.py belum memuat sanitasi teks TTS ({marker})")
    if not re.search(r"if not supported:\s*\n\s*return None", tts_py):
        fail("app/tts.py: indexer kosong harus fallback ke aturan Unicode")

    sounds_js = read("app/static/sounds.js")
    for marker in (
        "COUNTDOWN_PREWARM_VALUES=[5,4,3,2,1,6,7,8,9,10,11,12,13,14,15]",
        "COUNTDOWN_TONE_GAP_MS=140", "function playCountdownNumber(",
        "function handleRaceEnvelope(env)", "onRaceEvent:handler=>",
        "function spellNumber(", "function timeWords(",
    ):
        if marker not in sounds_js:
            fail(f"app/static/sounds.js belum memuat countdown/ejaan/SSE ({marker})")

    quickrace_js = read("app/static/quickrace.js")
    for marker in ("function reconcileRaceUi(race)",
                   "function applyRaceUiEvent(envelope)",
                   "window.YurLapsEvents.onRaceEvent(applyRaceUiEvent)",
                   "snapshotMax < raceUiState.eventId",
                   "raceFinishedNotice!==sesi.session_id"):
        if marker not in quickrace_js:
            fail(f"app/static/quickrace.js belum memuat sinkron UI SSE ({marker})")
    if quickrace_js.count("reconcileRaceUi(") < 3:
        fail("app/static/quickrace.js: reconcileRaceUi harus dipakai di jalur snapshot")

    workflow = read(".github/workflows/build-windows.yml")
    gate = ("if: github.event_name == 'workflow_dispatch' && "
            "inputs.publish_release == true && "
            "startsWith(github.ref, 'refs/tags/v')")
    if gate not in workflow:
        fail("workflow: publikasi R2 harus manual (workflow_dispatch + publish_release + tag v*)")

    if ok:
        print("  ok       fitur rilis 1.0.5: countdown 1,5 dtk + prewarm, sanitasi TTS, ejaan, SSE UI, publikasi R2 manual")
    return ok


def check_v200_features() -> bool:
    """Guard rilis v2.0.1: fitur v2.0.0 + bank TTS/4 suara/gain 0-49 dB.

    Kontrak lama (impor eksternal dihapus, lisensi/sumber decoder lengkap,
    Event qualifying/final, target waktu tanpa DNF) tetap dijaga. Penguncian
    gain 49 dB dari v2.0.0 digantikan gain 0-49 dB yang dapat diatur di v2.0.1.
    """
    ok = True

    def fail(message: str):
        nonlocal ok
        print(f"  GAGAL    {message}")
        ok = False

    def read(rel: str) -> str:
        return (ROOT / rel).read_text(encoding="utf-8", errors="replace")

    expected = "2.0.1"
    config_version = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"',
                               read("app/config.py"), re.M)
    if not config_version or config_version.group(1) != expected:
        fail(f"app/config.py: APP_VERSION harus {expected}")
    try:
        package = json.loads(read("desktop/package.json"))
        lock = json.loads(read("desktop/package-lock.json"))
        if package.get("version") != expected:
            fail(f"desktop/package.json: versi harus {expected}")
        if (lock.get("version") != expected or
                lock.get("packages", {}).get("", {}).get("version") != expected):
            fail(f"desktop/package-lock.json: versi root harus {expected}")
    except Exception as exc:
        fail(f"versi Electron/lock tidak dapat dibaca: {exc}")
    if f'#define AppVersion "{expected}"' not in read("installer/stintlab.iss"):
        fail(f"installer/stintlab.iss: AppVersion harus {expected}")

    docs = {
        "VERSI-PAKET.txt": [
            f"PAKET       : {expected} (Electron)",
            f"Yang berubah di {expected}",
            "tools/build_tts_bank.py",
            "tools/fetch_ffmpeg.py",
            "Layar Live",
            "Empat suara Supertonic 3",
            "Gain decoder dapat diatur lagi",
        ],
        "README.md": [
            f"# YurLaps {expected}",
            f"## Perubahan {expected}",
            f"YurLaps-Setup-{expected}.exe",
            "Layar Live",
            "Simpan overlay",
            "Bank suara TTS",
            "Empat suara Supertonic 3",
            "Gain decoder dapat diatur lagi",
        ],
        "PANDUAN-BUILD-EXE.md": [
            f"# Build YurLaps Windows {expected}",
            f"YurLaps-Setup-{expected}.exe",
            f"v{expected}",
            "tools\\build_tts_bank.py",
            "tools\\fetch_ffmpeg.py",
        ],
        "docs/PRODUCTION-CHECKLIST.md": [
            f"# Checklist produksi YurLaps {expected}",
            f"v{expected}",
            "skema 22",
            "Layar Live",
            "Simpan overlay",
            "tools/build_tts_bank.py",
            "Gain tuner",
            "empat suara bawaan",
        ],
        "DEPLOY-UPDATE-WEBSITE.md": [
            f"YurLaps-Setup-{expected}.exe",
            f"v{expected}",
        ],
        "docs/DEPLOY-CLOUDFLARE-R2.md": [
            f"YurLaps-Setup-{expected}.exe",
            f"v{expected}",
        ],
    }
    for rel, markers in docs.items():
        path = ROOT / rel
        if not path.is_file():
            fail(f"{rel} tidak ada")
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for marker in markers:
            if marker not in text:
                fail(f"{rel}: tidak memuat penanda rilis v{expected} ({marker!r})")

    # Fitur impor hasil race eksternal harus hilang total, bukan disembunyikan.
    for rel in ("app/race_import.py", "tests/test_recovery_import.py"):
        if (ROOT / rel).exists():
            fail(f"{rel} masih ada (fitur impor harus dihapus)")
    recovery = read("tests/test_recovery.py")
    for marker in ("class RecoveryTests",
                   "def test_receiver_survives_callback_error_without_replaying",
                   "def test_status_poll_acquires_context_before_store"):
        if marker not in recovery:
            fail(f"tests/test_recovery.py tidak memuat tes recovery {marker}")

    banned = re.compile(r"lapbeeps|importRace|/api/races/import|\brace_import\b",
                        re.IGNORECASE)
    skip_dirs = {".git", "node_modules", "__pycache__", "vendor", "dist",
                 "dist-electron", "engine", "out", ".venv", "venv"}
    text_suffixes = {".py", ".js", ".mjs", ".html", ".css", ".md", ".txt",
                     ".yml", ".yaml", ".json", ".iss", ".nsh", ".ps1",
                     ".bat", ".spec"}
    scan_files: list[Path] = []
    for rel in ("app", "tests", "tools", "docs", ".github", "installer", "desktop"):
        base = ROOT / rel
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            if any(part in skip_dirs for part in path.relative_to(ROOT).parts):
                continue
            if path.suffix.lower() not in text_suffixes:
                continue
            scan_files.append(path)
    for rel in ("README.md", "VERSI-PAKET.txt", "PANDUAN-BUILD-EXE.md",
                "DEPLOY-UPDATE-WEBSITE.md", "THIRD-PARTY.md", "jalankan.bat",
                "build_exe.bat"):
        path = ROOT / rel
        if path.is_file():
            scan_files.append(path)
    guard = (ROOT / "tools" / "verifikasi_file.py").resolve()
    found = []
    for path in scan_files:
        if path.resolve() == guard:
            continue
        if banned.search(path.read_text(encoding="utf-8", errors="replace")):
            found.append(str(path.relative_to(ROOT)).replace("\\", "/"))
    if found:
        fail("token fitur impor masih ada di: " + ", ".join(sorted(found)))

    # Lisensi & sumber decoder.
    decoder_license = read("decoder/LICENSE")
    for marker in ("Copyright (c) 2026 YurLaps contributors.",
                   "Permission is granted",
                   'THE SOFTWARE IS PROVIDED "AS IS"'):
        if marker not in decoder_license:
            fail(f"decoder/LICENSE tidak memuat penanda lisensi MIT ({marker!r})")
    notices = read("decoder/NOTICES.txt")
    for marker in (
        "YurLapsDecoder.exe", "rtlsdr.dll", "librtlsdr", "GPL-2.0-or-later",
        "libusb-1.0.dll", "LGPL-2.1-or-later", "libzmq.dll", "MPL-2.0",
        "libsodium-26.dll", "ISC", "libgcc_s_seh-1.dll", "libstdc++-6.dll",
        "GCC Runtime Library Exception", "libwinpthread-1.dll",
        "licenses/librtlsdr-source.tar.gz",
        "licenses/libusb-1.0.30-source.tar.gz",
        "licenses/libzmq-4.3.5-source.tar.gz",
    ):
        if marker not in notices:
            fail(f"decoder/NOTICES.txt tidak memuat atribusi {marker!r}")
    for stale in ("librtlsdr.dll", "LGPL-3.0", "riset nama berkas"):
        if stale in notices:
            fail(f"decoder/NOTICES.txt masih memuat teks lama ({stale!r})")

    licenses_dir = ROOT / "decoder" / "licenses"
    license_files = {
        "GCC-RUNTIME-LIBRARY-EXCEPTION.txt": "GCC RUNTIME LIBRARY EXCEPTION",
        "GPL-3.0.txt": "GNU GENERAL PUBLIC LICENSE",
        "SOURCES.md": "librtlsdr-source.tar.gz",
        "librtlsdr-COMMIT.txt": "81c394da3c97542734d16899d8b34c2fb62d76ba",
        "librtlsdr-COPYING.txt": "GNU GENERAL PUBLIC LICENSE",
        "libsodium-LICENSE.txt": "ISC License",
        "libusb-COPYING.txt": "GNU LESSER GENERAL PUBLIC LICENSE",
        "libzmq-LICENSE.txt": "Mozilla Public License Version 2.0",
        "mingw-w64-COPYING.txt": "Zope Public License",
        "winpthreads-COPYING.txt": "Permission is hereby granted",
    }
    for name, marker in license_files.items():
        path = licenses_dir / name
        if not path.is_file():
            fail(f"decoder/licenses/{name} tidak ada")
            continue
        if marker not in path.read_text(encoding="utf-8", errors="replace"):
            fail(f"decoder/licenses/{name} tidak memuat penanda {marker!r}")
    archives = {
        "librtlsdr-source.tar.gz":
            "bd3552b61b917727980a6556a5d5ac23737225f98e87f5b4053fc33278c067d5",
        "libusb-1.0.30-source.tar.gz":
            "2ae28adb0bb9558c86135c4e1c11b320b0805461e207a64a6e520a114094bf07",
        "libzmq-4.3.5-source.tar.gz":
            "6c972d1e6a91a0ecd79c3236f04cf0126f2f4dfbbad407d72b4606a7ba93f9c6",
    }
    for name, expected_hash in archives.items():
        path = licenses_dir / name
        if not path.is_file():
            fail(f"decoder/licenses/{name} tidak ada")
            continue
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected_hash:
            fail(f"SHA-256 decoder/licenses/{name} tidak cocok: {actual}")
    sources_md = (licenses_dir / "SOURCES.md").read_text(
        encoding="utf-8", errors="replace") if (licenses_dir / "SOURCES.md").is_file() else ""
    if "librtlsdr.dll" in sources_md:
        fail("decoder/licenses/SOURCES.md masih memuat nama librtlsdr.dll")

    helper = read("tools/siapkan_lisensi_decoder.py")
    for marker in ("ARCHIVE_SHA256", "REQUIRED_BINARIES", "--verify-only",
                   "--check-source", "rtlsdr.dll", "libsodium-26.dll"):
        if marker not in helper:
            fail(f"tools/siapkan_lisensi_decoder.py tidak memuat {marker!r}")

    workflow = read(".github/workflows/build-windows.yml")
    copy_step = "tools/siapkan_lisensi_decoder.py"
    pyinstaller = "pyinstaller --noconfirm --clean tools/engine.spec"
    verify_step = ("tools/siapkan_lisensi_decoder.py --verify-only "
                   "--vendor desktop/engine/_internal/vendor/decoder")
    if copy_step not in workflow:
        fail("workflow tidak menyalin lisensi decoder lewat tools/siapkan_lisensi_decoder.py")
    if verify_step not in workflow:
        fail("workflow tidak memverifikasi lisensi decoder di bundel mesin")
    if not (0 <= workflow.find(copy_step) < workflow.find(pyinstaller)
            < workflow.find(verify_step)):
        fail("urutan workflow harus salin lisensi decoder -> PyInstaller -> verifikasi lisensi")
    for stale in ("yurlaps-decoder-src.zip", "vendor/decoder/upstream-commit.txt"):
        if stale in workflow:
            fail(f"workflow masih menyebut artifact lama {stale}")

    spec = read("tools/engine.spec")
    for marker in ('(str(PROJECT / "LICENSE"), "licenses")',
                   '(str(PROJECT / "THIRD-PARTY.md"), "licenses")'):
        if marker not in spec:
            fail(f"tools/engine.spec tidak membundel {marker}")

    third = read("THIRD-PARTY.md")
    for marker in ("rtlsdr.dll", "librtlsdr", "GPL-2.0-or-later",
                   "libusb-1.0.dll", "LGPL-2.1-or-later", "libzmq.dll",
                   "MPL-2.0", "libsodium-26.dll", "libgcc_s_seh-1.dll",
                   "libstdc++-6.dll", "libwinpthread-1.dll",
                   "decoder/licenses/SOURCES.md", "siapkan_lisensi_decoder.py"):
        if marker not in third:
            fail(f"THIRD-PARTY.md tidak memuat rincian komponen decoder {marker!r}")
    for stale in ("librtlsdr.dll", "tidak membundel biner pihak lain"):
        if stale in third:
            fail(f"THIRD-PARTY.md masih memuat klaim lama ({stale!r})")
    libzmq_rows = [line for line in third.splitlines()
                   if line.startswith("| **ZeroMQ / libzmq**")]
    if not libzmq_rows or "MPL-2.0" not in libzmq_rows[0]:
        fail("THIRD-PARTY.md: baris libzmq harus menyebut MPL-2.0")

    # ---- v2.0.0: Pengaturan global empat tab -------------------------------
    webapp_py = read("app/webapp.py")
    desktop_main = read("desktop/src/main/index.js")
    html = read("app/static/quickrace.html")
    if html.count('data-settings-tab="') != 4:
        fail("quickrace.html: harus ada tepat 4 tab Pengaturan (umum/overlay/suara/aplikasi)")
    for tab in ("umum", "overlay", "suara", "aplikasi"):
        if f'data-settings-tab="{tab}"' not in html:
            fail(f"quickrace.html: tab Pengaturan {tab} tidak ada")
    for ident in ("view-settings", "uiLanguage", "liveOpen", "liveFullscreen",
                  "ovPreviewCanvas", "ovForm", "ovSave", "btnUpdates"):
        if f'id="{ident}"' not in html:
            fail(f"quickrace.html: elemen v2 {ident} tidak ada")
    for stale_id in ('id="view-sound"', 'data-view="sound"'):
        if stale_id in html:
            fail(f"quickrace.html: masih memuat penanda Suara mandiri lama ({stale_id})")
    if "/static/overlay-canvas.js" not in html or "/static/overlay-client.js" not in html:
        fail("quickrace.html: overlay-canvas.js + overlay-client.js harus dimuat")
    if not (0 <= html.find("/static/overlay-canvas.js") < html.find("/static/quickrace.js")
            < html.find("/static/overlay-client.js")):
        fail("quickrace.html: urutan skrip overlay-canvas -> quickrace -> overlay-client salah")
    if "Simpan overlay" in html:
        fail("quickrace.html: label Simpan overlay harus dibuat oleh overlay-client.js, bukan literal di halaman")

    # ---- v2.0.0: skema 22 + timeline + pembersihan file --------------------
    club = read("app/club.py")
    if "SCHEMA_VERSION = 22" not in club:
        fail("app/club.py: SCHEMA_VERSION harus 22")
    for marker in ("CREATE TABLE IF NOT EXISTS overlay_timeline",
                   "CREATE TABLE IF NOT EXISTS overlay_video",
                   "DELETE FROM overlay_timeline",
                   "DELETE FROM overlay_video"):
        if marker not in club:
            fail(f"app/club.py belum memuat kontrak timeline/overlay ({marker})")

    # ---- v2.0.0: aksi Simpan overlay hanya di lokasi yang ditentukan ------
    if html.count("data-overlay-action") != 2:
        fail("quickrace.html: harus tepat 2 wadah overlay (Quick Race + modal detail)")
    qr_js = read("app/static/quickrace.js")
    if qr_js.count("data-overlay-action") != 1:
        fail("quickrace.js: hanya tab Timing Event tersimpan yang boleh membuat wadah overlay")
    if 'data-scope="event_stage"' not in qr_js:
        fail("quickrace.js: wadah overlay tab Timing Event harus memakai data-scope event_stage")
    for ident in ("qrOverlayAction", "sesiOverlayAction"):
        if f'id="{ident}"' not in html:
            fail(f"quickrace.html: wadah overlay {ident} tidak ada")

    # ---- v2.0.0: kontrak overlay MP4 (H.264/AAC, 1920x1080, 30 fps, #00b140)
    overlay_py = read("app/overlay.py")
    for marker in ('"#00b140"', "WIDTH = 1920", "HEIGHT = 1080", "FPS = 30",
                   '"container": "mp4"', '"video": "h264"', '"audio": "aac"',
                   '"-movflags", "+faststart"', '"-c:v", "copy"',
                   '"libx264"', '"broadcast"', '"minimal"', '"motorsport"'):
        if marker not in overlay_py:
            fail(f"app/overlay.py belum memuat spesifikasi overlay MP4 ({marker})")
    canvas_js = read("app/static/overlay-canvas.js")
    if "#00b140" not in canvas_js or "1920" not in canvas_js or "1080" not in canvas_js:
        fail("overlay-canvas.js harus memakai latar kroma #00b140 dan kanvas 1920x1080")
    render_js = read("app/static/overlay-render.js")
    for marker in ("VideoEncoder", "/api/overlay/job/", "overlayDone"):
        if marker not in render_js:
            fail(f"app/static/overlay-render.js belum memuat pipeline render ({marker})")

    # ---- v2.0.0: Layar Live + timeline + EventBus live ---------------------
    live_py = read("app/live.py")
    if "def live_payload" not in live_py:
        fail("app/live.py: live_payload tidak ada")
    timeline_py = read("app/timeline.py")
    for marker in ("class TimelineRecorder", "def timeline_summary"):
        if marker not in timeline_py:
            fail(f"app/timeline.py belum memuat {marker}")
    tts_py = read("app/overlay_tts.py")
    for marker in ("def build_tts_cues", "def build_audio_track", "def time_words"):
        if marker not in tts_py:
            fail(f"app/overlay_tts.py belum memuat {marker}")
    for marker in ("self.live_bus = EventBus()", "def _publish_race_event",
                   '"/api/live/state"', '"/api/overlay/config"',
                   "/api/overlay/job/", "TimelineRecorder", "live_q = ctx.live_bus.subscribe()"):
        if marker not in webapp_py:
            fail(f"app/webapp.py belum memuat jalur v2 ({marker})")
    live_js = read("app/static/live.js")
    for marker in ("EventSource", "live_state", "overlay_config"):
        if marker not in live_js:
            fail(f"app/static/live.js belum memuat Layar Live SSE ({marker})")

    # ---- v2.0.0: jembatan Electron Layar Live + worker overlay ------------
    for marker in ("live-display.json", "yurlaps:live-displays",
                   "yurlaps:live-status", "yurlaps:live-get-display",
                   "yurlaps:live-set-display", "yurlaps:live-open",
                   "yurlaps:live-close", "yurlaps:overlay-render",
                   "yurlaps:overlay-done", "yurlaps:displays-changed"):
        if marker not in desktop_main:
            fail(f"desktop main belum memuat IPC Layar Live/overlay ({marker})")
    preload = read("desktop/src/preload/index.js")
    for marker in ("liveDisplays", "liveStatus", "getLiveDisplay", "setLiveDisplay",
                   "openLive", "closeLive", "onLiveStatus", "onDisplaysChanged",
                   "overlayRender", "overlayDone"):
        if marker not in preload:
            fail(f"desktop preload belum memuat jembatan Layar Live/overlay ({marker})")

    # ---- v2.0.0: FFmpeg GPL diunduh setelah PyInstaller, sebelum Electron --
    fetch_py = read("tools/fetch_ffmpeg.py")
    for marker in ("https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/",
                   "ffmpeg-master-latest-win64-gpl.zip",
                   "DEFAULT_DEST", "LICENSE.txt", "SOURCE.txt", "verify_bundle",
                   "extract_ffmpeg", "--archive", "--force", "--verify-only"):
        if marker not in fetch_py:
            fail(f"tools/fetch_ffmpeg.py belum memuat {marker!r}")
    fetch_pos = workflow.find("python tools/fetch_ffmpeg.py")
    if not (0 <= workflow.find(pyinstaller) < fetch_pos < workflow.find("run: npm run dist")):
        fail("urutan workflow harus PyInstaller -> tools/fetch_ffmpeg.py -> npm run dist")
    for marker in ("desktop\\engine\\ffmpeg\\ffmpeg.exe",
                   "dist-electron\\win-unpacked\\resources\\engine\\ffmpeg",
                   "libx264", "-hide_banner -version", "ffmpeg version"):
        if marker not in workflow:
            fail(f"workflow belum memverifikasi bundel FFmpeg ({marker!r})")
    for script in ("live.js", "overlay-canvas.js", "overlay-client.js",
                   "overlay-render.js"):
        if f"node --check app/static/{script}" not in workflow:
            fail(f"workflow belum memeriksa sintaks {script}")
    if "node --check desktop/src/preload/index.js" not in workflow:
        fail("workflow belum memeriksa sintaks preload/index.js")
    for marker in ('"app.overlay"', '"app.overlay_tts"', '"app.timeline"',
                   '"app.live"'):
        if marker not in spec:
            fail(f"tools/engine.spec belum memasukkan hidden import {marker}")
    for marker in ("FFmpeg", "BtbN/FFmpeg-Builds", "GPL-3.0-or-later",
                   "ffmpeg.exe", "LICENSE.txt", "SOURCE.txt", "fetch_ffmpeg.py"):
        if marker not in third:
            fail(f"THIRD-PARTY.md belum memuat pemberitahuan FFmpeg ({marker})")
    bat = read("build_exe.bat")
    if not (0 <= bat.find("tools\\engine.spec") < bat.find("tools\\fetch_ffmpeg.py")
            < bat.find("npm run dist")):
        fail("build_exe.bat harus menjalankan fetch_ffmpeg.py setelah PyInstaller dan sebelum npm run dist")

    # ---- v2.0.0: berkas JS baru tetap offline (tanpa URL internet) --------
    for rel in ("app/static/live.js", "app/static/overlay-canvas.js",
                "app/static/overlay-client.js", "app/static/overlay-render.js"):
        if re.search(r"https?://", read(rel)):
            fail(f"{rel} memanggil alamat internet (aplikasi harus tetap lokal)")

    if ok:
        print("  ok       fitur rilis 2.0.1: Layar Live, Pengaturan 4 tab, overlay MP4 + FFmpeg GPL, skema 22; kontrak v2.0.0 dipertahankan")
    return ok


def main() -> int:
    print("Verifikasi versi & kelengkapan file\n" + "-" * 56)
    ok = check_required()
    ok = check_imports() and ok
    ok = check_workflow_quotes() and ok
    ok = check_package_marker() and ok
    ok = check_versions() and ok
    ok = check_update_url() and ok
    ok = check_workflow_tools() and ok
    ok = check_no_external_imports() and ok
    ok = check_decoder_workflow() and ok
    ok = check_single_workflow() and ok
    ok = check_data_update_rules() and ok
    ok = check_app_offline() and ok
    ok = check_event_contract() and ok
    ok = check_v103_features() and ok
    ok = check_v105_features() and ok
    ok = check_v200_features() and ok
    ok = check_v201_features() and ok
    ok = check_gitignore() and ok
    ok = check_installer() and ok
    ok = check_nsis_hooks() and ok
    ok = check_installer_names() and ok
    ok = check_workflow_order() and ok
    for rel, marker, desc in CHECKS:
        p = ROOT / rel
        if not p.is_file():
            print(f"  HILANG  {rel:38s} {desc}")
            ok = False
            continue
        if marker is None:
            print(f"  ok      {rel:38s} {desc} [{fingerprint(p)}]")
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        if marker in text:
            print(f"  ok      {rel:38s} {desc} [{fingerprint(p)}]")
        else:
            print(f"  LAMA    {rel:38s} {desc}")
            ok = False

    iss = ROOT / "installer/stintlab.iss"
    if iss.is_file() and not installer_no_dist_check(
            iss.read_text(encoding="utf-8", errors="replace")):
        print(f"  BUG     {'installer/stintlab.iss':38s} [Code] memeriksa folder dist "
              f"(installer akan gagal di komputer pengguna)")
        ok = False
    if iss.is_file() and not icon_guarded(iss.read_text(encoding="utf-8", errors="replace")):
        print(f"  LAMA    {'installer/stintlab.iss':38s} SetupIconFile tanpa penjaga #if")
        ok = False

    for rel, marker, desc in STALE:
        p = ROOT / rel
        if p.is_file() and marker in p.read_text(encoding="utf-8", errors="replace"):
            print(f"  LAMA    {rel:38s} {desc}")
            ok = False

    try:
        from app.config import APP_VERSION
        print(f"\n  Versi aplikasi di kode: {APP_VERSION}")
    except Exception:
        pass

    if not ok:
        print("\n" + "=" * 52)
        print("ADA FILE YANG HILANG / MASIH VERSI LAMA.")
        print("Perbaiki file yang ditandai HILANG / PATAH / LAMA di atas,")
        print("lalu commit & push lagi.")
        print("=" * 52)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
