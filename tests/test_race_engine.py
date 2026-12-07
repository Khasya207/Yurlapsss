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

    def test_staggered_lap_finish_waits_for_drivers_not_called_yet(self):
        self.race.set_cfg({'target':'laps','value':1,'start_mode':'staggered',
                           'lap_finish_mode':'current_lap'})
        self.go()
        self.passing(11000,11);self.passing(20000,11)
        self.assertEqual(self.race.status,'live')
        beta=self.race.peserta[1]
        self.assertIsNone(beta['finish_decoder_ts'])
        self.assertEqual(beta['finish_at_lap'],1)
        self.passing(30000,22);self.passing(40000,22)
        self.assertEqual(self.race.status,'done')
        self.assertEqual(beta['laps'],[10000])

    def test_manual_stop_labels_started_but_unfinished_drivers_dnf(self):
        self.go();self.passing(11000,11);self.passing(12000,22)
        self.race.selesai()
        rows={row['transponder']:row for row in self.race.klasemen()}
        self.assertEqual(rows[11]['result_status'],'DNF')
        self.assertEqual(rows[22]['result_status'],'DNF')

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
        self.race.set_cfg({'start_mode':'staggered','target':'time','value':10});self.go()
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
        self.go()
        self.assertTrue(self.race.events[-1]['horn'])
        self.race._clear_session()
        self.race.set_peserta([{'member_id':'Alpha','transponder':11}])
        self.race.set_cfg({'start_mode':'staggered'})
        self.status(20000);self.race.mulai();self.race._go_due=0;self.race.go()
        self.assertFalse(self.race.events[-1]['horn'])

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
        self.race.set_cfg({'start_mode':'staggered','target':'time','value':120});self.go()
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

    def test_preset_defaults_and_validation(self):
        grid=normalize({'start_mode':'grid'})
        self.assertEqual(grid['rank'],'result')
        self.assertEqual(grid['lap_finish_mode'],'current_lap')
        self.assertFalse(grid['random_go'])
        self.assertEqual(normalize({'start_mode':'staggered'})['rank'],'result')
        self.assertEqual(normalize({'target':'time','value':95})['target_time_ms'],95000)
        self.assertEqual(normalize({'rank':'position'})['rank'],'result')
        self.assertEqual(normalize({'random_delay_max':3})['random_go'],True)
        self.assertEqual(normalize({'preset_id':'p-1'})['preset_id'],'p-1')
        self.assertIsNone(normalize({})['preset_id'])
        for data in ({'value':0},{'value':1.5},{'cd':4},{'cd':16},{'lap_finish_mode':'nope'},{'stagger_gap_ms':100}):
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

    def test_pdf_export_is_offline(self):
        from app.race_report import render_pdf
        self.go();self.passing(11000);self.passing(21000);self.race.selesai()
        info=self.race.simpan('PDF test')
        pdf=render_pdf(self.store.race(info['id']))
        self.assertTrue(pdf.startswith(b'%PDF-'))
        self.assertGreater(len(pdf),3000)

if __name__=='__main__':unittest.main()
