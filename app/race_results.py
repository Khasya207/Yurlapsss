"""Shared statistics for race results.

The first valid crossing is an origin and is not stored in ``laps``. The
statistics below therefore operate on all values in ``laps`` for both start
modes.
"""
import math
import statistics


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


def result_rows(drivers, cfg):
    rows = []
    for i, source in enumerate(drivers):
        d = dict(source)
        laps = d.get('laps') or []
        # RaceEngine stores only completed laps.  The first grid crossing is
        # kept as a baseline and is never appended to ``laps``, so removing
        # another element here would incorrectly discard the driver's first
        # measured lap.
        full = laps
        ordered = sorted(full)
        mean = statistics.mean(full) if full else None
        sigma = statistics.pstdev(full) if full else None
        speeds = [p['speed_kmh'] for p in d.get('passings', []) if p.get('speed_kmh') is not None]
        race_ms = _race_time_ms(d)
        total_ms = race_ms if race_ms is not None else (sum(laps) if laps else None)
        d.update(no=d.get('no', i+1), n_lap=len(laps), total_ms=total_ms,
                 race_time_ms=race_ms,
                 best_ms=min(full) if full else None, rata_ms=mean, sigma_ms=sigma,
                 terakhir_ms=laps[-1] if laps else None,
                 top3_ms=statistics.mean(ordered[:3]) if len(full)>=3 else None,
                 consecutive_ms=min((sum(full[j:j+3])/3 for j in range(len(full)-2)),default=None),
                 p80_ms=statistics.mean(ordered[:math.ceil(len(full)*.8)]) if full else None,
                 consistency=round(max(0,1-sigma/mean)*100,1) if mean else None,
                 top_speed_kmh=max(speeds) if speeds else None,
                 average_speed_kmh=round(statistics.mean(speeds),2) if speeds else None, kmh=None)
        rank = cfg.get('rank', 'result')
        if rank == 'position':
            # Legacy archives only: position uses the shared decoder clock,
            # never packet arrival order or each driver's personal elapsed time.
            crossing = d.get('last_race_crossing_ts', d.get('last_decoder_ts'))
            score = [-len(laps), crossing if crossing is not None else float('inf')]
        else:
            field={'best':'best_ms','top3':'top3_ms','consecutive':'consecutive_ms'}.get(rank)
            score=[d[field] if d[field] is not None else float('inf')] if field else [
                -len(laps), total_ms if total_ms is not None else float('inf')]
        d['_score']=score+[d.get('last_decoder_ts') if d.get('last_decoder_ts') is not None else float('inf'),d['no']]
        rows.append(d)
    rows.sort(key=lambda d:d['_score'])
    for i,d in enumerate(rows):
        d.pop('_score');d['pos']=i+1;d['change']=d['no']-d['pos']
        d['gap_leader']=gap(d,rows[0],cfg);d['gap_previous']=gap(d,rows[i-1],cfg) if i else None
    return rows


def gap(driver,ahead,cfg=None):
    if driver is ahead or not driver['n_lap'] or not ahead['n_lap']:return None
    if driver['n_lap']!=ahead['n_lap']:return {'laps':ahead['n_lap']-driver['n_lap']}
    if (cfg or {}).get('rank') == 'position':
        at = driver.get('last_race_crossing_ts', driver.get('last_decoder_ts'))
        before = ahead.get('last_race_crossing_ts', ahead.get('last_decoder_ts'))
        if at is not None and before is not None:
            return {'ms':at-before}
    if driver.get('total_ms') is None or ahead.get('total_ms') is None:
        return None
    return {'ms':driver['total_ms']-ahead['total_ms']}


def chart_data(drivers, cfg=None):
    n=max((len(d.get('laps',[])) for d in drivers),default=0)
    cumul=[[sum(d['laps'][:j+1]) for j in range(len(d.get('laps',[])))] for d in drivers]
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
    positions=[[] for _ in drivers];gaps=[[] for _ in drivers]
    for lap in range(n):
        racers=sorted((times[lap],i) for i,times in enumerate(cumul) if len(times)>lap)
        for pos,(total,i) in enumerate(racers,1):
            positions[i].append([lap+1,pos]);gaps[i].append([lap+1,(total-racers[0][0])/1000])
    return {'positions':positions,'gaps':gaps}
