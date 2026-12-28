"""Regression coverage for decoder -> race -> archive -> PDF."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app.club import ClubStore
from app.race import kmh
from app.race_results import result_rows
from app.config import Config
from app.engine import Engine
from app.decoder import DecoderClient
from app.webapp import AppContext, EventBus
from app.race_config import normalize

class OfflineRaceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        env=patch.dict(os.environ,{'YURLAPS_DATA':self.temp.name});env.start();self.addCleanup(env.stop)
        self.store=ClubStore(Path(self.temp.name)/'club.sqlite3');self.addCleanup(self.store._conn.close)
        for mid,tp in [('Alpha',11),('Beta',22)]:
            self.store.save_member({'id':mid,'name':mid,'transponder':[tp]})
        self.store.save_track({'id':'test-track','name':'Test Track','active':True,
                               'loop_width_m':.3,'min_lap_ms':1500})
        self.engine=Engine(Config());self.ctx=AppContext(self.engine.cfg,self.engine,None,EventBus())
        self.ctx._club=self.store;self.race=self.ctx.race;self.decoder=DecoderClient(self.engine,'inproc://test')
        self.race.set_peserta([{'member_id':'Alpha','transponder':11},
                              {'member_id':'Beta','transponder':22}])
        self.race.set_cfg({'target':'laps','value':3,'start_mode':'grid','cd':5})

    def status(self,ts):self.decoder._dispatch_message(f'S {ts} -41.25 5.08 77 52')
    def passing(self,ts,tp=11,duration=90000):self.decoder._dispatch_message(f'P {ts} YUL {tp} -35.5 64 {duration}')
    def go(self):
        self.status(10000)
        self.race.mulai()
        # The helper tests race behaviour, not the countdown wall clock.
        self.race._go_due = 0
        self.race.go()
        self.assertEqual(self.race.status, 'live')

    def test_unknown_transponder_is_logged_without_registration(self):
        self.passing(10001,99999)
        self.assertEqual(self.engine.pass_log[-1]['transponder_id'],99999)
        self.assertEqual(self.race.log[0]['hit_count'],64)
        self.assertEqual(len(self.store.members()),2)

    def test_two_cars_require_explicit_choice_and_cannot_swap_owner(self):
        self.store.save_member({'id':'Alpha','name':'Alpha','transponder':[11,33]})
        with self.assertRaisesRegex(ValueError, 'Pilih mobil'):
            self.race.set_peserta([{'member_id':'Alpha'}])
        with self.assertRaisesRegex(ValueError, 'tidak terdaftar'):
            self.race.set_peserta([{'member_id':'Alpha','transponder':22}])
        selected = self.race.set_peserta([{'member_id':'Alpha','transponder':33}])
        self.assertEqual(selected[0]['transponder'],33)
        self.assertEqual(selected[0]['name'],'Alpha')

    def test_decoder_reaches_race_using_timestamp_not_arrival_time(self):
        self.go();self.passing(11000);self.passing(21234)
        self.assertEqual(self.race.peserta[0]['laps'],[10234])
        self.assertEqual(self.race.klasemen()[0]['best_ms'],10234)
        self.assertEqual(self.race.klasemen()[0]['top_speed_kmh'],12)

    def test_arrival_order_does_not_choose_winner(self):
        self.go();self.passing(12000,11);self.passing(11500,22)
        self.assertEqual(self.race.klasemen()[0]['transponder'],22)
        self.passing(22000,11);self.passing(21500,22)
        rows=self.race.klasemen()
        self.assertEqual(rows[0]['transponder'],22)
        self.assertEqual(rows[1]['gap_leader'],{'ms':500})

    def test_duplicates_and_old_packets_do_not_shift_baseline(self):
        self.go()
        for t in [11000,21000,21000,19000,21100,31000]:self.passing(t)
        self.assertEqual(self.race.peserta[0]['laps'],[10000,10000])
        self.decoder._dispatch_message('P nope YUL 11 -30 20 90000')
        self.assertEqual(self.decoder.rx_counts['bad'],1)

    def test_staggered_first_passing_is_zero(self):
        self.race.set_cfg({'start_mode':'staggered'});self.go();self.passing(11000);self.passing(22000)
        self.assertEqual(self.race.peserta[0]['laps'],[11000])

    def test_staggered_lap_forces_all_laps_and_finishes_each_driver(self):
        cfg=self.race.set_cfg({'target':'laps','value':1,'start_mode':'staggered',
                               'lap_finish_mode':'current_lap'})
        self.assertEqual(cfg['lap_finish_mode'],'all_laps')
        self.go()
        alpha,beta=self.race.peserta
        # Both drivers can be on track at once. Each first passing opens that
        # driver's own clock, and neither pass is rejected.
        self.passing(11000,22)
        self.assertEqual(beta['first_decoder_ts'],11000)
        self.passing(12000,11)
        self.assertEqual(alpha['first_decoder_ts'],12000)
        self.passing(21000,22)
        self.assertEqual(beta['laps'],[10000])
        self.assertIsNotNone(beta['finish_decoder_ts'])
        self.assertEqual(alpha['laps'],[])
        self.assertEqual(self.race.status,'live')
        self.passing(22000,11)
        self.assertEqual(alpha['laps'],[10000])
        self.assertIsNotNone(alpha['finish_decoder_ts'])
        self.assertEqual(self.race.status,'done')
        self.assertFalse(any((e.get('alasan') or '').startswith('Bukan driver aktif')
                             for e in self.race.log))
        rows={row['uid']:row for row in self.race.klasemen()}
        self.assertEqual(rows[alpha['uid']]['result_status'],'FIN')
        self.assertEqual(rows[beta['uid']]['result_status'],'FIN')

    def test_manual_stop_labels_started_but_insufficient_laps_dnq(self):
        self.go();self.passing(11000,11);self.passing(12000,22)
        self.race.selesai()
        rows={row['transponder']:row for row in self.race.klasemen()}
        self.assertEqual(rows[11]['result_status'],'DNQ')
        self.assertEqual(rows[22]['result_status'],'DNQ')

    def test_live_laps_are_not_fin_before_a_finish_crossing(self):
        # A completed lap only proves the driver started. FIN is reserved for
        # an actual finish crossing; live rows expose LIVE instead.
        live_rows = result_rows([{'name':'A','no':1,'first_decoder_ts':1000,
                                  'laps':[10000]}], {'rank':'result'}, live=True)
        self.assertEqual(live_rows[0]['result_status'],'LIVE')
        self.assertEqual(live_rows[0]['classification'],'LIVE')
        final_rows = result_rows([{'name':'A','no':1,'first_decoder_ts':1000,
                                   'laps':[10000]}], {'rank':'result'})
        self.assertEqual(final_rows[0]['result_status'],'DNF')
        self.assertEqual(final_rows[0]['classification'],'DNF')

        self.race.set_cfg({'target':'laps','value':2,'lap_finish_mode':'all_laps'})
        self.go()
        self.passing(11000,11)   # baseline
        self.passing(21000,11)   # lap 1
        row = {r['transponder']:r for r in self.race.klasemen()}[11]
        self.assertIsNone(row['finish_decoder_ts'])
        self.assertEqual(row['result_status'],'LIVE')
        self.passing(31000,11)   # lap 2 + finish
        row = {r['transponder']:r for r in self.race.klasemen()}[11]
        self.assertIsNotNone(row['finish_decoder_ts'])
        self.assertEqual(row['result_status'],'FIN')

    def test_decoder_restart_keeps_race_live_without_cross_boundary_lap(self):
        self.go();self.passing(11000);self.status(22000);self.status(100);self.passing(200)
        self.assertEqual(self.race.status,'live')
        self.assertEqual(self.race.peserta[0]['laps'],[])

    def test_race_can_start_without_decoder_status(self):
        self.race.mulai()
        self.race._go_due = 0
        self.race.go()
        self.assertEqual(self.race.status, 'live')

    def test_speed_is_passing_duration_and_cable_spacing(self):
        self.assertEqual(kmh(.3,90000),12)
        self.assertEqual(kmh(.5,100000),18)
        for w,d in [(None,90000),(.3,0),(.3,-1),(0,90000),(float('nan'),90000)]:self.assertIsNone(kmh(w,d))

    def test_active_track_controls_minimum_lap_time(self):
        track = self.store.tracks()[0]
        self.store.save_track({"id": track["id"], "name": track["name"],
                               "loop_width_m": .3, "min_lap_s": 2.5, "active": True})
        fresh = __import__("app.race", fromlist=["RaceEngine"]).RaceEngine(self.store)
        self.assertEqual(fresh.track_id, track["id"])
        self.assertEqual(fresh.cfg["min_lap_ms"], 2500)

    def test_archive_preserves_raw_timing_speed_and_track_snapshot(self):
        self.go();self.passing(11000,duration=90000);self.passing(21000,duration=60000)
        self.race.selesai();info=self.race.simpan('Offline final')
        store=ClubStore(self.store.path)
        try:
            race=store.race(info['id']);driver=race['drivers'][0]
            self.assertEqual(driver['top_speed_kmh'],18)
            self.assertEqual(driver['average_speed_kmh'],15)
            self.assertEqual(driver['passings'][1]['decoder_timecode'],21000)
            self.assertEqual(driver['passings'][1]['pass_duration_us'],60000)
            self.assertEqual(race['loop_width_m'],.3)
            self.assertEqual(race['start_decoder_ts'],10000)
            self.assertEqual(race['sync'],'belum')
        finally:store._conn.close()

    def test_manual_member_and_duplicate_id_validation(self):
        m=self.store.save_member({'name':'Manual','transponder':'0, 999'})
        self.assertEqual(m['transponder'],[0,999])
        self.assertEqual(self.store.member_for_transponder(999)['id'],m['id'])
        with self.assertRaises(ValueError):self.store.save_member({'name':'Duplicate','transponder':[11]})
        with self.assertRaises(ValueError):self.race.set_peserta([{'transponder':11},{'transponder':11}])

    def test_legacy_length_is_not_reinterpreted_as_loop_width(self):
        track=self.store.save_track({'name':'Legacy','width_m':42})
        self.assertIsNone(track['loop_width_m'])

    def test_pace_uses_every_completed_lap_without_dropping_another_baseline(self):
        d=result_rows([{'name':'A','laps':[10000,11000,12000,20000]}],{'start_mode':'grid'})[0]
        self.assertEqual(d['total_ms'],53000)
        self.assertEqual(d['best_ms'],10000)
        self.assertEqual(d['top3_ms'],11000)
        self.assertEqual(d['consecutive_ms'],11000)
        self.assertEqual(d['p80_ms'],13250)

    def test_import_is_atomic_and_does_not_overwrite_manual_members(self):
        with self.assertRaises(ValueError):
            self.store.import_members([{'id':'remote1','name':'Imported','transponder':[333]},
                                       {'id':'remote2','name':'Conflict','transponder':[11]}])
        self.assertEqual(len(self.store.members()),2)
        self.assertIsNone(self.store.member_for_transponder(333))
        self.store.import_members([{'id':'remote1','name':'Imported','transponder':[333]}])
        self.assertEqual(self.store.member_for_transponder(333)['source'],'website')
        self.store.save_member({'id':'web-remote1','name':'Edited offline','transponder':[333]})
        self.assertEqual(self.store.member_for_transponder(333)['name'],'Edited offline')

    def test_time_target_waits_for_current_lap_then_finishes(self):
        self.race.set_cfg({'target':'time','value':10});self.go();self.passing(11000)
        self.status(20000);self.race.cek_waktu()
        self.assertEqual(self.race.status,'live')
        self.assertIsNone(self.race.peserta[0]['finish_decoder_ts'])
        # Beta never started before the deadline: DNS, and does not block GO.
        self.assertIsNotNone(self.race.peserta[1]['finish_decoder_ts'])
        self.passing(22000)
        self.assertEqual(self.race.status,'done')
        self.assertEqual(self.race.peserta[0]['laps'],[11000])
        self.assertEqual(self.race.peserta[0]['finish_decoder_ts'],22000)
        saved=self.store.race(self.race.simpan()['id'])
        self.assertEqual(saved['drivers'][1]['result_status'],'DNS')

    def test_time_target_keeps_race_live_until_every_started_driver_crosses(self):
        self.race.set_cfg({'target':'time','value':10});self.go()
        self.passing(11000,11);self.passing(12000,22)
        self.status(20000);self.race.cek_waktu()
        self.assertEqual(self.race.status,'live')
        self.passing(22000,11)
        self.assertEqual(self.race.status,'live')
        self.passing(23000,22)
        self.assertEqual(self.race.status,'done')
        rows=self.race.klasemen()
        self.assertEqual([d['transponder'] for d in rows],[11,22])
        self.assertEqual([d['n_lap'] for d in rows],[1,1])

    def test_each_grid_driver_completes_own_target_in_all_laps_mode(self):
        self.race.set_cfg({'target':'laps','value':2,'lap_finish_mode':'all_laps'});self.go()
        for ts,tp in [(11000,11),(12000,22),(21000,11),(31000,11)]:self.passing(ts,tp)
        self.assertEqual(self.race.status,'live')
        self.assertEqual(self.race.peserta[0]['finish_decoder_ts'],31000)
        self.passing(32000,22);self.passing(42000,22)
        self.assertEqual(self.race.status,'done')
        self.assertEqual([d['transponder'] for d in self.race.klasemen()],[11,22])
        self.passing(43000,11)
        self.assertEqual(self.race.log[0]['status'],'finished')
        self.assertEqual(len(self.race.peserta[0]['laps']),2)

    def test_current_lap_finish_stops_trailing_drivers_after_one_more_lap(self):
        self.race.set_cfg({'target':'laps','value':3,'lap_finish_mode':'current_lap'});self.go()
        self.passing(11000,11);self.passing(11500,22)
        for ts in (13000,15000,17000):self.passing(ts,11)
        self.assertEqual(self.race.status,'live')
        self.assertIsNotNone(self.race.peserta[0]['finish_decoder_ts'])
        self.assertEqual(self.race.peserta[1]['finish_at_lap'],1)
        self.passing(23000,22)
        self.assertEqual(self.race.status,'done')
        rows=self.race.klasemen()
        self.assertEqual([d['n_lap'] for d in rows],[3,1])
        self.assertEqual(rows[1]['gap_leader'],{'laps':2})

    def test_delayed_finish_packets_rank_by_global_timestamp(self):
        self.race.set_cfg({'value':1});self.go()
        self.passing(11000,11);self.passing(12000,22)
        self.passing(22000,11);self.passing(21000,22)
        self.assertEqual([d['transponder'] for d in self.race.klasemen()],[22,11])

    def test_grid_result_total_includes_go_to_first_crossing(self):
        self.race.set_cfg({'value':1,'rank':'result'});self.go()
        self.passing(11000,11);self.passing(15000,22)
        self.passing(21000,11);self.passing(22000,22)
        rows=self.race.klasemen()
        self.assertEqual(rows[0]['transponder'],11)
        self.assertEqual(rows[0]['total_ms'],11000)
        self.assertEqual(rows[1]['total_ms'],12000)
        self.assertEqual(rows[1]['gap_leader'],{'ms':1000})

    def test_grid_time_cannot_start_an_unstarted_driver_after_deadline(self):
        self.race.set_cfg({'target':'time','value':10});self.go()
        self.passing(21000,11)
        self.assertIsNone(self.race.peserta[0]['first_decoder_ts'])
        self.assertEqual(self.race.log[0]['status'],'finished')

    def test_staggered_time_deadlines_are_per_driver_and_wait_for_current_lap(self):
        self.race.set_cfg({'start_mode':'staggered','stagger_mode':'auto',
                           'target':'time','value':10});self.go()
        self.passing(11000,11);self.passing(16000,22)
        self.status(21000);self.race.cek_waktu()
        self.assertEqual(self.race.status,'live')
        self.assertIsNone(self.race.peserta[0]['finish_decoder_ts'])
        self.assertTrue(self.race.peserta[0]['time_due'])
        self.assertIsNone(self.race.peserta[1]['finish_decoder_ts'])
        self.passing(22000,11)
        self.status(26000);self.race.cek_waktu()
        self.assertEqual(self.race.status,'live')
        self.assertIsNotNone(self.race.peserta[0]['finish_decoder_ts'])
        self.assertIsNone(self.race.peserta[1]['finish_decoder_ts'])
        self.passing(27000,22)
        self.assertEqual(self.race.status,'done')
        self.assertEqual(len([e for e in self.race.events if e['kind']=='driver_finish']),2)

    def test_staggered_auto_calls_use_wall_clock_not_decoder_start(self):
        self.race.set_cfg({'start_mode':'staggered','stagger_mode':'auto','stagger_gap_ms':3000});self.go()
        self.assertEqual([e['transponder'] for e in self.race.events if e['kind']=='stagger_call'],[11])
        with patch('app.race.time.monotonic',return_value=self.race.mulai_mono+3.1):
            self.race.cek_waktu()
        self.assertEqual([e['transponder'] for e in self.race.events if e['kind']=='stagger_call'],[11,22])
        self.assertTrue(all(p['first_decoder_ts'] is None for p in self.race.peserta))

    def test_countdown_random_go_contract(self):
        with patch('app.race.time.monotonic',return_value=100),patch('app.race.random.uniform') as uni:
            self.status(10000);self.race.set_cfg({'cd':5,'random_go':False});self.race.mulai()
        uni.assert_not_called()
        self.assertEqual(self.race._go_due,100+5*1.5)
        for wall,value in [(100,5),(101.5,4),(103,3),(104.5,2),(106,1),(107.4,1)]:
            with patch('app.race.time.monotonic',return_value=wall):
                self.race.cek_waktu()
                self.assertEqual(self.race.status,'countdown')
                self.assertEqual(self.race.snapshot()['countdown_value'],value)
        with patch('app.race.time.monotonic',return_value=107.5):
            self.race.cek_waktu()
        self.assertEqual(self.race.status,'live')
        self.assertEqual([e['value'] for e in self.race.events if e['kind']=='countdown'],[5,4,3,2,1])

    def test_random_go_adds_1500_to_3000_ms_after_number_one(self):
        with patch('app.race.time.monotonic',return_value=100),patch('app.race.random.uniform',return_value=2.75) as uni:
            self.status(10000);self.race.set_cfg({'cd':5,'random_go':True});self.race.mulai()
        uni.assert_called_once_with(1.5,3.0)
        self.assertEqual(self.race._go_due,100+4*1.5+2.75)

    def test_go_horn_only_for_grid(self):
        def go_event():return next(e for e in reversed(self.race.events) if e['kind']=='go')
        self.go()
        self.assertTrue(go_event()['horn'])
        self.race._clear_session()
        self.race.set_peserta([{'member_id':'Alpha','transponder':11}])
        self.race.set_cfg({'start_mode':'staggered'})
        self.status(20000);self.race.mulai();self.race._go_due=0;self.race.go()
        self.assertFalse(go_event()['horn'])

    def test_time_up_and_remaining_events(self):
        self.race.set_cfg({'target':'time','value':360});self.go()
        self.passing(11000,11);self.passing(12000,22)
        self.status(70000);self.race.cek_waktu()
        self.status(310000);self.race.cek_waktu()
        self.status(340000);self.race.cek_waktu()
        self.status(360000);self.race.cek_waktu()
        self.status(370000);self.race.cek_waktu()
        remaining=[e['threshold_ms'] for e in self.race.events if e['kind']=='time_remaining']
        self.assertEqual(remaining,[300000,60000,30000,10000])
        self.assertEqual(len([e for e in self.race.events if e['kind']=='time_up']),1)
        self.assertEqual(self.race.status,'live')

    def test_staggered_remaining_marks_only_earliest_started_driver(self):
        self.race.set_cfg({'start_mode':'staggered','stagger_mode':'auto',
                           'target':'time','value':120});self.go()
        self.passing(11000,11);self.passing(16000,22)
        self.status(76000);self.race.cek_waktu()
        events=[e for e in self.race.events if e['kind']=='time_remaining']
        self.assertEqual([(e['transponder'] if 'transponder' in e else e['uid'],e['first_started']) for e in events],
                         [(self.race.peserta[0]['uid'],True),(self.race.peserta[1]['uid'],False)])

    def test_decoder_gap_does_not_pause_race(self):
        self.go();self.passing(11000);self.passing(21000)
        seen=self.race.decoder_received_mono
        with patch('app.race.time.monotonic',return_value=seen+4.9):
            self.race.cek_waktu();self.assertEqual(self.race.status,'live')
        with patch('app.race.time.monotonic',return_value=seen+5):
            self.race.cek_waktu();self.assertEqual(self.race.status,'live')
        self.race.observe_clock(40000)
        self.race.catat(11,decoder_ts=41000)
        self.race.catat(11,decoder_ts=51000)
        self.assertEqual(self.race.peserta[0]['laps'],[10000,20000,10000])

    def test_older_status_than_last_passing_is_not_a_decoder_restart(self):
        self.go();self.passing(11000)
        self.status(10500)
        self.assertEqual(self.race.status,'live')
        self.assertEqual(self.race.decoder_ts,11000)

    def test_reset_requires_save_or_discard_and_keeps_results_until_reset(self):
        self.go();self.passing(11000);self.passing(21000);self.race.selesai()
        with self.assertRaises(ValueError):self.race.reset()
        self.race.simpan();self.assertEqual(self.race.peserta[0]['laps'],[10000])
        self.assertTrue(self.race.snapshot()['can_reset'])
        self.race.reset();self.assertEqual(self.race.status,'idle')
        self.assertEqual(self.race.peserta[0]['laps'],[])

    def test_position_change_announces_only_driver_currently_passing(self):
        self.go();self.passing(11000,11);self.passing(12000,22)
        self.passing(21000,22)
        events=[e for e in self.race.events if e['kind']=='position_change']
        self.assertEqual([(e['transponder'],e['position']) for e in events],[(22,1)])
        self.passing(22000,11)
        events=[e for e in self.race.events if e['kind']=='position_change']
        self.assertEqual([(e['transponder'],e['position']) for e in events],[(22,1),(11,2)])

    def test_lap_events_count_all_global_laps_and_only_new_global_records(self):
        self.go();self.passing(11000,11);self.passing(12000,22)
        self.passing(21000,11);self.passing(23000,22);self.passing(30000,11)
        laps=[e for e in self.race.events if e['kind']=='lap']
        best=[e for e in self.race.events if e['kind']=='best_lap']
        self.assertEqual([e['global_lap'] for e in laps],[1,2,3])
        self.assertEqual([e['lap_ms'] for e in best],[10000,9000])
        self.assertEqual(self.race.snapshot()['global_best']['lap_ms'],9000)

    def test_finish_events_include_grid_position_and_final_order(self):
        self.race.set_cfg({'value':1});self.go()
        self.passing(11000,11);self.passing(12000,22)
        self.passing(21000,11);self.passing(22000,22)
        finishes=[e for e in self.race.events if e['kind']=='driver_finish']
        self.assertEqual([e['position'] for e in finishes],[1,2])
        self.assertEqual([e['position'] for e in self.race.events[-1]['results']],[1,2])

    def test_grid_all_laps_non_starter_blocks_auto_end_until_stop(self):
        self.race.set_cfg({'target':'laps','value':1,'lap_finish_mode':'all_laps'});self.go()
        self.passing(11000,11);self.passing(21000,11)
        alpha,beta=self.race.peserta
        self.assertIsNotNone(alpha['finish_decoder_ts'])
        self.assertEqual(self.race.status,'live')
        self.race.selesai()
        rows={row['transponder']:row for row in self.race.klasemen()}
        self.assertEqual(rows[11]['result_status'],'FIN')
        self.assertEqual(rows[22]['result_status'],'DNS')
        self.assertEqual(rows[22]['classification'],'NC')

    def test_zero_start_time_race_waits_for_operator_then_all_dns(self):
        self.race.set_cfg({'target':'time','value':10});self.go()
        self.status(20000);self.race.cek_waktu()
        self.assertEqual(self.race.status,'live')
        self.assertTrue(any(e['kind']=='time_up' for e in self.race.events))
        self.assertIsNone(self.race.peserta[0]['finish_decoder_ts'])
        self.race.selesai()
        rows=self.race.klasemen()
        self.assertEqual([row['result_status'] for row in rows],['DNS','DNS'])
        self.assertEqual([row['classification'] for row in rows],['NC','NC'])

    def test_staggered_time_non_starter_blocks_auto_end_until_stop(self):
        self.race.set_cfg({'target':'time','value':10,'start_mode':'staggered',
                           'stagger_mode':'auto'});self.go()
        self.passing(11000,11);self.passing(21000,11)
        self.status(22000);self.race.cek_waktu()
        alpha,beta=self.race.peserta
        self.assertIsNotNone(alpha['finish_decoder_ts'])
        self.assertIsNone(beta['finish_decoder_ts'])
        self.assertEqual(self.race.status,'live')
        self.race.selesai()
        rows={row['transponder']:row for row in self.race.klasemen()}
        self.assertEqual(rows[11]['result_status'],'FIN')
        self.assertEqual(rows[22]['result_status'],'DNS')

    def test_manual_staggered_times_multiple_drivers_without_lock(self):
        self.race.set_cfg({'start_mode':'staggered'});self.go()
        alpha,beta=self.race.peserta
        # Interleaved crossings: each driver builds a baseline and laps from
        # their own transponder instead of waiting for a global active driver.
        for ts,tp in [(11000,11),(11500,22),(21000,11),(21500,22),(31000,11),(31500,22)]:
            self.passing(ts,tp)
        self.assertEqual(alpha['laps'],[10000,10000])
        self.assertEqual(beta['laps'],[10000,10000])
        self.assertIsNone(alpha['finish_decoder_ts'])
        self.assertIsNone(beta['finish_decoder_ts'])
        # Both may cross on the same decoder timestamp; the clock is per
        # driver, so one crossing must not shadow the other.
        self.passing(41000,11)
        self.passing(41000,22)
        self.assertEqual(alpha['laps'],[10000,10000,10000])
        self.assertEqual(beta['laps'],[10000,10000,9500])
        self.assertEqual(self.race.status,'done')
        snap=self.race.snapshot()
        self.assertNotIn('active_uid',snap)
        self.assertNotIn('can_lock',snap)
        self.assertFalse(any((e.get('alasan') or '').startswith('Bukan driver aktif')
                             for e in self.race.log))

    def test_lap_corrections_split_merge_undo_and_reset_start(self):
        self.race.set_cfg({'target':'laps','value':10});self.go()
        uid=self.race.peserta[0]['uid']
        for ts in (11000,21000,31000,41000,71000):self.passing(ts,11)
        laps=self.race.peserta[0]['laps']
        self.assertEqual(laps,[10000,10000,10000,30000])
        warning=next(w for w in self.race.snapshot()['warnings'] if w['uid']==uid)
        self.assertEqual(warning['kind'],'long')
        self.assertEqual(warning['lap'],4)
        snap=self.race.tinjau_lap(uid,warning['lap_id'])
        reviewed=next(w for w in snap['warnings'] if w['uid']==uid)
        self.assertTrue(reviewed['reviewed'])
        old_id=self.race.peserta[0]['lap_meta'][3]['id']
        # +1 splits the long lap into an estimated lap and a real remainder.
        snap=self.race.koreksi_tambah(uid,index=3)
        driver=next(p for p in snap['peserta'] if p['uid']==uid)
        self.assertEqual(len(driver['laps']),5)
        self.assertEqual(driver['laps'][3],10000)
        self.assertEqual(driver['laps'][4],20000)
        self.assertEqual(driver['lap_meta'][3]['source'],'estimated')
        self.assertNotEqual(driver['lap_meta'][3]['id'],old_id)
        self.assertNotEqual(driver['lap_meta'][4]['id'],old_id)
        self.assertNotEqual(driver['lap_meta'][3]['id'],driver['lap_meta'][4]['id'])
        row=next(r for r in snap['klasemen'] if r['uid']==uid)
        self.assertEqual(row['n_lap'],5)
        self.assertEqual(row['real_laps'],4)
        self.assertEqual(row['synthetic_laps'],1)
        self.assertEqual(row['best_ms'],10000)
        self.assertIsNone(row['consecutive5_ms'])
        # Undo restores the exact pre-correction lap table.
        snap=self.race.undo_koreksi()
        driver=next(p for p in snap['peserta'] if p['uid']==uid)
        self.assertEqual(driver['laps'],[10000,10000,10000,30000])
        # -1 on the last lap removes it and re-anchors the effective clock.
        snap=self.race.koreksi_kurang(uid,index=3)
        driver=next(p for p in snap['peserta'] if p['uid']==uid)
        self.assertEqual(driver['laps'],[10000,10000,10000])
        self.assertEqual(driver['last_race_crossing_ts'],41000)
        row=next(r for r in snap['klasemen'] if r['uid']==uid)
        self.assertEqual(row['total_ms'],31000)
        # -1 in the middle merges the accidental crossing into the next lap.
        snap=self.race.koreksi_kurang(uid,index=1)
        self.assertEqual(next(p for p in snap['peserta'] if p['uid']==uid)['laps'],[10000,20000])
        snap=self.race.reset_start(uid)
        driver=next(p for p in snap['peserta'] if p['uid']==uid)
        self.assertEqual(driver['laps'],[])
        self.assertIsNone(driver['first_decoder_ts'])
        self.race.selesai()
        row=next(r for r in self.race.klasemen() if r['uid']==uid)
        self.assertEqual(row['result_status'],'DNS')
        self.assertEqual(row['classification'],'NC')

    def test_removing_finish_lap_clears_finish_and_reanchors_time(self):
        self.race.set_cfg({'target':'laps','value':2,'lap_finish_mode':'all_laps'});self.go()
        uid=self.race.peserta[0]['uid']
        for ts in (11000,21000,31000):self.passing(ts,11)
        driver=self.race.peserta[0]
        self.assertIsNotNone(driver['finish_decoder_ts'])
        snap=self.race.koreksi_kurang(uid,index=1)
        driver=next(p for p in snap['peserta'] if p['uid']==uid)
        self.assertEqual(driver['laps'],[10000])
        self.assertIsNone(driver['finish_decoder_ts'])
        self.assertEqual(driver['last_race_crossing_ts'],21000)
        self.race.selesai()
        row=next(r for r in self.race.klasemen() if r['uid']==uid)
        self.assertEqual(row['result_status'],'DNF')
        self.assertEqual(row['total_ms'],11000)

    def test_top5_and_consecutive5_rank_only_real_laps(self):
        drivers=[
            {'name':'Five','no':1,'laps':[10000,10000,10000,10000,10000],
             'lap_meta':[{'source':'decoder'},{'source':'decoder'},{'source':'decoder'},
                         {'source':'decoder'},{'source':'decoder'}],'result_status':'FIN'},
            {'name':'Break','no':2,'laps':[5000,5000,5000,5000,5000],
             'lap_meta':[{'source':'decoder'},{'source':'decoder'},{'source':'estimated'},
                         {'source':'decoder'},{'source':'decoder'}],'result_status':'DNF'},
            {'name':'Short','no':3,'laps':[9000,9000],'result_status':'FIN'},
            {'name':'Dns','no':4,'laps':[],'result_status':'DNS'},
        ]
        rows=result_rows(drivers,{'rank':'top5'})
        self.assertEqual(rows[0]['name'],'Five')
        self.assertEqual(rows[0]['top5_ms'],10000)
        self.assertEqual(rows[0]['consecutive5_ms'],10000)
        self.assertTrue(rows[0]['classified'])
        self.assertFalse(rows[1]['classified'])
        self.assertEqual(rows[1]['classification'],'DNQ')
        self.assertEqual(rows[1]['consecutive_ms'],None)
        self.assertEqual(rows[3]['name'],'Dns')
        self.assertEqual(rows[3]['classification'],'NC')
        self.assertIsNone(rows[3]['gap_leader'])
        rows=result_rows(drivers,{'rank':'consecutive5'})
        self.assertEqual(rows[0]['name'],'Five')

    def test_staggered_current_lap_preset_is_forced_to_all_laps(self):
        cfg=self.race.set_cfg({'target':'laps','value':2,'start_mode':'staggered',
                               'lap_finish_mode':'current_lap'})
        self.assertEqual(cfg['lap_finish_mode'],'all_laps')
        with self.assertRaisesRegex(ValueError,'Penilaian'):
            normalize({'rank':'top4'})

    def test_preset_defaults_and_validation(self):
        grid=normalize({'start_mode':'grid'})
        self.assertEqual(grid['rank'],'result')
        self.assertEqual(grid['lap_finish_mode'],'current_lap')
        self.assertFalse(grid['random_go'])
        self.assertEqual(normalize({'start_mode':'staggered'})['rank'],'result')
        self.assertEqual(normalize({'target':'time','value':95})['target_time_ms'],95000)
        self.assertEqual(normalize({'rank':'position'})['rank'],'result')
        self.assertEqual(normalize({'rank':'top5'})['rank'],'top5')
        self.assertEqual(normalize({'rank':'consecutive5'})['rank'],'consecutive5')
        self.assertEqual(normalize({'start_mode':'staggered','target':'laps',
                                    'lap_finish_mode':'current_lap'})['lap_finish_mode'],'all_laps')
        self.assertEqual(normalize({'random_delay_max':3})['random_go'],True)
        self.assertEqual(normalize({'preset_id':'p-1'})['preset_id'],'p-1')
        self.assertIsNone(normalize({})['preset_id'])
        for data in ({'value':0},{'value':1.5},{'cd':4},{'cd':16},{'lap_finish_mode':'nope'},
                     {'stagger_gap_ms':100},{'rank':'nope'}):
            with self.assertRaises(ValueError):normalize(data)

    def test_v11_database_migrates_to_random_go_and_current_lap(self):
        path=Path(self.temp.name)/'legacy11.sqlite3'
        db=sqlite3.connect(path)
        db.execute("PRAGMA journal_mode=WAL")
        # v0.5.9 shipped schema version 11 without random_delay_min/random_go/
        # lap_finish_mode. The migration must add them before save_preset runs.
        db.execute("CREATE TABLE preset (id TEXT PRIMARY KEY,name TEXT NOT NULL,target TEXT DEFAULT 'time',"
                   "value INTEGER DEFAULT 180,rank TEXT DEFAULT 'lapsTime',start_mode TEXT DEFAULT 'grid',"
                   "cd INTEGER DEFAULT 5,sound INTEGER DEFAULT 1,countdown_step_ms INTEGER NOT NULL DEFAULT 1500,"
                   "random_delay_max INTEGER NOT NULL DEFAULT 1,target_time_ms INTEGER,"
                   "finish_current_lap INTEGER NOT NULL DEFAULT 0,stagger_mode TEXT NOT NULL DEFAULT 'manual',"
                   "stagger_gap_ms INTEGER NOT NULL DEFAULT 10000,updated_at REAL)")
        db.execute("INSERT INTO preset(id,name,target,value,rank,start_mode,cd,random_delay_max,updated_at)"
                   " VALUES('old','Old preset','laps',7,'position','grid',3,4,0)")
        db.execute('PRAGMA user_version=11');db.commit();db.close()
        migrated=ClubStore(path)
        try:
            row=migrated.preset('old')
            self.assertEqual(row['rank'],'result')
            self.assertEqual(row['random_go'],1)
            self.assertEqual(row['lap_finish_mode'],'current_lap')
            self.assertEqual(row['cd'],5)
            saved=migrated.save_preset({'id':'old','name':'Renamed','target':'laps','value':7,
                                        'rank':'result','cd':6,'random_go':False,
                                        'lap_finish_mode':'all_laps'})
            self.assertEqual(saved['name'],'Renamed')
            self.assertEqual(saved['random_go'],0)
            self.assertEqual(saved['lap_finish_mode'],'all_laps')
            self.assertEqual(saved['random_delay_max'],2)
            saved=migrated.save_preset({'id':'old','name':'Renamed','target':'laps','value':7,
                                        'rank':'result','cd':6,'random_go':True,
                                        'lap_finish_mode':'current_lap'})
            self.assertEqual(saved['random_delay_max'],3)
        finally:migrated._conn.close()

    def test_v1_database_migration_preserves_members_and_does_not_invent_loop_width(self):
        from app.club import SCHEMA
        path=Path(self.temp.name)/'legacy.sqlite3'
        db=sqlite3.connect(path);db.executescript(SCHEMA)
        db.execute("INSERT INTO track(id,name,width_m) VALUES ('old','Old track',42)")
        db.execute("INSERT INTO member(id,name,transponder) VALUES ('old-member','Existing','[123]')")
        db.execute('PRAGMA user_version=1');db.commit();db.close()
        migrated=ClubStore(path)
        try:
            self.assertEqual(migrated.track('old')['width_m'],42)
            self.assertIsNone(migrated.track('old')['loop_width_m'])
            self.assertEqual(migrated.members()[0]['name'],'Existing')
        finally:migrated._conn.close()

    def test_next_tick_delay_wakes_at_countdown_boundaries_and_go_deadline(self):
        previous=self.race.on_event;self.race.on_event=None
        self.addCleanup(setattr,self.race,'on_event',previous)
        with patch('app.race.time.monotonic',return_value=100):
            self.status(10000)
            self.race.set_cfg({'cd':5,'random_go':False,'start_mode':'grid'})
            snap=self.race.mulai()
        self.assertEqual(snap['status'],'countdown')
        self.assertAlmostEqual(self.race.next_tick_delay(limit=5.0,now=100.0),1.5)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=1.0,now=100.8),0.7)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=0.25,now=100.8),0.25)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=5.0,now=101.5),0.0)
        with patch('app.race.time.monotonic',return_value=101.4):
            self.race.cek_waktu()
        self.assertEqual(self.race.snapshot()['countdown_value'],5)
        with patch('app.race.time.monotonic',return_value=101.5):
            self.race.cek_waktu()
        self.assertEqual(self.race.snapshot()['countdown_value'],4)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=5.0,now=101.5),1.5)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=1.0,now=102.2),0.8)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=1.0,now=102.95),0.05)
        with patch('app.race.time.monotonic',return_value=107.4):
            self.race.cek_waktu()
        self.assertEqual(self.race.snapshot()['countdown_value'],1)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=5.0,now=107.4),0.1)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=1.0,now=107.4),0.1)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=5.0,now=107.6),0.0)
        with patch('app.race.time.monotonic',return_value=107.5):
            self.race.cek_waktu()
        self.assertEqual(self.race.status,'live')
        # Random GO adds extra wait after number one; the boundary remains
        # capped by `limit`, and the exact GO deadline is respected.
        self.race._clear_session()
        with patch('app.race.time.monotonic',return_value=200), \
                patch('app.race.random.uniform',return_value=2.75):
            self.race.set_cfg({'cd':5,'random_go':True,'start_mode':'grid'})
            self.race.mulai()
        self.assertAlmostEqual(self.race._go_due,208.75)
        with patch('app.race.time.monotonic',return_value=208.0):
            self.race.cek_waktu()
        self.assertEqual(self.race.snapshot()['countdown_value'],1)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=1.0,now=208.0),0.75)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=5.0,now=208.0),0.75)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=5.0,now=208.8),0.0)
        with patch('app.race.time.monotonic',return_value=208.75):
            self.race.cek_waktu()
        self.assertEqual(self.race.status,'live')
        self.assertAlmostEqual(self.race.next_tick_delay(limit=5.0,now=208.75),5.0)

    def test_next_tick_delay_wakes_for_staggered_auto_calls_only(self):
        previous=self.race.on_event;self.race.on_event=None
        self.addCleanup(setattr,self.race,'on_event',previous)
        self.assertEqual(self.race.next_tick_delay(limit=1.0,now=0.0),1.0)
        self.assertEqual(self.race.next_tick_delay(limit=0.25,now=0.0),0.25)
        self.assertEqual(self.race.next_tick_delay(limit=-1.0,now=0.0),0.0)
        self.race._clear_session()
        self.race.set_cfg({'start_mode':'staggered','stagger_mode':'auto',
                           'stagger_gap_ms':2000,'cd':5,'random_go':False})
        with patch('app.race.time.monotonic',return_value=100):
            self.status(10000);self.race.mulai()
        with patch('app.race.time.monotonic',return_value=107.5):
            self.race.cek_waktu()
        self.assertEqual(self.race.status,'live')
        self.assertEqual([e['kind'] for e in self.race.events],
                         ['countdown','countdown','go','stagger_call'])
        self.assertEqual(self.race._next_call,1)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=1.0,now=107.5),1.0)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=5.0,now=107.5),2.0)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=5.0,now=108.75),0.75)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=5.0,now=109.5),0.0)
        with patch('app.race.time.monotonic',return_value=109.5):
            self.race.cek_waktu()
        self.assertEqual([e['kind'] for e in self.race.events],
                         ['countdown','countdown','go','stagger_call','stagger_call'])
        self.assertEqual(self.race._next_call,2)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=5.0,now=109.5),5.0)
        self.race._clear_session()
        self.race.set_cfg({'start_mode':'staggered','stagger_mode':'manual',
                           'stagger_gap_ms':2000,'cd':5,'random_go':False})
        with patch('app.race.time.monotonic',return_value=200):
            self.status(20000);self.race.mulai()
        with patch('app.race.time.monotonic',return_value=207.5):
            self.race.cek_waktu()
        self.assertEqual(self.race.status,'live')
        self.assertEqual(self.race._next_call,0)
        self.assertAlmostEqual(self.race.next_tick_delay(limit=5.0,now=207.5),5.0)

    def test_on_event_callback_receives_copies_and_errors_do_not_break_engine(self):
        previous=self.race.on_event
        self.addCleanup(setattr,self.race,'on_event',previous)
        seen=[]
        def callback(event):
            seen.append(event)
            if event['kind']=='countdown':
                event['value']=999
                raise RuntimeError('subscriber down')
        self.race.on_event=callback
        with patch('app.race.time.monotonic',return_value=100):
            self.status(10000)
            self.race.set_cfg({'cd':5,'random_go':False,'start_mode':'grid'})
            self.race.mulai()
        self.assertEqual(seen[-1]['kind'],'countdown')
        self.assertEqual(seen[-1]['value'],999)
        self.assertEqual(self.race.events[-1],
                         {'id':1,'kind':'countdown','value':5})
        self.assertEqual(self.race.status,'countdown')
        with patch('app.race.time.monotonic',return_value=101.5):
            self.race.cek_waktu()
        self.assertEqual([e['id'] for e in self.race.events],[1,2])
        self.assertEqual([e['value'] for e in self.race.events
                          if e['kind']=='countdown'],[5,4])
        self.assertEqual([e['value'] for e in seen],[999,999])
        with patch('app.race.time.monotonic',return_value=107.5):
            self.race.cek_waktu()
        self.assertEqual(self.race.status,'live')
        self.assertEqual(seen[-1]['kind'],'go')
        self.assertEqual(self.race.events[-1]['kind'],'go')
        self.assertEqual(self.race.events[-1]['id'],
                         self.race.events[-2]['id']+1)

    def test_appcontext_publishes_race_events_to_sse_subscribers(self):
        queue=self.ctx.bus.subscribe()
        self.addCleanup(self.ctx.bus.unsubscribe,queue)
        with patch('app.race.time.monotonic',return_value=100):
            self.status(10000)
            self.race.set_cfg({'cd':5,'random_go':False,'start_mode':'grid'})
            self.race.mulai()
        noise=queue.get_nowait()
        self.assertEqual(noise['kind'],'decoder_noise')
        self.assertEqual(noise['noise_power'],-41.25)
        envelope=queue.get_nowait()
        self.assertEqual(envelope['kind'],'race_event')
        self.assertEqual(envelope['session_id'],self.race.session_id)
        self.assertEqual(envelope['status'],'countdown')
        self.assertEqual(envelope['cfg']['cd'],5)
        self.assertFalse(envelope['practice'])
        self.assertIsInstance(envelope['at'],(int,float))
        self.assertEqual(envelope['event'],{'id':1,'kind':'countdown','value':5})
        for event_id,wall,value in [(2,101.5,4),(3,103.0,3),
                                    (4,104.5,2),(5,106.0,1)]:
            with patch('app.race.time.monotonic',return_value=wall):
                self.race.cek_waktu()
            envelope=queue.get_nowait()
            self.assertEqual(envelope['status'],'countdown')
            self.assertEqual(envelope['event'],
                             {'id':event_id,'kind':'countdown','value':value})
        with patch('app.race.time.monotonic',return_value=107.5):
            self.race.cek_waktu()
        go_envelope=queue.get_nowait()
        self.assertEqual(go_envelope['status'],'live')
        self.assertEqual(go_envelope['event']['kind'],'go')
        self.assertEqual(go_envelope['event']['id'],6)
        self.assertTrue(go_envelope['cfg']['start_mode']=='grid')
        self.race.cfg['cd']=7
        self.assertEqual(go_envelope['cfg']['cd'],5)
        self.ctx.active_event={'mode':'practice'}
        with patch('app.race.time.monotonic',return_value=108.0):
            self.race.selesai()
        finish_envelope=queue.get_nowait()
        self.assertEqual(finish_envelope['kind'],'race_event')
        self.assertEqual(finish_envelope['status'],'done')
        self.assertTrue(finish_envelope['practice'])
        self.assertEqual(finish_envelope['event']['kind'],'finish')
        self.assertEqual(finish_envelope['event']['id'],7)
        self.assertTrue(queue.empty())

    def test_tick_loop_uses_race_deadline_for_next_wait(self):
        from types import SimpleNamespace
        from app.main import YurLaps
        class Stop:
            def __init__(self,n):self.n=n;self.waits=[]
            def is_set(self):return self.n<=0
            def wait(self,delay):self.waits.append(delay);self.n-=1
        order=[]
        class FakeRace:
            def __init__(self):self.delays=[0.03,-0.5];self.limits=[]
            def cek_waktu(self):order.append('cek')
            def next_tick_delay(self,limit=1.0):
                order.append('delay');self.limits.append(limit)
                return self.delays.pop(0)
        class FakeCtx:
            def __init__(self):self._race=FakeRace()
            def tick(self):order.append('ctx')
            def sync_active_event_stage(self):order.append('sync')
        class FakeEngine:
            def __init__(self):self.logs=[]
            def tick(self):order.append('engine')
            def log(self,level,msg):self.logs.append((level,msg))
        stop=Stop(2);ctx=FakeCtx();engine=FakeEngine()
        YurLaps._tick_loop(SimpleNamespace(_stop=stop,engine=engine,ctx=ctx))
        self.assertEqual(stop.waits,[0.03,0.005])
        self.assertEqual(ctx._race.limits,[1.0,1.0])
        self.assertEqual(order,['engine','ctx','cek','sync','delay']*2)
        self.assertEqual(engine.logs,[])

    def test_tick_loop_keeps_one_second_wait_on_error_or_no_race(self):
        from types import SimpleNamespace
        from app.main import YurLaps
        class Stop:
            def __init__(self,n):self.n=n;self.waits=[]
            def is_set(self):return self.n<=0
            def wait(self,delay):self.waits.append(delay);self.n-=1
        order=[]
        class BrokenEngine:
            def __init__(self):self.logs=[]
            def tick(self):raise RuntimeError('boom')
            def log(self,level,msg):self.logs.append((level,msg))
        stop=Stop(2);engine=BrokenEngine()
        ctx=SimpleNamespace(_race=None,tick=lambda:order.append('ctx'),
                            sync_active_event_stage=lambda:order.append('sync'))
        YurLaps._tick_loop(SimpleNamespace(_stop=stop,engine=engine,ctx=ctx))
        self.assertEqual(stop.waits,[1.0,1.0])
        self.assertEqual(engine.logs,[('error','tick: boom')]*2)
        self.assertEqual(order,[])
        class OKEngine:
            def __init__(self):self.logs=[]
            def tick(self):order.append('engine')
            def log(self,level,msg):self.logs.append((level,msg))
        order.clear();stop=Stop(2);engine=OKEngine()
        YurLaps._tick_loop(SimpleNamespace(_stop=stop,engine=engine,ctx=ctx))
        self.assertEqual(stop.waits,[1.0,1.0])
        self.assertEqual(order,['engine','ctx','engine','ctx'])
        self.assertEqual(engine.logs,[])

    def test_pdf_export_is_offline(self):
        from app.race_report import render_pdf
        self.go();self.passing(11000);self.passing(21000);self.race.selesai()
        info=self.race.simpan('PDF test')
        pdf=render_pdf(self.store.race(info['id']))
        self.assertTrue(pdf.startswith(b'%PDF-'))
        self.assertGreater(len(pdf),3000)

    def test_time_target_operator_stop_has_no_dnf(self):
        self.store.save_member({'id':'Gamma','name':'Gamma','transponder':[33]})
        self.race.set_peserta([{'member_id':'Alpha','transponder':11},
                               {'member_id':'Beta','transponder':22},
                               {'member_id':'Gamma','transponder':33}])
        self.race.set_cfg({'target':'time','value':60,'rank':'result',
                           'start_mode':'grid'})
        self.go()
        self.passing(11000,11);self.passing(21000,11)  # Alpha: 1 lap
        self.passing(12000,22)                        # Beta: started, 0 laps
        # Gamma never crosses: non-starter.
        live={row['transponder']:row for row in self.race.klasemen()}
        self.assertEqual(live[11]['result_status'],'LIVE')
        self.assertEqual(live[22]['result_status'],'LIVE')
        self.race.selesai()
        rows={row['transponder']:row for row in self.race.klasemen()}
        self.assertEqual(rows[11]['result_status'],'FIN')
        self.assertEqual(rows[22]['result_status'],'DNQ')
        self.assertEqual(rows[33]['result_status'],'DNS')
        info=self.race.simpan('Stop waktu')
        saved=self.store.race(info['id'])
        saved_by={d['transponder']:d for d in saved['drivers']}
        self.assertEqual(saved_by[11]['result_status'],'FIN')
        self.assertEqual(saved_by[22]['result_status'],'DNQ')
        self.assertEqual(saved_by[33]['result_status'],'DNS')
        self.assertFalse(any(d['result_status'] in ('DNF','LIVE')
                             for d in saved['drivers']))

    def test_time_target_result_rows_normalize_legacy_statuses(self):
        drivers=[
            {'name':'Legacy DNF','no':1,'first_decoder_ts':1000,
             'laps':[10000],'result_status':'DNF'},
            {'name':'Legacy LIVE','no':2,'first_decoder_ts':1000,
             'laps':[],'result_status':'LIVE'},
            {'name':'Never started','no':3,'laps':[],'result_status':''},
            {'name':'Explicit DNS','no':4,'laps':[],'result_status':'DNS'},
        ]
        rows={r['name']:r for r in result_rows(
            drivers, {'target':'time','rank':'result'})}
        self.assertEqual(rows['Legacy DNF']['result_status'],'FIN')
        self.assertEqual(rows['Legacy DNF']['classification'],'FIN')
        self.assertEqual(rows['Legacy LIVE']['result_status'],'DNQ')
        self.assertEqual(rows['Legacy LIVE']['classification'],'DNQ')
        self.assertEqual(rows['Never started']['result_status'],'DNS')
        self.assertEqual(rows['Explicit DNS']['result_status'],'DNS')
        lap_rows={r['name']:r for r in result_rows(
            drivers, {'target':'laps','rank':'result'})}
        self.assertEqual(lap_rows['Legacy DNF']['result_status'],'DNF')
        self.assertEqual(lap_rows['Legacy DNF']['classification'],'DNF')
        self.assertEqual(lap_rows['Legacy LIVE']['result_status'],'DNQ')
        self.assertEqual(lap_rows['Never started']['result_status'],'DNS')

    def test_time_target_uses_ranking_minimum_laps_for_fin_or_dnq(self):
        rows={r['name']:r for r in result_rows([
            {'name':'Enough','no':1,'laps':[10000,11000,12000]},
            {'name':'Short','no':2,'laps':[10000,11000]},
        ], {'target':'time','rank':'top3'})}
        self.assertEqual(rows['Enough']['result_status'],'FIN')
        self.assertEqual(rows['Enough']['classification'],'FIN')
        self.assertEqual(rows['Short']['result_status'],'DNQ')
        self.assertEqual(rows['Short']['classification'],'DNQ')

if __name__=='__main__':unittest.main()
