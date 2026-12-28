"""Shared statistics for race results.

The first valid crossing is an origin and is not stored in ``laps``. The
statistics below therefore operate on all effective values in ``laps`` for
both start modes.

``lap_meta`` keeps one entry per effective lap.  Entries whose ``source`` is
``estimated`` (or the legacy alias ``synthetic``) count toward the lap total
but are excluded from pace statistics and break consecutive-lap windows.
Merged laps remain real because they still end at a decoder crossing.
"""
import math
import statistics

from .race_config import RANK_ALIASES, RANK_MIN_LAPS

SYNTHETIC_SOURCES = {"estimated", "synthetic"}

# One suspicious-lap rule is shared by the live engine and saved Event laps.
SUSPICIOUS_LONG_RATIO = 1.35
SUSPICIOUS_SHORT_RATIO = 0.65
SUSPICIOUS_MIN_LAPS = 3


def _int_ms(value):
    try:
        return int(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return None


def split_lap(laps: list, meta: list, index: int, new_id=None) -> dict:
    """Split one long lap into an estimated lap plus the real remainder.

    ``new_id`` may be a callable returning a fresh id for each half.  The
    default derives stable ids from the original lap id.  The function never
    mutates its inputs.
    """
    index = int(index)
    if not 0 <= index < len(laps):
        raise ValueError("Lap yang dipilih tidak ditemukan")
    lap_ms = int(laps[index])
    if lap_ms < 2:
        raise ValueError("Lap terlalu pendek untuk dibagi")
    old = dict(meta[index] or {})
    others = [int(ms) for j, ms in enumerate(laps)
              if j != index
              and str((meta[j] or {}).get("source") or "") not in SYNTHETIC_SOURCES]
    base = statistics.median(others) if others else lap_ms / 2
    estimate = int(round(base))
    estimate = max(1, min(lap_ms - 1, estimate))
    remainder = lap_ms - estimate
    estimated = dict(old, source="estimated", split_of=old.get("id"),
                     estimated_ms=estimate, valid=False)
    # The remainder still ends at a real decoder crossing, so it stays real
    # even when it inherited ``valid`` from an estimated source.
    remainder_meta = dict(old, split_of=old.get("id"), valid=True)
    if callable(new_id):
        estimated["id"] = new_id()
        remainder_meta["id"] = new_id()
    else:
        source_id = old.get("id")
        estimated["id"] = f"{source_id}:est"
        remainder_meta["id"] = f"{source_id}:rem"
    return {
        "laps": list(laps[:index]) + [estimate, remainder] + list(laps[index + 1:]),
        "meta": list(meta[:index]) + [estimated, remainder_meta]
                + list(meta[index + 1:]),
        "estimate": estimate,
        "remainder": remainder,
    }


def merge_lap(laps: list, meta: list, index: int) -> dict:
    """Remove one crossing and merge its time into the following lap.

    Removing the final crossing has no following lap; the caller decides what
    happens to the finish state.  The function never mutates its inputs.
    """
    index = int(index)
    if not 0 <= index < len(laps):
        raise ValueError("Lap yang dipilih tidak ditemukan")
    new_laps = list(laps)
    new_meta = [dict(item or {}) for item in meta]
    removed_ms = int(new_laps[index])
    removed_meta = dict(new_meta[index] or {})
    removed_last = index == len(new_laps) - 1
    merged_into = None
    if not removed_last:
        new_laps[index + 1] += removed_ms
        merged_estimated = (
            str(removed_meta.get("source") or "") in SYNTHETIC_SOURCES
            and str(new_meta[index + 1].get("source") or "") in SYNTHETIC_SOURCES)
        new_meta[index + 1]["source"] = (
            "estimated" if merged_estimated else "decoder")
        new_meta[index + 1]["valid"] = not merged_estimated
        new_meta[index + 1]["merged_from"] = removed_meta.get("id")
        merged_into = new_meta[index + 1].get("id")
    del new_laps[index]
    del new_meta[index]
    return {
        "laps": new_laps,
        "meta": new_meta,
        "removed_ms": removed_ms,
        "removed_last": removed_last,
        "removed_id": removed_meta.get("id"),
        "merged_into": merged_into,
    }


def lap_warnings(laps: list, meta: list, reviewed_ids=()) -> list:
    """Return suspicious real laps using one median over the driver's laps.

    Estimated/synthetic laps never trigger a warning.  ``reviewed_ids`` may
    contain any id type; comparison is textual so API payloads round-trip.
    """
    reviewed = {str(value) for value in (reviewed_ids or ())}
    real = []
    for index, lap_ms in enumerate(laps):
        item = meta[index] if index < len(meta) and isinstance(meta[index], dict) else {}
        if str(item.get("source") or "decoder") in SYNTHETIC_SOURCES:
            continue
        value = _int_ms(lap_ms)
        if value is not None:
            real.append((index, value, item.get("id")))
    if len(real) < SUSPICIOUS_MIN_LAPS:
        return []
    median = statistics.median([ms for _, ms, _ in real])
    if median <= 0:
        return []
    warnings = []
    for index, ms, lap_id in real:
        kind = None
        if ms > median * SUSPICIOUS_LONG_RATIO:
            kind = "long"
        elif ms < median * SUSPICIOUS_SHORT_RATIO:
            kind = "short"
        if not kind:
            continue
        key = str(lap_id)
        warnings.append({
            "index": index,
            "lap": index + 1,
            "lap_id": key,
            "lap_ms": ms,
            "median_ms": int(round(median)),
            "kind": kind,
            "reviewed": key in reviewed,
        })
    return warnings


def _race_time_ms(driver):
    """Race time to the driver's last crossing/finish, or ``None``.

    Grid races share the GO origin. Staggered races use each driver's first
    passing. Old archives do not have ``result_origin_ts`` and fall back to the
    stored lap sum below, preserving their historical numbers.
    """
    origin = driver.get('result_origin_ts')
    if origin is None or driver.get('first_decoder_ts') is None:
        return None
    end = driver.get('finish_decoder_ts')
    if end is None:
        end = driver.get('last_race_crossing_ts')
    if end is None:
        end = driver.get('last_decoder_ts')
    if end is None:
        return None
    return max(0, end - origin)


def _lap_meta(driver, count):
    raw = driver.get('lap_meta')
    if not isinstance(raw, list) or len(raw) != count:
        raw = []
    out = []
    for i in range(count):
        item = raw[i] if i < len(raw) and isinstance(raw[i], dict) else {}
        source = str(item.get('source') or 'decoder')
        if source in SYNTHETIC_SOURCES:
            source = 'estimated'
        elif source == 'merged':
            source = 'decoder'
        out.append(dict(item, source=source, id=item.get('id', i + 1)))
    return out


def _real_laps(laps, meta):
    return [ms for ms, item in zip(laps, meta)
            if item.get('source') not in SYNTHETIC_SOURCES]


def _best_consecutive(values, real_flags, size):
    best = None
    window = []
    for ms, real in zip(values, real_flags):
        if not real:
            window = []
            continue
        window.append(ms)
        if len(window) > size:
            window.pop(0)
        if len(window) == size:
            average = sum(window) / size
            if best is None or average < best:
                best = average
    return best


def canonical_status(raw, *, started, finished=False, eligible=False,
                     target="laps", live=False):
    """Return the single canonical result status for a driver.

    - ``DNS``: the driver never started.
    - ``LIVE``: only while the session is still running and the driver has
      not finished.
    - Time-target sessions never produce ``DNF``: every starter is ``FIN``
      when they meet the minimum real laps for the ranking, otherwise
      ``DNQ``.  This also applies when the operator stops the session early.
    - Lap-target sessions keep ``DNF`` for a starter without a finish.
    - ``DSQ`` is preserved here; Event scoring folds it into ``DNQ``.
    """
    status = str(raw or '').upper()
    if status == 'NC':
        status = ''
    if status == 'DSQ':
        return 'DSQ'
    if status == 'DNS':
        return 'DNS'
    if not started:
        return '' if live else 'DNS'
    if live and not finished:
        return 'LIVE'
    if status == 'FIN' or finished:
        return 'FIN' if eligible else 'DNQ'
    if status == 'DNQ':
        return 'DNQ'
    if str(target or 'laps').lower() == 'time':
        return 'FIN' if eligible else 'DNQ'
    return 'DNF' if eligible else 'DNQ'


def result_rows(drivers, cfg, live=False):
    rank = cfg.get('rank', 'result')
    rank = RANK_ALIASES.get(rank, rank)
    if rank not in RANK_MIN_LAPS:
        rank = 'result'
    minimum_laps = RANK_MIN_LAPS.get(rank, 1)
    # Missing target keeps the lap-target contract (legacy tests/archives);
    # RaceEngine always normalizes cfg with the explicit target.
    target = str(cfg.get('target') or 'laps').lower()
    rows = []
    for i, source in enumerate(drivers):
        d = dict(source)
        laps = list(d.get('laps') or [])
        raw_status = str(d.get('result_status') or d.get('status') or '').upper()
        finished = d.get('finish_decoder_ts') is not None
        # RaceEngine stores only completed laps. The first grid crossing is
        # kept as a baseline and is never appended to ``laps``, so removing
        # another element here would incorrectly discard the driver's first
        # measured lap.
        meta = _lap_meta(d, len(laps))
        real_flags = [item.get('source') not in SYNTHETIC_SOURCES for item in meta]
        real = [ms for ms, flag in zip(laps, real_flags) if flag]
        ordered = sorted(real)
        mean = statistics.mean(real) if real else None
        sigma = statistics.pstdev(real) if real else None
        speeds = [p['speed_kmh'] for p in d.get('passings', []) if p.get('speed_kmh') is not None]
        race_ms = _race_time_ms(d)
        total_ms = race_ms if race_ms is not None else (sum(laps) if laps else None)
        eligible = len(real) >= minimum_laps
        # A DNS placeholder from a time deadline has finish_decoder_ts set but
        # no first_decoder_ts/laps, so finish_decoder_ts alone never proves a
        # start.
        started_evidence = (d.get('first_decoder_ts') is not None or bool(laps)
                            or raw_status in ('FIN', 'DNF', 'DNQ', 'LIVE'))
        status = canonical_status(raw_status, started=started_evidence,
                                  finished=finished, eligible=eligible,
                                  target=target, live=live)
        started = status not in ('DNS', '') or bool(laps)
        classified = status in ('FIN', 'DNF', 'LIVE') and eligible
        d.update(no=d.get('no', i+1), n_lap=len(laps), real_laps=len(real),
                 synthetic_laps=len(laps) - len(real), lap_meta=meta,
                 total_ms=total_ms, race_time_ms=race_ms,
                 best_ms=min(real) if real else None, rata_ms=mean, sigma_ms=sigma,
                 terakhir_ms=laps[-1] if laps else None,
                 top3_ms=statistics.mean(ordered[:3]) if len(real) >= 3 else None,
                 top5_ms=statistics.mean(ordered[:5]) if len(real) >= 5 else None,
                 consecutive_ms=_best_consecutive(laps, real_flags, 3),
                 consecutive5_ms=_best_consecutive(laps, real_flags, 5),
                 p80_ms=statistics.mean(ordered[:math.ceil(len(real)*.8)]) if real else None,
                 consistency=round(max(0, 1-sigma/mean)*100, 1) if mean else None,
                 top_speed_kmh=max(speeds) if speeds else None,
                 average_speed_kmh=round(statistics.mean(speeds), 2) if speeds else None,
                 kmh=None, result_status=status, classified=classified,
                 classification=('DNQ' if status == 'DNQ' else
                                 (status if status in ('DNF', 'DSQ', 'LIVE') else
                                  ('FIN' if classified else 'NC'))),
                 started=started, minimum_laps=minimum_laps,
                 rank_mode=rank)
        if not classified:
            score = [0 if status != 'DNS' else 1, -len(laps),
                     total_ms if total_ms is not None else float('inf')]
        elif rank == 'position':
            # Legacy archives only: position uses the shared decoder clock,
            # never packet arrival order or each driver's personal elapsed time.
            crossing = d.get('last_race_crossing_ts', d.get('last_decoder_ts'))
            score = [-len(laps), crossing if crossing is not None else float('inf')]
        else:
            field = {'best': 'best_ms', 'top3': 'top3_ms', 'top5': 'top5_ms',
                     'consecutive3': 'consecutive_ms',
                     'consecutive5': 'consecutive5_ms'}.get(rank)
            score = [d[field] if d[field] is not None else float('inf')] if field else [
                -len(laps), total_ms if total_ms is not None else float('inf')]
        d['_score'] = [0 if classified else 1] + score + [
            d.get('last_decoder_ts') if d.get('last_decoder_ts') is not None else float('inf'),
            d['no']]
        rows.append(d)
    rows.sort(key=lambda d: d['_score'])
    for i, d in enumerate(rows):
        d.pop('_score')
        d['pos'] = i + 1
        d['change'] = d['no'] - d['pos']
        d['gap_leader'] = gap(d, rows[0], cfg)
        d['gap_previous'] = gap(d, rows[i-1], cfg) if i else None
    return rows


def gap(driver, ahead, cfg=None):
    if (driver is ahead or not driver['n_lap'] or not ahead['n_lap']
            or not driver.get('classified', True) or not ahead.get('classified', True)):
        return None
    if driver['n_lap'] != ahead['n_lap']:
        return {'laps': ahead['n_lap'] - driver['n_lap']}
    rank = (cfg or {}).get('rank')
    rank = RANK_ALIASES.get(rank, rank)
    if rank == 'position':
        at = driver.get('last_race_crossing_ts', driver.get('last_decoder_ts'))
        before = ahead.get('last_race_crossing_ts', ahead.get('last_decoder_ts'))
        if at is not None and before is not None:
            return {'ms': at - before}
    if driver.get('total_ms') is None or ahead.get('total_ms') is None:
        return None
    return {'ms': driver['total_ms'] - ahead['total_ms']}


def chart_data(drivers, cfg=None):
    n = max((len(d.get('laps', [])) for d in drivers), default=0)
    cumul = [[sum(d['laps'][:j+1]) for j in range(len(d.get('laps', []))) ] for d in drivers]
    rank = (cfg or {}).get('rank', 'result')
    if rank == 'position' and (cfg or {}).get('start_mode') == 'grid':
        crossings = [[p.get('decoder_timecode') for p in d.get('passings', [])
                      if not p.get('origin') and p.get('lap_ms') is not None]
                     for d in drivers]
        # Use one shared clock only when every participant has the original
        # crossing data. Older archives fall back together to elapsed time.
        if all(len(times) == len(d.get('laps', [])) and all(t is not None for t in times)
               for d, times in zip(drivers, crossings)):
            cumul = crossings
    elif rank in ('result', 'lapsTime') and drivers:
        origins = [d.get('result_origin_ts') for d in drivers]
        if all(origin is not None and d.get('first_decoder_ts') is not None
               for origin, d in zip(origins, drivers)):
            cumul = [[origin + sum(d['laps'][:j+1]) for j in range(len(d.get('laps', [])))]
                     for origin, d in zip(origins, drivers)]
    positions = [[] for _ in drivers]
    gaps = [[] for _ in drivers]
    for lap in range(n):
        racers = sorted((times[lap], i) for i, times in enumerate(cumul) if len(times) > lap)
        for pos, (total, i) in enumerate(racers, 1):
            positions[i].append([lap+1, pos])
            gaps[i].append([lap+1, (total-racers[0][0])/1000])
    return {'positions': positions, 'gaps': gaps}
