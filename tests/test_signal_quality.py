"""Signal quality is reported in dB, never as a percent score."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.engine import Engine, Passing
from app.signal_quality import (
    gain_status,
    noise_stability,
    noise_status,
    signal_label,
    signal_level,
    signal_metrics,
    snr_db,
)


class SignalQualityTests(unittest.TestCase):
    def test_snr_uses_decoder_noise_margin(self):
        self.assertEqual(snr_db(-60, -70), 10)
        self.assertIsNone(snr_db(None, -70))
        self.assertIsNone(snr_db(-60, None))

    def test_quality_labels_describe_db_values(self):
        self.assertEqual(signal_label(20), "Sangat baik")
        self.assertEqual(signal_label(15), "Baik")
        self.assertEqual(signal_label(10), "Cukup")
        self.assertEqual(signal_label(6), "Lemah")
        self.assertEqual(signal_label(5.9), "Buruk")
        self.assertEqual(signal_label(None), "—")
        self.assertEqual(signal_level(20), "good")
        self.assertEqual(signal_level(10), "fair")
        self.assertEqual(signal_level(6), "warn")
        self.assertEqual(signal_level(3), "bad")

    def test_noise_is_judged_relative_to_signal(self):
        self.assertEqual(noise_status(20)["label"], "Bersih")
        self.assertEqual(noise_status(12)["label"], "Cukup")
        self.assertEqual(noise_status(5)["label"], "Berisik")
        self.assertEqual(noise_status(2)["label"], "Tidak terbaca")
        self.assertEqual(noise_status(None)["level"], "unknown")

    def test_noise_stability_flags_a_moving_floor(self):
        self.assertEqual(noise_stability([-70, -71, -69])["label"], "Stabil")
        self.assertEqual(noise_stability([-70, -61, -69])["label"], "Berubah")
        self.assertEqual(noise_stability([-70, -69])["level"], "unknown")

    def test_gain_status_guides_without_becoming_a_score(self):
        self.assertEqual(gain_status(-2, 26, 24)["label"], "Clip risk")
        self.assertTrue(gain_status(-2, 26, 24)["clip"])
        self.assertEqual(gain_status(-30, 24, 20)["label"], "Optimal")
        self.assertEqual(gain_status(-45, 8, 4)["label"], "Cek gain/antena")
        self.assertEqual(gain_status(-30, 16, 8)["label"], "Cek noise")
        self.assertEqual(gain_status(None, None, None)["label"],
                         "Menunggu passing")

    def test_metrics_keep_raw_db_values_and_never_expose_percent(self):
        metrics = signal_metrics(-40, 21, -70, noise_values=[-70, -69, -70])
        self.assertEqual(metrics["rssi_dbfs"], -40.0)
        self.assertEqual(metrics["mer_db"], 21.0)
        self.assertEqual(metrics["snr_db"], 30.0)
        self.assertEqual(metrics["noise_dbfs"], -70.0)
        self.assertEqual(metrics["source"], "mer")
        self.assertEqual(metrics["label"], "Sangat baik")
        self.assertEqual(metrics["noise"]["label"], "Bersih")
        self.assertEqual(metrics["noise"]["dbfs"], -70.0)
        self.assertEqual(metrics["noise"]["stable"], "Stabil")
        self.assertEqual(metrics["gain"]["label"], "Optimal")
        self.assertFalse(metrics["clip"])
        for key in ("percent", "level_percent"):
            self.assertNotIn(key, metrics)
        self.assertNotIn("percent", metrics["noise"])

    def test_fallback_reports_snr_when_mer_is_missing(self):
        metrics = signal_metrics(-40, None, -70)
        self.assertEqual(metrics["source"], "snr")
        self.assertEqual(metrics["snr_db"], 30.0)
        self.assertEqual(metrics["label"], "Sangat baik")
        self.assertIsNone(metrics["mer_db"])


class EngineSignalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {"YURLAPS_DATA": self.temp.name})
        env.start()
        self.addCleanup(env.stop)

    def test_pass_log_and_snapshot_expose_db_values(self):
        from app.config import Config
        engine = Engine(Config())
        engine.decoder_status_message(["S", "1000", "-65", "0", "10", "10"])
        passing = Passing(transponder_id=7, rssi=-40, mer=24,
                          decoder_timecode=1000, hit_count=4,
                          pass_duration_us=90000)
        entry = engine.log_pass(passing, engine.driver(7), "start")
        signal = entry["signal"]
        self.assertEqual(signal["mer_db"], 24.0)
        self.assertEqual(signal["rssi_dbfs"], -40.0)
        self.assertEqual(signal["noise_dbfs"], -65.0)
        self.assertEqual(signal["snr_db"], 25.0)
        self.assertEqual(signal["noise"]["label"], "Bersih")
        self.assertNotIn("percent", signal)
        snapshot = engine.snapshot()["decoder"]["signal"]
        self.assertEqual(snapshot["mer_db"], 24.0)
        self.assertNotIn("percent", snapshot)

    def test_saved_lap_fallback_to_snr_keeps_db(self):
        from app.config import Config
        engine = Engine(Config())
        engine.decoder_status_message(["S", "1000", "-65", "0", "10", "10"])
        passing = Passing(transponder_id=7, rssi=-38, mer=None,
                          decoder_timecode=1000)
        entry = engine.log_pass(passing, engine.driver(7), "start")
        self.assertEqual(entry["signal"]["source"], "snr")
        self.assertEqual(entry["signal"]["snr_db"], 27.0)
        self.assertIsNone(entry["signal"]["mer_db"])
        self.assertNotIn("percent", entry["signal"])


if __name__ == "__main__":
    unittest.main()
