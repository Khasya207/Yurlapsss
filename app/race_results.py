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


def _inferred_status(driver, laps, live=False):
    status = str(driver.get('result_status') or '').upper()
    if status in ('FIN', 'DNF', 'DNS', 'DSQ', 'DNQ', 'LIVE'):
        return status
    started = driver.get('first_decoder_ts') is not None or bool(laps)
    if not started:
        return '' if live else 'DNS'
    if driver.get('finish_decoder_ts') is not None:
        return 'FIN'
    # A lap only proves the driver started; FIN requires a finish crossing.
    # Live snapshots expose LIVE while the driver is still on track.
    return 'LIVE' if live else 'DNF'


def result_rows(drivers, cfg, live=False):
    rank = cfg.get('rank', 'result')
    rank = RANK_ALIASES.get(rank, rank)
    if rank not in RANK_MIN_LAPS:
        rank = 'result'
    minimum_laps = RANK_MIN_LAPS.get(rank, 1)
    rows = []
    for i, source in enumerate(drivers):
        d = dict(source)
        laps = list(d.get('laps') or [])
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
        status = _inferred_status(d, laps, live=live)
        started = status not in ('DNS', '') or bool(laps)
        eligible = len(real) >= minimum_laps
        # DNQ: the driver started but does not have enough real laps for the
        # chosen ranking. DNF with enough laps stays classified (and scores).
        if status in ('FIN', 'DNF') and not eligible:
            status = 'DNQ'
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
