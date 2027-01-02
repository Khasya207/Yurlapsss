"""UI language: Indonesian source strings with an optional English layer."""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.championships import (_ranking_criteria, _snapshot_rules,
                              normalize_rules, publish_championship_class,
                              refresh_published_standings)
from app.club import ClubStore
from app.config import Config
from app.engine import Engine
from app.events import (build_stages, default_format, default_formats,
                        event_regulations, event_summary, format_summary,
                        normalize_event)
from app.i18n import dictionary, normalize_language, translate, translate_all
from app.webapp import AppContext, EventBus, make_handler

ROOT = Path(__file__).resolve().parents[1]


def seed_championship_fixture(store, *, championship_id="champ-1",
                              event_id="event-1"):
    """Store a published final Event linked to a Championship."""
    store.set_club(club_id="club-1", name="Club")
    store.save_track({"id": "track-1", "name": "Test Track",
                      "active": True, "loop_width_m": 0.3,
                      "min_lap_ms": 1500})
    store.save_championship({
        "id": championship_id, "name": "Series",
        "classes": [{"id": "c1", "name": "1/10 Buggy"}],
        "rules": {"default": {"points_mode": "event_position",
                              "points_table": [10, 8, 6]}},
    })
    fmt = default_format("3q3f")
    final = fmt["phases"][1]
    final["sessions"] = 1
    final["drop"] = {"worst": 0}
    final["groups"]["min"] = 1
    fmt["phases"] = [final]
    doc = {
        "id": event_id, "club_id": "club-1", "name": "Club Race",
        "date": "2026-12-08", "status": "completed",
        "championship_id": championship_id,
        "track": {"local_id": "track-1", "name": "Test Track",
                  "location": {"country_code": "ID", "city": "Bandung"}},
        "classes": [{"id": "c1", "name": "1/10 Buggy"}],
        "entries": [
            {"id": "entry-a", "class_id": "c1", "member_id": "member-a",
             "account_id": "acc-a", "name": "Alpha", "transponder": "11",
             "status": "checked_in"},
            {"id": "entry-b", "class_id": "c1", "member_id": "member-b",
             "account_id": "acc-b", "name": "Beta", "transponder": "22",
             "status": "checked_in"},
        ],
        "format": fmt, "published_at": 100.0, "results_state": "final",
    }
    doc["stages"] = build_stages(doc)
    saved = store.save_event(doc)
    stage = next(item for item in saved["stages"]
                 if item["kind"] == "final")
    store.save_event_stage_result(event_id, stage["id"], "c1", [
        {"entry_id": "entry-a", "position": 1, "status": "FIN",
         "best_ms": 10000, "total_ms": 50000, "laps": 5},
        {"entry_id": "entry-b", "position": 2, "status": "FIN",
         "best_ms": 11000, "total_ms": 52000, "laps": 5},
    ])
    return saved


class TranslationTests(unittest.TestCase):
    def test_language_normalization(self):
        self.assertEqual(normalize_language("en"), "en")
        self.assertEqual(normalize_language("EN-us"), "en")
        self.assertEqual(normalize_language("id"), "id")
        self.assertEqual(normalize_language("fr"), "id")
        self.assertEqual(normalize_language(None), "id")

    def test_exact_translation_preserves_whitespace_and_data(self):
        self.assertEqual(translate("Simpan sesi", "en"), "Save session")
        self.assertEqual(translate("  Simpan sesi  ", "en"),
                         "  Save session  ")
        self.assertEqual(translate("Budi", "en"), "Budi")
        self.assertEqual(translate("Simpan sesi", "id"), "Simpan sesi")
        self.assertEqual(translate("Simpan sesi"), "Simpan sesi")
        self.assertEqual(translate(None, "en"), None)

    def test_patterns_and_fallback(self):
        self.assertEqual(translate("12 putaran", "en"), "12 laps")
        self.assertEqual(translate("4 pembalap", "en"), "4 drivers")
        self.assertEqual(translate("Best sesi 1:02.334", "en"),
                         "Session best 1:02.334")
        self.assertEqual(translate("Tinjau berikutnya (3)", "en"),
                         "Review next (3)")
        self.assertEqual(translate("Tersimpan & terkunci: Final #2", "en"),
                         "Saved & locked: Final #2")
        self.assertEqual(translate("Pecah → 0:10.000 estimasi + 0:05.000 nyata",
                                   "en"),
                         "Split → 0:10.000 estimated + 0:05.000 real")
        self.assertEqual(translate("Hasil final & terkunci", "en"),
                         "Final result & locked")
        self.assertEqual(translate("beep_on_lap harus true/false", "en"),
                         "beep_on_lap must be true/false")
        self.assertEqual(translate("Belum diterjemahkan", "en"),
                         "Belum diterjemahkan")
        self.assertEqual(translate_all(["12 putaran", "Budi"], "en"),
                         ["12 laps", "Budi"])

    def test_recursive_composite_patterns_preserve_raw_names(self):
        cases = {
            "Kualifikasi 1, Kualifikasi 2, Final A dan 3 sesi lain":
                "Qualifying 1, Qualifying 2, Final A and 3 more sessions",
            "Kelas 2: Jumlah final maksimal 26":
                "Class 2: Maximum number of finals is 26",
            "Kelas 2: Minimum driver tidak boleh lebih besar dari maksimum":
                "Class 2: Minimum drivers cannot be greater than maximum",
            "Kelas 2: Nama Event maksimal 120 karakter":
                "Class 2: Event name must be at most 120 characters",
            "Grup A maksimal 4 peserta": "Group A allows at most 4 entrants",
            "Jumlah final maksimal 26": "Maximum number of finals is 26",
            "Budi: stint #1 ditutup (sesi baru) · 10 lap":
                "Budi: stint #1 closed (new session) · 10 laps",
            "Budi: stint #1 ditutup (sesi baru)":
                "Budi: stint #1 closed (new session)",
            "Kualifikasi 1 · Final · 5 peserta · 2 bumper · menunggu final A":
                "Qualifying 1 · Final · 5 entrants · 2 bumpers · "
                "waiting for final A",
            "Kelas 2: Budi, Sari": "Class 2: Budi, Sari",
            "Kelas 2: Final A, Final B dan 2 sesi lain":
                "Class 2: Final A, Final B and 2 more sessions",
            "Poin posisi 10 di luar batas yang diizinkan":
                "Position 10 points is outside the allowed range",
            "ui_language tidak valid": "ui_language is invalid",
            "Kelas 2: ui_language tidak valid":
                "Class 2: ui_language is invalid",
            "Tidak ikut ronde = poin ronde terlewat: 4.0":
                "Missed round = 4.0 points",
            "1/10 Buggy: 1 peserta belum check-in (Beta)":
                "1/10 Buggy: 1 entrant has not checked in (Beta)",
            "1/10 Buggy: 1 pendaftar online menunggu approve (Beta)":
                "1/10 Buggy: 1 online registration waiting for approval (Beta)",
            "1/10 Buggy: 1 peserta belum punya transponder":
                "1/10 Buggy: 1 entrant has no transponder",
            "1 pendaftar online bentrok transponder; selesaikan di tab "
            "Peserta":
                "1 online registration has a conflicting transponder; "
                "resolve it in the Entrants tab",
        }
        for source, expected in cases.items():
            self.assertEqual(translate(source, "en"), expected, source)
            self.assertEqual(translate(source, "id"), source, source)

    def test_supertonic_and_shared_sound_messages_translate(self):
        cases = {
            "Status Supertonic tidak tersedia":
                "Supertonic status is unavailable",
            "Supertonic belum siap": "Supertonic is not ready yet",
            "Supertonic siap dipakai": "Supertonic is ready to use",
            "Supertonic siap": "Supertonic ready",
            "Supertonic siap · 1 suara": "Supertonic ready · 1 voice",
            "Supertonic siap · 2 suara": "Supertonic ready · 2 voices",
            "Supertonic siap · 4 suara": "Supertonic ready · 4 voices",
            "Belum ada suara Supertonic": "No Supertonic voices yet",
            "Suara Supertonic": "Supertonic voice",
            "Bahasa TTS hanya mendukung bahasa Indonesia (id-ID) dan "
            "Inggris (en-US)":
                "TTS language only supports Indonesian (id-ID) and "
                "English (en-US)",
            "Suara Supertonic tidak ditemukan": "Supertonic voice not found",
            "Supertonic tidak menghasilkan audio WAV yang valid":
                "Supertonic did not produce valid WAV audio",
            "Mesin Supertonic belum terpasang":
                "The Supertonic engine is not installed yet",
            "Model Supertonic belum tersedia":
                "Supertonic model is not available yet",
            "File suara Supertonic belum tersedia":
                "Supertonic voice file is not available yet",
            "Supertonic gagal": "Supertonic failed",
            "Supertonic gagal dimuat": "Supertonic failed to load",
            "Supertonic gagal membuat suara":
                "Supertonic failed to generate speech",
            "Supertonic audio kosong": "Supertonic audio is empty",
            "Supertonic gagal dimuat: boom": "Supertonic failed to load: boom",
            "Supertonic gagal membuat suara: boom":
                "Supertonic failed to generate speech: boom",
            "Gagal: Supertonic gagal dimuat: boom":
                "Failed: Supertonic failed to load: boom",
            "Gagal: Mesin Supertonic belum terpasang":
                "Failed: The Supertonic engine is not installed yet",
            "TTS mendukung bahasa Indonesia (id-ID) dan Inggris (en-US) "
            "untuk semua pengumuman. Bahasa antarmuka dan pengaturan suara "
            "tetap terpisah.":
                "TTS supports Indonesian (id-ID) and English (en-US) for "
                "all announcements. The interface language and sound "
                "settings stay separate.",
            "Supertonic 3 TTS lokal": "Local Supertonic 3 TTS",
            "Supertonic 3 adalah mesin TTS lokal dan offline untuk bahasa "
            "Indonesia dan Inggris. Tidak ada teks atau suara yang dikirim "
            "ke internet. Pengumuman mengikuti bahasa TTS yang dipilih.":
                "Supertonic 3 is a local, offline TTS engine for Indonesian "
                "and English. No text or voice data is sent to the internet. "
                "Announcements follow the selected TTS language.",
            "Memuat status Supertonic…": "Loading Supertonic status…",
            "Indonesia (id-ID)": "Indonesian (id-ID)",
            "English (en-US)": "English (en-US)",
            "Wanita 1": "Female 1",
            "Wanita 2": "Female 2",
            "Pria 1": "Male 1",
            "Pria 2": "Male 2",
            "Kalimat uji sesuai bahasa TTS lewat Supertonic atau cadangan "
            "browser.":
                "Test sentence in the TTS language through Supertonic or "
                "the browser fallback.",
            "Katalog suara bawaan: 4 suara Supertonic 3 (F1–F2 wanita, "
            "M1–M2 pria). Pengujian TTS ada di kartu Bahasa & Audio di atas.":
                "Built-in voice catalog: 4 Supertonic 3 voices (F1–F2 "
                "female, M1–M2 male). TTS tests are in the Language & Audio "
                "card above.",
            "Teks TTS kosong": "TTS text is empty",
            "Teks TTS terlalu panjang": "TTS text is too long",
            "Tes": "Test",
            "Horn MP3 kustom tersimpan": "Custom horn MP3 saved",
            "Layanan lokal tidak tersedia": "Local service is unavailable",
            "Gagal: Layanan lokal tidak tersedia":
                "Failed: Local service is unavailable",
            "Unggah gagal (500)": "Upload failed (500)",
            "Gagal memutar tes voice": "Failed to play voice test",
            "Tes suara YurLaps": "YurLaps sound test",
            "Waktu latihan habis": "Practice time is up",
            "Nilai pengaturan tidak valid": "Invalid settings value",
        }
        for source, expected in cases.items():
            self.assertEqual(translate(source, "en"), expected, source)

    def test_v201_tts_bank_and_decoder_gain_messages_translate(self):
        cases = {
            "Empat suara bawaan Supertonic 3 (F1–F2 wanita, M1–M2 pria), "
            "masing-masing mendukung bahasa Indonesia dan Inggris. Pilihan "
            "suara tidak bergantung pada bahasa dan disimpan otomatis.":
                "Four built-in Supertonic 3 voices (F1–F2 female, M1–M2 "
                "male), each supporting Indonesian and English. The voice "
                "choice is independent of the language and is saved "
                "automatically.",
            "Rentang 0.7–1.0. Bank suara dirender pada kecepatan normal; "
            "kecepatan bicara diterapkan saat pemutaran dengan nada suara "
            "tetap terjaga. Kecepatan di atas 1.0 membuat pelafalan "
            "Supertonic kurang jelas.":
                "Range 0.7–1.0. The voice bank is rendered at normal speed; "
                "speech rate is applied during playback while pitch is "
                "preserved. Rates above 1.0 make Supertonic pronunciation "
                "less clear.",
            "Kalimat pengumuman tetap, kata bilangan, dan angka countdown "
            "dirender sekali ke bank suara lalu dipakai ulang; hanya nama "
            "pembalap yang disintesis saat pertama dipakai dan disimpan di "
            "cache. Saat aplikasi dimulai, bank untuk bahasa dan suara "
            "terpilih disiapkan di latar belakang tanpa memblokir jalannya "
            "race.":
                "Fixed announcement phrases, number words, and countdown "
                "numbers are rendered once into the voice bank and reused; "
                "only driver names are synthesized on first use and stored "
                "in the cache. When the app starts, the bank for the "
                "selected language and voice is prepared in the background "
                "without blocking the race.",
            "Jika runtime Supertonic lokal belum terpasang atau gagal, "
            "aplikasi memakai suara browser dengan bahasa yang persis sama "
            "sebagai cadangan terakhir. Jika tidak ada suara browser dengan "
            "bahasa tersebut, pengumuman dilewati tanpa memakai suara "
            "beraksen lain. Katalog suara bawaan: F1–F2 wanita dan M1–M2 "
            "pria.":
                "If the local Supertonic runtime is not installed or fails, "
                "the app uses a browser voice in exactly the same language "
                "as the last resort. If no browser voice in that language "
                "exists, the announcement is skipped without using a voice "
                "with another accent. Built-in voice catalog: F1–F2 female "
                "and M1–M2 male.",
            "Supertonic siap · 4 suara · bank siap":
                "Supertonic ready · 4 voices · bank ready",
            "Supertonic siap · 4 suara · bank 12/54":
                "Supertonic ready · 4 voices · bank 12/54",
            "Supertonic siap · 4 suara · bank belum siap":
                "Supertonic ready · 4 voices · bank not ready",
            "Bagian TTS tidak valid": "Bagian TTS is invalid",
            "Jenis klip bank TTS tidak valid":
                "Jenis klip bank TTS is invalid",
            "Kunci klip bank TTS tidak valid":
                "Kunci klip bank TTS is invalid",
            "Gain penerima": "Receiver gain",
            "Gain tuner": "Tuner gain",
            "dibaca dari pengaturan": "read from settings",
            "Sesi sedang berjalan — gain tidak diubah. Selesaikan sesi dulu.":
                "A session is running — gain was not changed. Finish the "
                "session first.",
            "tidak diubah saat sesi berjalan":
                "cannot be changed while the session is running",
            "Ubah gain ke 37.5 dB? YurLaps Decoder akan dijalankan ulang "
            "dengan gain baru. Sebaiknya lakukan saat tidak ada pembalap di "
            "lintasan.":
                "Change gain to 37.5 dB? YurLaps Decoder will restart with "
                "the new gain. It is best to do this when there are no "
                "drivers on the track.",
            "Ubah gain decoder?": "Change decoder gain?",
            "Ubah gain": "Change gain",
            "disimpan · decoder dijalankan ulang":
                "saved · decoder restarted",
            "disimpan · decoder tidak sedang dikelola YurLaps":
                "saved · decoder is not managed by YurLaps",
            "gagal disimpan": "failed to save",
            "Selesaikan sesi sebelum mengubah gain atau restart decoder.":
                "Finish the session before changing gain or restarting the "
                "decoder.",
            "Gain harus berupa angka (0–49 dB).":
                "Gain must be a number (0–49 dB).",
            "Gain harus 0–49 dB.": "Gain must be between 0 and 49 dB.",
            "gain harus berupa angka (0–49 dB)":
                "gain must be a number (0–49 dB)",
            "Gain disimpan (supervisor decoder tidak aktif).":
                "Gain saved (the decoder supervisor is not active).",
            "Menjadwalkan pemanasan TTS di latar belakang":
                "Scheduling TTS warmup in the background",
            "Pemanasan TTS gagal dimulai: boom":
                "TTS warmup failed to start: boom",
        }
        for source, expected in cases.items():
            self.assertEqual(translate(source, "en"), expected, source)
        self.assertEqual(
            translate("Gain decoder dikunci pada 49 dB dan tidak dapat "
                      "diubah.", "en"),
            "Gain decoder dikunci pada 49 dB dan tidak dapat diubah.")

    def test_decoder_plain_language_messages_translate(self):
        cases = {
            "Decoder siap dipakai": "Decoder is ready to use",
            "Decoder siap menerima data passing.":
                "Decoder is ready to receive passing data.",
            "Driver decoder belum terpasang":
                "Decoder driver is not installed yet",
            "Driver decoder belum terpasang. Pasang driver agar YurLaps "
            "Decoder dapat dipakai.":
                "Decoder driver is not installed yet. Install the driver so "
                "YurLaps Decoder can be used.",
            "Decoder belum terhubung": "Decoder not connected",
            "Decoder belum terhubung. Hubungkan YurLaps Decoder ke port USB "
            "lalu periksa ulang.":
                "Decoder is not connected yet. Connect YurLaps Decoder to a "
                "USB port and check again.",
            "Status decoder belum dapat dipastikan":
                "Decoder status cannot be determined yet",
            "Periksa sambungan YurLaps Decoder lalu coba lagi.":
                "Check the YurLaps Decoder connection and try again.",
            "Memeriksa decoder…": "Checking decoder…",
            "Memeriksa sambungan YurLaps Decoder…":
                "Checking the YurLaps Decoder connection…",
            "Perangkat decoder": "Decoder device",
            "Kekuatan sinyal": "Signal strength",
            "Noise decoder": "Decoder noise",
            "Realtime dari status decoder": "Realtime from decoder status",
            "Realtime dari status decoder · DC 0.05 · jitter 1.2 ms":
                "Realtime from decoder status · DC 0.05 · jitter 1.2 ms",
            "Menunggu status decoder": "Waiting for decoder status",
            "Decoder dikelola otomatis oleh YurLaps.":
                "The decoder is managed automatically by YurLaps.",
            "Decoder berhasil terhubung ke YurLaps Decoder. Kalau lap masih "
            "belum terbaca, periksa loop dan antena.":
                "Decoder connected to YurLaps Decoder successfully. If laps "
                "are still not read, check the loop and antenna.",
            "Terdeteksi, belum aktif": "Detected, not active",
            "Aktif otomatis saat tersambung":
                "Activates automatically when connected",
            "Aktifkan decoder": "Activate decoder",
            "Nonaktifkan": "Deactivate",
            "ID belum terbaca": "ID not read yet",
            "Belum dipilih": "Not selected",
            "Menerima data passing (5 terbaca)":
                "Receiving passing data (5 read)",
            "Menerima data passing (0 terbaca)":
                "Receiving passing data (0 read)",
            "Decoder aktif, menunggu passing.":
                "Decoder active, waiting for a passing.",
            "Decoder belum berjalan. Periksa perangkat dan sambungan USB.":
                "Decoder is not running yet. Check the device and USB "
                "connection.",
        }
        for source, expected in cases.items():
            self.assertEqual(translate(source, "en"), expected, source)

    def test_driver_install_messages_translate(self):
        cases = {
            "Gagal menjalankan pemasang driver. Pastikan folder aplikasi "
            "lengkap, lalu pasang ulang YurLaps bila masalah berlanjut.":
                "Failed to run the driver installer. Make sure the app folder "
                "is complete, then reinstall YurLaps if the problem continues.",
            "Pemasangan driver dibatalkan sebelum selesai. Setujui dialog izin "
            "administrator (UAC) dan konfirmasi pemasangan Windows, lalu coba lagi.":
                "Driver installation was cancelled before it finished. Approve "
                "the administrator permission dialog (UAC) and confirm the "
                "Windows installation, then try again.",
            "Pemasangan driver memerlukan izin administrator (UAC), tetapi "
            "Windows belum menjalankannya dengan hak administrator. Setujui "
            "dialog UAC, lalu coba lagi.":
                "Driver installation requires administrator permission (UAC), "
                "but Windows did not run it with administrator rights yet. "
                "Approve the UAC dialog, then try again.",
            "Pemasangan driver gagal karena Windows menolak akses ke folder "
            "kerja driver. Periksa izin folder sementara atau antivirus, lalu coba lagi.":
                "Driver installation failed because Windows denied access to "
                "the driver working folder. Check temporary folder permissions "
                "or antivirus, then try again.",
            "File katalog driver (usb_device.cat) tidak ditemukan. Pastikan "
            "pemasangan berjalan dengan izin administrator (UAC), lalu coba lagi.":
                "The driver catalog file (usb_device.cat) was not found. Make "
                "sure installation runs with administrator permission (UAC), "
                "then try again.",
            "Katalog driver (usb_device.cat) tidak ditemukan atau tidak valid, "
            "sehingga Windows tidak dapat memverifikasi driver. Setujui dialog "
            "izin administrator (UAC) saat pemasangan, lalu coba lagi.":
                "The driver catalog (usb_device.cat) is missing or invalid, so "
                "Windows cannot verify the driver. Approve the administrator "
                "permission dialog (UAC) during installation, then try again.",
            "Windows menolak katalog driver (usb_device.cat) yang sudah dibuat. "
            "Katalog mungkin belum dipercaya atau kebijakan driver sistem "
            "membatasi pemasangan. Periksa log pemasangan, lalu coba lagi.":
                "Windows rejected the driver catalog (usb_device.cat) that was "
                "created. The catalog may not be trusted yet or the system "
                "driver policy restricts installation. Check the installation "
                "log, then try again.",
            "File konfigurasi driver (INF) tidak valid untuk Windows ini. Pasang "
            "ulang YurLaps agar paket driver bawaan lengkap, lalu coba lagi.":
                "The driver configuration file (INF) is not valid for this "
                "Windows. Reinstall YurLaps so the bundled driver package is "
                "complete, then try again.",
            "Pemasangan driver gagal karena proses lain sedang memakai perangkat "
            "atau pemasang Windows. Tutup aplikasi SDR lain, tunggu sebentar, lalu coba lagi.":
                "Driver installation failed because another process is using "
                "the device or the Windows installer. Close other SDR apps, "
                "wait a moment, then try again.",
            "YurLaps Decoder tidak ditemukan saat pemasangan. Pastikan decoder "
            "terhubung ke port USB, lalu coba lagi.":
                "YurLaps Decoder was not found during installation. Make sure "
                "the decoder is connected to a USB port, then try again.",
            "Masih ada pemasangan driver lain yang belum selesai. Tunggu hingga "
            "selesai, tutup aplikasi SDR lain, lalu coba lagi.":
                "Another driver installation is still in progress. Wait for it "
                "to finish, close other SDR apps, then try again.",
            "Driver yang sama atau versi lebih baru sudah ada di Windows. Lepas "
            "lalu hubungkan kembali YurLaps Decoder, lalu tekan Periksa ulang.":
                "The same or a newer driver already exists in Windows. Unplug "
                "and reconnect YurLaps Decoder, then press Check again.",
            "Pemasang driver 32-bit tidak dapat dipakai di Windows 64-bit. "
            "Pasang ulang YurLaps versi 64-bit.":
                "The 32-bit driver installer cannot be used on 64-bit Windows. "
                "Reinstall the 64-bit version of YurLaps.",
            "Terjadi kesalahan baca/tulis saat memasang driver. Pastikan ruang "
            "disk cukup dan folder sementara dapat ditulis, lalu coba lagi.":
                "A read/write error occurred while installing the driver. Make "
                "sure there is enough disk space and the temporary folder is "
                "writable, then try again.",
            "Argumen pemasangan driver tidak valid. Pasang ulang YurLaps agar "
            "alat driver bawaan lengkap, lalu coba lagi.":
                "The driver installation arguments are invalid. Reinstall "
                "YurLaps so the bundled driver tool is complete, then try again.",
            "File pendukung driver tidak ditemukan. Pasang ulang YurLaps agar "
            "paket driver bawaan lengkap, lalu coba lagi.":
                "A driver support file was not found. Reinstall YurLaps so the "
                "bundled driver package is complete, then try again.",
            "Pemasangan driver gagal (kode -99). Tutup aplikasi SDR lain, "
            "pastikan decoder terhubung, lalu coba lagi.":
                "Driver installation failed (code -99). Close other SDR apps, "
                "make sure the decoder is connected, then try again.",
            "Pemasangan driver gagal (kode 42). Tutup aplikasi SDR lain, "
            "pastikan decoder terhubung, lalu coba lagi.":
                "Driver installation failed (code 42). Close other SDR apps, "
                "make sure the decoder is connected, then try again.",
        }
        for source, expected in cases.items():
            self.assertEqual(translate(source, "en"), expected, source)
            self.assertEqual(translate(source, "id"), source, source)

    def test_event_sesi_and_lap_drilldown_messages_translate(self):
        cases = {
            "Jadwal sesi": "Session schedule",
            "Belum ada sesi": "No sessions yet",
            "Belum ada sesi.": "No sessions yet.",
            "Tidak ada sesi pada filter ini.": "No sessions in this filter.",
            "3 sesi · 1 tersimpan": "3 sessions · 1 saved",
            "Kelas 1 · Kualifikasi · 8 peserta":
                "Class 1 · Qualifying · 8 entrants",
            "Kelas 1 · Final · 6 peserta · 2 bumper":
                "Class 1 · Final · 6 entrants · 2 bumpers",
            "Kelas 1 · Final · 6 peserta · menunggu final B":
                "Class 1 · Final · 6 entrants · waiting for final B",
            "Kelas 1 · Kualifikasi · 8 peserta · 2 bumper · "
            "menunggu final B":
                "Class 1 · Qualifying · 8 entrants · 2 bumpers · "
                "waiting for final B",
            "Kualifikasi 1 · Kelas 1 · 8 peserta":
                "Qualifying 1 · Class 1 · 8 entrants",
            "Final A · Kelas 1 · 6 peserta":
                "Final A · Class 1 · 6 entrants",
            "Lap tersimpan per driver": "Saved laps per driver",
            "Lihat semua lap tersimpan": "View all saved laps",
            "Semua lap yang tersimpan untuk driver ini.":
                "All laps saved for this driver.",
            "Lap tersimpan · Budi": "Saved laps · Budi",
            "Belum ada lap tersimpan untuk driver ini.":
                "No saved laps for this driver yet.",
            "Lap tersimpan tersedia setelah sesi disimpan":
                "Saved laps are available after the session is saved",
            "Hanya baca. Gunakan Koreksi lap di tab Timing untuk "
            "mengubah hasil tersimpan.":
                "Read-only. Use Lap corrections on the Timing tab to change "
                "saved results.",
            "Driver A · TP 11 · 2 lap · 2 lap dihitung · 1 lap nyata · "
            "1 estimasi · Best 1:23.456":
                "Driver A · TP 11 · 2 laps · 2 laps counted · 1 real lap · "
                "1 estimated · Best 1:23.456",
            "2 lap": "2 laps",
            "2 lap dihitung": "2 laps counted",
            "1 lap nyata": "1 real lap",
            "1 estimasi": "1 estimated",
            "Ya": "Yes",
            "Tidak": "No",
            "Sudah": "Reviewed",
            "Belum": "Not yet",
            "Ditinjau": "Reviewed",
            "Sumber": "Source",
            "Waktu": "Time",
            "Diabaikan": "Ignored",
            "Lihat lap dan statistik": "View laps and statistics",
            "Lihat lap dan statistik Budi":
                "View laps and statistics for Budi",
            "Posisi resmi": "Official position",
            "3 lap berurutan": "3 consecutive laps",
            "5 lap berurutan": "5 consecutive laps",
            "Klik baris driver untuk melihat lap dan statistik.":
                "Click a driver row to view laps and statistics.",
            "Klasifikasi ronde digabung dari semua grup. Klik baris driver "
            "untuk melihat lap dan statistik. Klik judul kolom untuk "
            "mengurutkan tampilan.":
                "Round classification combines all groups. Click a driver row "
                "to view laps and statistics. Click column headers to sort "
                "the view.",
        }
        for source, expected in cases.items():
            self.assertEqual(translate(source, "en"), expected, source)

    def test_event_stage_and_correction_labels_translate(self):
        cases = {
            "Belum siap": "Not ready",
            "Siap": "Ready",
            "Aktif": "Active",
            "Tersimpan": "Saved",
            "Terkunci": "Locked",
            "Publik": "Public",
            "Dibatalkan": "Cancelled",
            "Terdaftar": "Registered",
            "Disetujui": "Approved",
            "Hadir": "Check in",
            "Mundur": "Withdrawn",
            "Ditolak": "Rejected",
            "Arsip · koreksi ditutup": "Archived · corrections closed",
            "Event final · koreksi ditutup":
                "Event final · corrections closed",
            "Bisa dikoreksi sampai sesi berikutnya dimulai":
                "Can be corrected until the next session starts",
            "Terkunci · sesi berikutnya sudah dimulai":
                "Locked · the next session has started",
            "Terkunci · Event sudah final": "Locked · the Event is final",
            "Koreksi lap tersedia sebelum disimpan":
                "Lap correction is available before saving",
            "Siap dijalankan": "Ready to run",
            "Belum ada hasil": "No result yet",
        }
        for source, expected in cases.items():
            self.assertEqual(translate(source, "en"), expected, source)

    def test_championship_sort_chips_and_tie_break_messages_translate(self):
        cases = {
            "Urutan tampilan: Poin menurun. Posisi resmi tidak berubah.":
                "Display order: Points descending. Official positions do not "
                "change.",
            "Urutan tampilan: Poin menaik. Posisi resmi tidak berubah.":
                "Display order: Points ascending. Official positions do not "
                "change.",
            "Poin menurun": "Points descending",
            "Poin menaik": "Points ascending",
            "Urutan resmi": "Official order",
            "Poin ronde": "Round points",
            "Klasemen Poin": "Points Standings",
            "Klasifikasi 1 Hasil Terbaik": "1 Best Result Classification",
            "Panggilan": "Call",
            "Peta": "Heatmap",
            "Klasifikasi": "Classification",
            "Fase": "Phase",
            "2 Championship": "2 Championships",
            "0 Championship": "0 Championships",
            "2 terbit": "2 published",
            "2 draft": "2 drafts",
            "2 Event final": "2 final Events",
            "2 Event tertaut": "2 linked Events",
            "2 kelas di website": "2 classes on the website",
            "1 kelas · 1 kelas terbit · 1 Event final tertaut":
                "1 class · 1 published class · 1 linked final Event",
            "2 kelas · 1 kelas terbit · 2 Event final tertaut":
                "2 classes · 1 published class · 2 linked final Events",
            "2 kelas · 2 kelas terbit": "2 classes · 2 published classes",
            "1 dari 2 kelas terbit": "1 of 2 classes published",
            "Series · Perubahan belum disimpan": "Series · Unsaved changes",
            "Tabel kustom · 10 posisi": "Custom table · 10 positions",
            "Tabel kustom (poin kecil menang): 10, 8, 6":
                "Custom table (lower points win): 10, 8, 6",
            "Rata3": "Avg3",
            "Rata5": "Avg5",
            "Urutan ronde memakai rata-rata 3 lap terbaik.":
                "Round order uses average of the best 3 laps.",
            "Urutan ronde memakai rata-rata 5 lap terbaik.":
                "Round order uses average of the best 5 laps.",
            "Urutan ronde memakai 3 lap berurutan tercepat.":
                "Round order uses the 3 fastest consecutive laps.",
            "Urutan ronde memakai 5 lap berurutan tercepat.":
                "Round order uses the 5 fastest consecutive laps.",
            "Termasuk hasil yang di-drop.": "Including dropped results.",
            "Bahan tie-breaker memakai semua 4 hasil, termasuk yang di-drop.":
                "Tie-breaker material uses all 4 results, including dropped "
                "ones.",
            "Termasuk hasil yang di-drop. Bahan tie-breaker memakai semua "
            "4 hasil, termasuk yang di-drop.":
                "Including dropped results. Tie-breaker material uses all 4 "
                "results, including dropped ones.",
            "Hanya 1 hasil terhitung yang dipakai; hasil yang di-drop "
            "tidak ikut.":
                "Only 1 counted result is used; dropped results are not "
                "included.",
            "Hanya 3 hasil terhitung yang dipakai; hasil yang di-drop "
            "tidak ikut.":
                "Only the 3 counted results are used; dropped results are "
                "not included.",
            "Bahan tie-breaker memakai 1 hasil.":
                "Tie-breaker material uses 1 result.",
            "Bahan tie-breaker memakai semua 1 hasil, termasuk yang "
            "di-drop.":
                "Tie-breaker material uses the 1 result, including dropped "
                "results.",
            "Pemimpin = Budi · 25 poin.": "Leader = Budi · 25 points.",
            "Pemimpin = Budi · 01:23.456.": "Leader = Budi · 01:23.456.",
            "= Budi · 25 poin.": "= Budi · 25 points.",
            "Poin posisi 10 di luar batas yang diizinkan":
                "Position 10 points is outside the allowed range",
            "Poin posisi 10 harus angka":
                "Position 10 points must be a number",
            "Poin posisi 2 tidak boleh negatif":
                "Position 2 points must not be negative",
            "Tabel poin harus berurutan naik (poin kecil menang) atau "
            "turun (poin besar menang)":
                "The points table must increase (lower points win) or "
                "decrease (higher points win)",
            "Tabel poin harus daftar angka":
                "The points table must be a list of numbers",
            "Posisi setelah P10 memakai poin terakhir (1.0). "
            "Tabel maksimal 100 posisi.":
                "Positions after P10 use the last score (1.0). The table is "
                "capped at 100 positions.",
        }
        for source, expected in cases.items():
            self.assertEqual(translate(source, "en"), expected, source)

    def test_depth_guard_bounds_nested_translation(self):
        from app.i18n import _MAX_DEPTH
        self.assertEqual(_MAX_DEPTH, 16)
        shallow = "a: " * 5 + "Simpan sesi"
        self.assertEqual(translate(shallow, "en"), "a: " * 5 + "Save session")
        deep = "a: " * (_MAX_DEPTH + 4) + "Simpan sesi"
        self.assertEqual(translate(deep, "en"), deep)
        wide = "Simpan sesi" + ": Simpan sesi" * 100
        result = translate(wide, "en")
        self.assertIsInstance(result, str)
        self.assertTrue(result.startswith("Save session"))
        self.assertIn("Simpan sesi", result,
                      "translation must stop at the depth guard")

    def test_date_months_translate_in_full_dates(self):
        self.assertEqual(translate("Tanggal: 17 Agu 2026", "en"),
                         "Date: 17 Aug 2026")
        self.assertEqual(translate("5 Mei 2026", "en"), "5 May 2026")
        self.assertEqual(translate("12 Okt 2026", "en"), "12 Oct 2026")
        self.assertEqual(translate("25 Des 2026", "en"), "25 Dec 2026")
        self.assertEqual(translate("17 Agustus 2026", "en"),
                         "17 Agustus 2026")
        self.assertEqual(translate("5 Mei 2026", "id"), "5 Mei 2026")

    def test_browser_translator_matches_python_tables(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        samples = [
            "Kualifikasi 1, Kualifikasi 2, Final A dan 3 sesi lain",
            "Kelas 2: Jumlah final maksimal 26",
            "Kelas 2: Nama Event maksimal 120 karakter",
            "Budi: stint #1 ditutup (sesi baru) · 10 lap",
            "Supertonic siap · 4 suara",
            "Gagal: Supertonic gagal dimuat: boom",
            "Status Supertonic tidak tersedia",
            "Suara Supertonic",
            "Wanita 2",
            "Pria 2",
            "Indonesia (id-ID)",
            "Supertonic 3 TTS lokal",
            "Kalimat uji sesuai bahasa TTS lewat Supertonic atau cadangan "
            "browser.",
            "Empat suara bawaan Supertonic 3 (F1–F2 wanita, M1–M2 pria), "
            "masing-masing mendukung bahasa Indonesia dan Inggris. Pilihan "
            "suara tidak bergantung pada bahasa dan disimpan otomatis.",
            "Gain penerima",
            "Gain tuner",
            "dibaca dari pengaturan",
            "Ubah gain ke 37.5 dB? YurLaps Decoder akan dijalankan ulang "
            "dengan gain baru. Sebaiknya lakukan saat tidak ada pembalap di "
            "lintasan.",
            "disimpan · decoder dijalankan ulang",
            "disimpan · decoder tidak sedang dikelola YurLaps",
            "Pemanasan TTS gagal dimulai: boom",
            "Gagal: Layanan lokal tidak tersedia",
            "Menerima data passing (5 terbaca)",
            "Lap tersimpan · Budi",
            "Driver A · TP 11 · 2 lap · 2 lap dihitung · 1 lap nyata · "
            "1 estimasi · Best 1:23.456",
            "3 sesi · 1 tersimpan",
            "Kelas 1 · Final · 6 peserta · 2 bumper · menunggu final B",
            "Kualifikasi 1 · Kelas 1 · 8 peserta",
            "Urutan tampilan: Poin menurun. Posisi resmi tidak berubah.",
            "2 kelas · 1 kelas terbit · 2 Event final tertaut",
            "Termasuk hasil yang di-drop. Bahan tie-breaker memakai semua "
            "4 hasil, termasuk yang di-drop.",
            "Tanggal: 17 Agu 2026",
            "25 Des 2026",
            "Budi: Sari, Ana",
            "a: " * 20 + "Simpan sesi",
        ]
        script = r"""
const fs = require('fs');
const i18n = require('./app/static/i18n.js');
let input = '';
process.stdin.on('data', chunk => { input += chunk; });
process.stdin.on('end', () => {
  const data = JSON.parse(input);
  i18n.setTables('en', data.tables.exact, data.tables.patterns);
  process.stdout.write(JSON.stringify(
    data.samples.map(sample => i18n.translate(sample))));
});
"""
        completed = subprocess.run(
            [node, "-e", script],
            input=json.dumps({"tables": dictionary("en"),
                              "samples": samples}),
            capture_output=True, text=True, cwd=str(ROOT), timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout),
                         [translate(sample, "en") for sample in samples])

    def test_dictionary_is_english_only(self):
        self.assertEqual(dictionary("id"),
                         {"language": "id", "exact": {}, "patterns": []})
        tables = dictionary("en")
        self.assertEqual(tables["language"], "en")
        self.assertEqual(tables["exact"]["Simpan sesi"], "Save session")
        self.assertIn([r"^([0-9]+) putaran$", "{1} laps"],
                      tables["patterns"])

    def test_no_dnf_stop_and_status_help_translate(self):
        stop_source = (
            "Driver yang belum start menjadi DNS. Pada target waktu, starter "
            "yang memenuhi minimum lap ranking menjadi FIN dan yang kurang "
            "menjadi DNQ. Pada target jumlah lap, starter tanpa finish menjadi "
            "DNF (atau DNQ bila lap kurang). Jika dibatalkan, sesi tetap "
            "berjalan.")
        self.assertEqual(
            translate(stop_source, "en"),
            "Drivers who have not started become DNS. On a time target, "
            "starters who meet the ranking minimum laps become FIN and those "
            "below it become DNQ. On a lap-count target, starters without a "
            "finish become DNF (or DNQ when laps are below the minimum). If "
            "cancelled, the session continues.")
        help_source = (
            "FIN: finis; pada target waktu juga starter yang memenuhi minimum "
            "lap ranking saat sesi ditutup. LIVE: sudah start dan masih di "
            "lintasan. DNS: tidak pernah start. DNF: khusus target jumlah lap, "
            "sudah start tetapi tidak finis. DNQ: start tetapi lap nyata "
            "kurang dari minimum peringkat. NC: tidak diklasifikasikan.")
        self.assertEqual(
            translate(help_source, "en"),
            "FIN: has finished; on a time target, a starter who meets the "
            "ranking minimum laps when the session closes also counts as FIN. "
            "LIVE: has started and is still on track. DNS: never started. "
            "DNF: lap-count targets only, started but did not finish. DNQ: "
            "started but real laps are below the ranking minimum. NC: not "
            "classified.")
        bump = ("Final dijalankan dari tingkat terbawah ke A. Pemenang 2 "
                "teratas naik ke final di atasnya dan start di belakang. DNS "
                "dan DNQ tidak naik.")
        self.assertEqual(
            translate(bump, "en"),
            "Finals run from the lowest tier up to A. The top 2 finishers "
            "advance to the final above and start at the back. DNS and DNQ do "
            "not advance.")


class EnglishDomainTests(unittest.TestCase):
    def _event(self, format_data=None, *, format_name=None,
               phase_names=None):
        fmt = copy.deepcopy(format_data or default_format("3q3f"))
        if format_name is not None:
            fmt["name"] = format_name
        if phase_names:
            for phase, name in zip(fmt["phases"], phase_names):
                phase["name"] = name
        return normalize_event({
            "id": "event-1", "name": "Test Event", "date": "2026-05-17",
            "track": {"name": "Test Track", "local_id": "track-1"},
            "classes": [{"id": "c1", "name": "Kelas 1"}],
            "format": fmt,
            "entries": [
                {"id": "entry-a", "class_id": "c1", "name": "Alpha",
                 "transponder": "11", "status": "checked_in"},
                {"id": "entry-b", "class_id": "c1", "name": "Beta",
                 "transponder": "22", "status": "checked_in"},
            ],
        })

    def test_format_summary_and_event_summary_english(self):
        expected = {
            "3q3f": "3 qualifying rounds, drop 1 → 3 final legs, drop 1",
            "ifmar": "3 qualifying rounds, drop 1 → 3 final legs, drop 1",
            "bump-up": ("3 qualifying rounds, drop 1 → "
                        "1 final leg, bump 2"),
        }
        formats = default_formats()
        for key, fmt in formats.items():
            self.assertEqual(format_summary(fmt, "en"), expected[key], key)
            self.assertEqual(format_summary(fmt, "id"),
                             format_summary(fmt), key)
        single = copy.deepcopy(formats["3q3f"])
        for phase in single["phases"]:
            phase["sessions"] = 1
            phase["drop"] = {"worst": 0}
        self.assertEqual(format_summary(single, "en"),
                         "1 qualifying round → 1 final leg")

        event = self._event()
        en = event_summary(event, "en")
        self.assertEqual(en["format"],
                         "3 qualifying rounds, drop 1 → 3 final legs, drop 1")
        self.assertEqual(en["name"], "Test Event")
        self.assertEqual(en["track"], "Test Track")
        self.assertEqual(event_summary(event, "id")["format"],
                         format_summary(event["format"], "id"))

    def test_event_regulations_english_default_formats(self):
        expected_formats = {
            "3q3f": "3 Qualifying + 3 Finals",
            "ifmar": "IFMAR Electric — 3Q + 3 Finals",
            "bump-up": "IFMAR Bump-Up — 3Q + Tiered Finals",
        }
        formats = default_formats()
        for key, fmt in formats.items():
            sheet = event_regulations(self._event(fmt), "en")
            self.assertEqual(sheet["title"], "Regulations Test Event", key)
            titles = [section["title"] for section in sheet["sections"]]
            self.assertEqual(titles[:3], [
                "Event summary", "Format and scoring",
                "Entrants and capacity"], key)
            self.assertEqual(titles[-1], "Race day notes", key)
            overview = sheet["sections"][0]["lines"]
            self.assertEqual(overview[0], "Event name: Test Event")
            self.assertEqual(overview[1], "Date: 2026-05-17")
            self.assertEqual(overview[2], "Track: Test Track")
            self.assertEqual(overview[3],
                             f"Format: {expected_formats[key]}")
            self.assertEqual(overview[4], "Classes: Kelas 1")
            format_lines = sheet["sections"][1]["lines"]
            self.assertTrue(any(line.startswith("Qualifying: ")
                                for line in format_lines), key)
            self.assertTrue(any(line.startswith(("Final: ",
                                                 "Bump-Up Final: "))
                                for line in format_lines), key)
            entrants = "\n".join(sheet["sections"][2]["lines"])
            self.assertIn("Kelas 1: 2 entrants.", entrants, key)
            self.assertIn("Entrants must check in and be approved before "
                          "the session starts.",
                          "\n".join(sheet["sections"][-1]["lines"]))
            if key == "bump-up":
                self.assertIn("Bump-up rules", titles)
        # Indonesian remains the source sheet.
        self.assertEqual(event_regulations(self._event())["title"],
                         "Regulasi Test Event")

    def test_event_regulations_keep_custom_names(self):
        event = self._event(format_name="Format Saya",
                            phase_names=["Kualifikasi Saya", "Final Saya"])
        sheet = event_regulations(event, "en")
        self.assertEqual(sheet["title"], "Regulations Test Event")
        overview = sheet["sections"][0]["lines"]
        self.assertEqual(overview[3], "Format: Format Saya")
        self.assertEqual(overview[4], "Classes: Kelas 1")
        format_lines = sheet["sections"][1]["lines"]
        qualifying = next(line for line in format_lines
                          if line.startswith("Kualifikasi Saya:"))
        self.assertIn("3 qualifying rounds.", qualifying)
        final = next(line for line in format_lines
                     if line.startswith("Final Saya:"))
        self.assertIn("3 final legs.", final)
        self.assertIn("Kelas 1: 2 entrants.",
                      "\n".join(sheet["sections"][2]["lines"]))

    def test_snapshot_rules_and_ranking_criteria_english(self):
        rules = normalize_rules({
            "points_mode": "event_position", "direction": "high",
            "points_table": [10, 8, 6], "drop_worst": 1,
            "drop_missing": True, "missing_points": 0,
            "tie_break": ["points", "wins", "best_finish", "best_lap",
                          "best_finish_time", "best_round_time", "seed"],
        })
        snapshot = _snapshot_rules(rules, "en")
        self.assertEqual(
            snapshot["pointsText"],
            "Final Event standings position points "
            "(custom table: 10.0, 8.0, 6.0)")
        self.assertEqual(snapshot["dropText"],
                         "1 worst results dropped (missed rounds included)")
        self.assertEqual(snapshot["rankLabel"], "Final Event standings")
        self.assertEqual(snapshot["dnqText"], "Missed round = 0.0 points")
        labels = [item["label"] for item in snapshot["criteria"]]
        self.assertEqual(labels, [
            "Total points", "Best round points", "Wins", "Best finish",
            "Fastest lap", "Best finish time", "Best round time",
            "Qualifying order"])
        self.assertEqual(
            snapshot["tiebreakText"],
            "Total points → Best round points → Wins → Best finish → "
            "Fastest lap → Best finish time → Best round time → "
            "Qualifying order")
        for item in snapshot["criteria"]:
            self.assertTrue(item["hint"], item["label"])
        english = json.dumps(snapshot, ensure_ascii=False)
        for word in ("Poin", "ronde", "terbaik", "kemenangan", "finis",
                     "kualifikasi", "dibuang", "dihitung"):
            self.assertNotRegex(english, rf"(?<![A-Za-z]){word}(?![A-Za-z])",
                                word)
        self.assertEqual([item["label"] for item in
                          _ranking_criteria(rules, "en")], labels)

        indonesian = _snapshot_rules(rules, "id")
        self.assertEqual(indonesian["rankLabel"], "Klasemen akhir Event")
        self.assertEqual(indonesian["criteria"][1]["label"],
                         "Poin ronde terbaik")

        points = normalize_rules({
            "points_mode": "event_points", "direction": "low",
            "drop_worst": 2, "drop_missing": False, "missing_points": 4,
            "tie_break": ["wins"],
        })
        low = _snapshot_rules(points, "en")
        self.assertEqual(low["pointsText"], "Sum of Event final points")
        self.assertEqual(low["dropText"], "2 worst results dropped")
        self.assertEqual(low["rankLabel"], "Final Event points")
        self.assertEqual(low["dnqText"], "Missed round = 4.0 points")
        self.assertEqual(low["tiebreakText"], "Total points → Wins")
        self.assertEqual(low["criteria"][0]["hint"],
                         "Total points from counted rounds. Lower wins.")
        no_drop = normalize_rules({"points_mode": "event_position",
                                   "tie_break": ["wins"]})
        self.assertEqual(_snapshot_rules(no_drop, "en")["dropText"],
                         "All results count")


class PublishedRefreshTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {"YURLAPS_DATA": self.temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.store = ClubStore(Path(self.temp.name) / "club.sqlite3")
        self.addCleanup(self.store.close)

    def test_refresh_preserves_detected_language_or_uses_explicit(self):
        seed_championship_fixture(self.store)
        publish_championship_class(self.store, "champ-1", "c1", True,
                                   language="en")
        snapshot = self.store.championship("champ-1")["published_standings"]["c1"]
        self.assertEqual(snapshot["rules"]["rankLabel"],
                         "Final Event standings")
        self.assertEqual(snapshot["rules"]["criteria"][0]["label"],
                         "Total points")
        self.assertEqual(
            snapshot["rules"]["tiebreakText"],
            "Total points → Best round points → Wins → Best finish → "
            "Fastest lap")
        self.assertEqual([row["name"] for row in snapshot["matrix"]],
                         ["Alpha", "Beta"])

        # ClubStore.archive_event refreshes without an explicit language, so
        # the existing published snapshot keeps English when it becomes empty.
        self.assertTrue(self.store.archive_event("event-1", True))
        archived = self.store.championship("champ-1")
        self.assertEqual(
            archived["published_standings"]["c1"]["rules"]["rankLabel"],
            "Final Event standings")
        self.assertEqual(archived["published_standings"]["c1"]["matrix"], [])
        self.assertEqual(refresh_published_standings(self.store), 0)

        # Restoring also detects the archived snapshot language (English).
        self.assertTrue(self.store.archive_event("event-1", False))
        restored = self.store.championship("champ-1")["published_standings"]["c1"]
        self.assertEqual(restored["rules"]["rankLabel"],
                         "Final Event standings")
        self.assertEqual([row["name"] for row in restored["matrix"]],
                         ["Alpha", "Beta"])

        # An explicit language switches the snapshot and label set.
        self.assertEqual(refresh_published_standings(self.store,
                                                     language="id"), 1)
        indonesian = self.store.championship("champ-1")
        model = indonesian["published_standings"]["c1"]
        self.assertEqual(model["rules"]["rankLabel"], "Klasemen akhir Event")
        self.assertEqual(
            model["rules"]["tiebreakText"],
            "Total poin → Poin ronde terbaik → Jumlah kemenangan → "
            "Posisi finis terbaik → Lap tercepat")
        self.assertTrue(indonesian["published_classes"]["c1"])

        # With no explicit language, an Indonesian snapshot stays Indonesian
        # even while archiving removes every linked Event.
        self.assertTrue(self.store.archive_event("event-1", True))
        archived_id = self.store.championship("champ-1")["published_standings"]["c1"]
        self.assertEqual(archived_id["rules"]["rankLabel"],
                         "Klasemen akhir Event")
        self.assertEqual(archived_id["matrix"], [])
        self.assertTrue(self.store.archive_event("event-1", False))
        restored_id = self.store.championship("champ-1")["published_standings"]["c1"]
        self.assertEqual(restored_id["rules"]["rankLabel"],
                         "Klasemen akhir Event")
        self.assertEqual([row["name"] for row in restored_id["matrix"]],
                         ["Alpha", "Beta"])

        self.assertEqual(refresh_published_standings(self.store,
                                                     language="en"), 1)
        english = self.store.championship("champ-1")["published_standings"]["c1"]
        self.assertEqual(english["rules"]["rankLabel"],
                         "Final Event standings")


class I18nApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {"YURLAPS_DATA": self.temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.store = ClubStore(Path(self.temp.name) / "club.sqlite3")
        self.addCleanup(self.store.close)
        self.engine = Engine(Config())
        self.ctx = AppContext(self.engine.cfg, self.engine, None, EventBus())
        self.ctx._club = self.store
        self.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                          make_handler(self.ctx))
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def _call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = Request(
            f"http://127.0.0.1:{self.server.server_port}{path}",
            data=data, method=method,
            headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            return error.code, json.load(error)

    def post(self, path, body=None):
        return self._call("POST", path, body or {})

    def get(self, path):
        return self._call("GET", path)

    def test_event_catalog_regulations_and_generate_problems_english(self):
        self.store.save_track({"id": "track-1", "name": "Test Track",
                               "active": True, "loop_width_m": 0.3,
                               "min_lap_ms": 1500})
        status, saved = self.post("/api/settings", {"ui_language": "en"})
        self.assertEqual(status, 200, saved)
        event = {
            "id": "event-1", "name": "Club Race", "date": "2026-12-08",
            "status": "draft",
            "track": {"local_id": "track-1", "name": "Test Track"},
            "classes": [{"id": "c1", "name": "1/10 Buggy"}],
            "entries": [
                {"id": "entry-a", "class_id": "c1", "name": "Alpha",
                 "transponder": "11", "status": "checked_in"},
                {"id": "entry-b", "class_id": "c1", "name": "Beta",
                 "transponder": "22", "status": "registered"},
            ],
            "format": default_format("3q3f"),
        }
        status, saved = self.post("/api/event/save", {"event": event})
        self.assertEqual(status, 200, saved)

        status, listing = self.get("/api/event/list")
        self.assertEqual(status, 200, listing)
        item = listing["events"][0]
        self.assertEqual(item["name"], "Club Race")
        self.assertEqual(item["classes"][0]["name"], "1/10 Buggy")
        self.assertEqual(
            item["format"],
            "3 qualifying rounds, drop 1 → 3 final legs, drop 1")

        status, sheet = self.get("/api/event/regulations?id=event-1")
        self.assertEqual(status, 200, sheet)
        regulations = sheet["regulations"]
        self.assertEqual(regulations["title"], "Regulations Club Race")
        self.assertEqual([section["title"]
                          for section in regulations["sections"]],
                         ["Event summary", "Format and scoring",
                          "Entrants and capacity", "Race day notes"])
        overview = regulations["sections"][0]["lines"]
        self.assertEqual(overview[:5], [
            "Event name: Club Race", "Date: 2026-12-08",
            "Track: Test Track", "Format: 3 Qualifying + 3 Finals",
            "Classes: 1/10 Buggy"])
        format_lines = regulations["sections"][1]["lines"]
        self.assertIn("Qualifying: 3 qualifying rounds.", format_lines)
        self.assertIn("Final: 3 final legs.", format_lines)

        status, generated = self.post("/api/event/generate-stage",
                                      {"event_id": "event-1"})
        self.assertEqual(status, 409, generated)
        problem = "1/10 Buggy: 1 entrant has not checked in (Beta)"
        self.assertEqual(generated["problems"], [problem])
        self.assertEqual(generated["error"], problem)

        status, missing = self.get("/api/event?id=")
        self.assertEqual((status, missing["error"]),
                         (400, "Event id is required"))
        status, missing = self.get("/api/event?id=missing")
        self.assertEqual((status, missing["error"]),
                         (404, "Event not found"))

    def test_championship_api_and_archive_refresh_language(self):
        seed_championship_fixture(self.store)
        status, saved = self.post("/api/settings", {"ui_language": "en"})
        self.assertEqual(status, 200, saved)

        status, detail = self.get("/api/championship?id=champ-1")
        self.assertEqual(status, 200, detail)
        linked = detail["linked_events"]
        self.assertEqual([item["id"] for item in linked], ["event-1"])
        self.assertEqual(linked[0]["name"], "Club Race")
        self.assertEqual(linked[0]["classes"][0]["name"], "1/10 Buggy")
        self.assertEqual(linked[0]["format"], "1 final leg")
        standing = detail["standings"]["c1"]
        self.assertEqual(standing["rules"]["rankLabel"],
                         "Final Event standings")
        self.assertEqual([item["label"]
                          for item in standing["rules"]["criteria"]],
                         ["Total points", "Best round points", "Wins",
                          "Best finish", "Fastest lap"])
        self.assertEqual(standing["rules"]["tiebreakText"],
                         "Total points → Best round points → Wins → "
                         "Best finish → Fastest lap")
        self.assertEqual([row["name"] for row in standing["matrix"]],
                         ["Alpha", "Beta"])

        status, missing = self.get("/api/championship?id=")
        self.assertEqual((status, missing["error"]),
                         (400, "Championship id is required"))
        status, missing = self.get("/api/championship?id=missing")
        self.assertEqual((status, missing["error"]),
                         (404, "Championship not found"))

        status, published = self.post("/api/championship/publish", {
            "championship_id": "champ-1", "class_id": "c1"})
        self.assertEqual(status, 200, published)
        snapshot = published["championship"]["published_standings"]["c1"]
        self.assertEqual(snapshot["rules"]["rankLabel"],
                         "Final Event standings")
        self.assertEqual(snapshot["rules"]["criteria"][0]["label"],
                         "Total points")
        self.assertEqual(snapshot["events"][0]["name"], "Club Race")
        self.assertEqual([row["name"] for row in snapshot["matrix"]],
                         ["Alpha", "Beta"])

        status, archived = self.post("/api/event/archive", {
            "event_id": "event-1", "archived": True})
        self.assertEqual(status, 200, archived)
        archived_snapshot = self.store.championship(
            "champ-1")["published_standings"]["c1"]
        self.assertEqual(archived_snapshot["rules"]["rankLabel"],
                         "Final Event standings")
        self.assertEqual(archived_snapshot["matrix"], [])

        status, saved = self.post("/api/settings", {"ui_language": "id"})
        self.assertEqual(status, 200, saved)
        status, restored = self.post("/api/event/archive", {
            "event_id": "event-1", "archived": False})
        self.assertEqual(status, 200, restored)
        restored_snapshot = self.store.championship(
            "champ-1")["published_standings"]["c1"]
        self.assertEqual(restored_snapshot["rules"]["rankLabel"],
                         "Klasemen akhir Event")
        self.assertEqual([row["name"] for row in restored_snapshot["matrix"]],
                         ["Alpha", "Beta"])

        status, saved = self.post("/api/settings", {"ui_language": "en"})
        self.assertEqual(status, 200, saved)
        status, archived = self.post("/api/event/archive", {
            "event_id": "event-1", "archived": True})
        self.assertEqual(status, 200, archived)
        english_snapshot = self.store.championship(
            "champ-1")["published_standings"]["c1"]
        self.assertEqual(english_snapshot["rules"]["rankLabel"],
                         "Final Event standings")
        self.assertEqual(english_snapshot["matrix"], [])

    def test_dictionary_endpoint_follows_saved_language(self):
        status, tables = self.get("/api/i18n")
        self.assertEqual(status, 200)
        self.assertEqual(tables["language"], "id")
        self.assertEqual(tables["exact"], {})

        status, saved = self.post("/api/settings", {"ui_language": "en"})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().ui_language, "en")

        status, tables = self.get("/api/i18n")
        self.assertEqual(status, 200)
        self.assertEqual(tables["language"], "en")
        self.assertEqual(tables["exact"]["Simpan sesi"], "Save session")

        status, state = self.get("/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(state["settings"]["ui_language"], "en")

        status, bootstrap = self.get("/api/club/bootstrap")
        self.assertEqual(status, 200)
        self.assertEqual(bootstrap["language"], "en")

    def test_settings_validation_and_translated_api_error(self):
        status, saved = self.post("/api/settings", {"ui_language": "en"})
        self.assertEqual(status, 200, saved)

        status, rejected = self.post("/api/settings", {"ui_language": "fr"})
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"], "ui_language is invalid")

        status, rejected = self.post("/api/settings",
                                     {"beep_on_lap": "yes"})
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"],
                         "beep_on_lap must be true/false")
        self.assertEqual(Config.load().ui_language, "en")

    def test_indonesian_keeps_api_messages_untranslated(self):
        status, rejected = self.post("/api/settings", {"ui_language": "fr"})
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"], "ui_language tidak valid")


if __name__ == "__main__":
    unittest.main()
