"""Operator-facing signal quality derived from decoder measurements.

The decoder reports raw RSSI/noise/MER in dB.  Those values stay available
for diagnostics and exports, but the UI must not turn RSSI into a percentage:
RSSI is gain dependent.  This module keeps one presentation rule for every
screen: MER is the primary quality score, SNR is only a fallback when an
older decoder does not send MER.

The score is deliberately a display score, not a physical unit.  Raw values
are retained so the mapping can change without losing measurements.
"""
from __future__ import annotations

import math
from typing import Iterable, Optional

MER_FULL_SCALE_DB = 30.0
SNR_FLOOR_DB = 3.0
SNR_FULL_SCALE_DB = 30.0
NOISE_GOOD_DB = 20.0
NOISE_FAIR_DB = 10.0
NOISE_MIN_DB = 3.0
NOISE_UNSTABLE_DB = 6.0
CLIP_DBFS = -3.0


def _finite(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _rounded(value: Optional[float], digits: int = 1) -> Optional[float]:
    return None if value is None else round(value, digits)


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def snr_db(rssi_dbfs=None, noise_dbfs=None) -> Optional[float]:
    """Signal-to-noise margin in dB, using the decoder's own references."""
    rssi = _finite(rssi_dbfs)
    noise = _finite(noise_dbfs)
    if rssi is None or noise is None:
        return None
    return rssi - noise


def signal_percent(mer_db=None, snr=None) -> Optional[int]:
    """Return a 0..100 quality score.

    MER 0..30 dB maps to 0..100 %.  SNR (3..30 dB) is the fallback because
    the decoder's detection gate is 3 dB.  RSSI is intentionally ignored.
    """
    mer = _finite(mer_db)
    if mer is not None:
        return int(round(_clamp01(mer / MER_FULL_SCALE_DB) * 100))
    snr_value = _finite(snr)
    if snr_value is not None:
        span = SNR_FULL_SCALE_DB - SNR_FLOOR_DB
        return int(round(_clamp01((snr_value - SNR_FLOOR_DB) / span) * 100))
    return None


def signal_label(percent: Optional[int]) -> str:
    if percent is None:
        return "—"
    if percent >= 80:
        return "Sangat baik"
    if percent >= 60:
        return "Baik"
    if percent >= 40:
        return "Cukup"
    if percent >= 20:
        return "Lemah"
    return "Buruk"


def signal_level(percent: Optional[int]) -> str:
    if percent is None:
        return "unknown"
    if percent >= 60:
        return "good"
    if percent >= 40:
        return "fair"
    if percent >= 20:
        return "warn"
    return "bad"


def noise_status(snr=None) -> dict:
    """Describe noise relative to the signal, never as an absolute level."""
    value = _finite(snr)
    if value is None:
        return {"label": "—", "level": "unknown"}
    if value >= NOISE_GOOD_DB:
        return {"label": "Bersih", "level": "good"}
    if value >= NOISE_FAIR_DB:
        return {"label": "Cukup", "level": "fair"}
    if value >= NOISE_MIN_DB:
        return {"label": "Berisik", "level": "warn"}
    return {"label": "Tidak terbaca", "level": "bad"}


def noise_stability(values: Iterable[float]) -> dict:
    """Flag a changing noise floor, which is more useful than its absolute dB."""
    clean = []
    for value in values or ():
        number = _finite(value)
        if number is not None:
            clean.append(number)
    clean = clean[-12:]
    if len(clean) < 3:
        return {"label": "—", "level": "unknown"}
    if max(clean) - min(clean) > NOISE_UNSTABLE_DB:
        return {"label": "Berubah", "level": "warn"}
    return {"label": "Stabil", "level": "good"}


def level_percent(rssi_dbfs=None) -> Optional[int]:
    """ADC level for gain setup only; this is not a quality score."""
    rssi = _finite(rssi_dbfs)
    if rssi is None:
        return None
    return int(round(_clamp01(10.0 ** (rssi / 20.0)) * 100))


def gain_status(rssi_dbfs=None, mer_db=None, snr=None) -> dict:
    """Small heuristic for the gain card.  MER remains the quality verdict."""
    rssi = _finite(rssi_dbfs)
    mer = _finite(mer_db)
    margin = _finite(snr)
    clip = rssi is not None and rssi >= CLIP_DBFS
    if clip:
        return {"label": "Clip risk", "level": "bad", "clip": True}
    if mer is None and margin is None:
        return {"label": "Menunggu passing", "level": "unknown", "clip": False}
    if mer is not None and mer >= 20.0:
        return {"label": "Optimal", "level": "good", "clip": False}
    if margin is not None and margin >= NOISE_GOOD_DB:
        return {"label": "Baik", "level": "good", "clip": False}
    if mer is not None and mer < 12.0 and (rssi is None or rssi < -30.0):
        return {"label": "Cek gain/antena", "level": "warn", "clip": False}
    if margin is not None and margin < NOISE_FAIR_DB:
        return {"label": "Cek noise", "level": "warn", "clip": False}
    return {"label": "Cukup", "level": "fair", "clip": False}


def signal_metrics(rssi_dbfs=None, mer_db=None, noise_dbfs=None,
                   noise_values: Optional[Iterable[float]] = None) -> dict:
    """Build the JSON-safe signal object attached to a passing.

    Raw dB fields are retained for diagnostics; the operator UI only reads
    ``percent``, ``label``, ``noise`` and ``gain``.
    """
    rssi = _finite(rssi_dbfs)
    mer = _finite(mer_db)
    margin = snr_db(rssi, noise_dbfs)
    percent = signal_percent(mer, margin)
    stable = noise_stability(noise_values or ())
    noise = noise_status(margin)
    gain = gain_status(rssi, mer, margin)
    return {
        "percent": percent,
        "label": signal_label(percent),
        "level": signal_level(percent),
        "source": "mer" if mer is not None else ("snr" if margin is not None else None),
        "mer_db": _rounded(mer),
        "snr_db": _rounded(margin),
        "noise": {
            "label": noise["label"],
            "level": noise["level"],
            "stable": stable["label"],
            "stable_level": stable["level"],
        },
        "gain": gain,
        "level_percent": level_percent(rssi),
        "clip": gain["clip"],
    }
