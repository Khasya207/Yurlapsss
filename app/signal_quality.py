"""Operator-facing signal quality derived from decoder measurements.

The decoder reports RSSI, noise power and MER in dB.  Those raw measurements
are what the operator sees: RSSI/noise in dBFS, MER and SNR in dB.  RSSI is
gain dependent, so it is never converted into a quality percentage.

MER is the primary quality reading.  SNR (RSSI - noise) is only a fallback
when an older decoder does not send MER.  Labels are a secondary description
of the dB value, never a replacement for it.
"""
from __future__ import annotations

import math
from typing import Iterable, Optional

NOISE_GOOD_DB = 20.0
NOISE_FAIR_DB = 10.0
NOISE_MIN_DB = 3.0
NOISE_UNSTABLE_DB = 6.0
CLIP_DBFS = -3.0

# Secondary qualitative labels for the primary dB value (MER, or SNR fallback).
QUALITY_GOOD_DB = 20.0
QUALITY_FAIR_DB = 15.0
QUALITY_LOW_DB = 10.0
QUALITY_WEAK_DB = 6.0


def _finite(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _rounded(value: Optional[float], digits: int = 1) -> Optional[float]:
    return None if value is None else round(value, digits)


def snr_db(rssi_dbfs=None, noise_dbfs=None) -> Optional[float]:
    """Signal-to-noise margin in dB, using the decoder's own references."""
    rssi = _finite(rssi_dbfs)
    noise = _finite(noise_dbfs)
    if rssi is None or noise is None:
        return None
    return rssi - noise


def signal_label(value_db=None) -> str:
    """Describe the primary MER/SNR reading in dB; never a percentage."""
    value = _finite(value_db)
    if value is None:
        return "—"
    if value >= QUALITY_GOOD_DB:
        return "Sangat baik"
    if value >= QUALITY_FAIR_DB:
        return "Baik"
    if value >= QUALITY_LOW_DB:
        return "Cukup"
    if value >= QUALITY_WEAK_DB:
        return "Lemah"
    return "Buruk"


def signal_level(value_db=None) -> str:
    value = _finite(value_db)
    if value is None:
        return "unknown"
    if value >= QUALITY_FAIR_DB:
        return "good"
    if value >= QUALITY_LOW_DB:
        return "fair"
    if value >= QUALITY_WEAK_DB:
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

    Every displayed measurement stays in its physical unit: RSSI/noise in
    dBFS and MER/SNR in dB.  No percentage score is exposed.
    """
    rssi = _finite(rssi_dbfs)
    mer = _finite(mer_db)
    noise_power = _finite(noise_dbfs)
    margin = snr_db(rssi, noise_power)
    primary = mer if mer is not None else margin
    source = "mer" if mer is not None else ("snr" if margin is not None else None)
    stable = noise_stability(noise_values or ())
    noise = noise_status(margin)
    gain = gain_status(rssi, mer, margin)
    return {
        "rssi_dbfs": _rounded(rssi),
        "mer_db": _rounded(mer),
        "snr_db": _rounded(margin),
        "noise_dbfs": _rounded(noise_power),
        "label": signal_label(primary),
        "level": signal_level(primary),
        "source": source,
        "noise": {
            "label": noise["label"],
            "level": noise["level"],
            "stable": stable["label"],
            "stable_level": stable["level"],
            "dbfs": _rounded(noise_power),
        },
        "gain": gain,
        "clip": gain["clip"],
    }
