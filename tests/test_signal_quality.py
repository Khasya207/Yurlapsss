"""Signal quality is a display score, never RSSI converted to percent."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.engine import Engine, Passing
from app.signal_quality import (
    gain_status,
    level_percent,
    noise_stability,
    noise_status,
    signal_label,
    signal_metrics,
    signal_percent,
    snr_db,
)


class SignalScoreTests(unittest.TestCase):
    def test_mer_is_primary_score(self):
        self.assertEqual(signal_percent(mer_db=30), 100)
        self.assertEqual(signal_percent(mer_db=15), 50)
        self.assertEqual(signal_percent(mer_db=0), 0)
        # MER wins even when a gain-dependent RSSI/SNR would say otherwise.
        self.assertEqual(signal_percent(mer_db=24, snr=4), 80)

    def test_snr_is_only_the_fallback(self):
        self.assertEqual(signal_percent(snr=3), 0)
        self.assertEqual(signal_percent(snr=30), 100)
        self.assertEqual(signal_percent(snr=16.5), 50)
        self.assertIsNone(signal_percent())

    def test_snr_uses_decoder_noise_margin(self):
        self.assertEqual(snr_db(-60, -70), 10)
        self.assertIsNone(snr_db(None, -70))
        self.assertIsNone(snr_db(-60, None))

    def test_quality_labels(self):
        self.assertEqual(signal_label(80), "Sangat baik")
        self.assertEqual(signal_label(60), "Baik")
        self.assertEqual(signal_label(40), "Cukup")
        self.assertEqual(signal_label(20), "Lemah")
        self.assertEqual(signal_label(19), "Buruk")
        self.assertEqual(signal_label(None), "—")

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

    def test_level_percent_is_for_gain_setup_only(self):
        self.assertEqual(level_percent(0), 100)
        self.assertEqual(level_percent(-6), 50)
        self.assertIsNone(level_percent(None))

    def test_gain_status_guides_without_becoming_a_score(self):
        self.assertEqual(gain_status(-2, 26, 24)["label"], "Clip risk")
        self.assertTrue(gain_status(-2, 26, 24)["clip"])
        self.assertEqual(gain_status(-30, 24, 20)["label"], "Optimal")
        self.assertEqual(gain_status(-45, 8, 4)["label"], "Cek gain/antena")
        self.assertEqual(gain_status(-30, 16, 8)["label"], "Cek noise")
        self.assertEqual(gain_status(None, None, None)["label"],
                         "Menunggu passing")

    def test_metrics_keep_raw_values_for_diagnostics(self):
        metrics = signal_metrics(-40, 21, -70, noise_values=[-70, -69, -70])
        self.assertEqual(metrics["percent"], 70)
        self.assertEqual(metrics["source"], "mer")
        self.assertEqual(metrics["mer_db"], 21.0)
        self.assertEqual(metrics["snr_db"], 30.0)
        self.assertEqual(metrics["noise"]["label"], "Bersih")
        self.assertEqual(metrics["noise"]["stable"], "Stabil")
        self.assertEqual(metrics["gain"]["label"], "Optimal")
        self.assertEqual(metrics["level_percent"], 1)
        self.assertFalse(metrics["clip"])

    def test_fallback_reports_snr_as_source(self):
        metrics = signal_metrics(-40, None, -70)
        self.assertEqual(metrics["source"], "snr")
        self.assertEqual(metrics["percent"], 100)
        self.assertIsNone(metrics["mer_db"])


class EngineSignalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {"YURLAPS_DATA": self.temp.name})
        env.start()
        self.addCleanup(env.stop)

    def test_pass_log_and_snapshot_expose_signal_percent(self):
        from app.config import Config
        engine = Engine(Config())
        engine.decoder_status_message(["S", "1000", "-65", "0", "10", "10"])
        passing = Passing(transponder_id=7, rssi=-40, mer=24,
                          decoder_timecode=1000, hit_count=4,
                          pass_duration_us=90000)
        entry = engine.log_pass(passing, engine.driver(7), "start")
        self.assertEqual(entry["signal"]["percent"], 80)
        self.assertEqual(entry["signal"]["noise"]["label"], "Bersih")
        self.assertEqual(engine.snapshot()["decoder"]["signal"]["percent"], 80)

    def test_saved_lap_fallback_to_snr(self):
        from app.config import Config
        engine = Engine(Config())
        engine.decoder_status_message(["S", "1000", "-65", "0", "10", "10"])
        passing = Passing(transponder_id=7, rssi=-38, mer=None,
                          decoder_timecode=1000)
        entry = engine.log_pass(passing, engine.driver(7), "start")
        self.assertEqual(entry["signal"]["source"], "snr")
        self.assertEqual(entry["signal"]["percent"], 89)


if __name__ == "__main__":
    unittest.main()
