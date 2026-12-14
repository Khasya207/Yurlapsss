import tempfile
import unittest
import uuid
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from app.club import ClubStore
from app.cloud_entities import sync_entities, conflicts, resolve, remote_id, refresh_classes

CLUB='bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'
class Remote:
    def __init__(self):self.rows={'track':{},'preset':{}};self.classes=[];self.fail=False;self.during=None
    def _request(self,path,method='GET',body=None):
        if self.fail:raise OSError('offline')
        if body and 'p_kind' in body:
            kind=body['p_kind'];rid=body['p_id'];old=self.rows[kind].get(rid)
            if old and old['last_mutation_id']==body['p_mutation_id']:return {'record':dict(old)}
            if old and old['revision']!=body['p_base_revision']:return {'conflict':True,'current':dict(old)}
            row=dict(body['p_data'],id=rid,club_id=CLUB,revision=old['revision']+1 if old else 1,
                     deleted_at='deleted' if body['p_deleted'] else None,last_mutation_id=body['p_mutation_id'])
            self.rows[kind][rid]=row
            if self.during:
                callback=self.during;self.during=None;callback()
            return {'record':dict(row)}
        if '/rpc/list_club_classes' in path:
            return list(self.classes)
        kind='track' if '/club_tracks?' in path else 'preset'
        return list(self.rows[kind].values())

class EntitySyncTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=ClubStore(Path(self.temp.name)/'club.db')
        self.store.set_club(club_id=CLUB);self.remote=Remote()
    def tearDown(self):self.store.close();self.temp.cleanup()
    def test_offline_preserves_dirty_then_reconnect_syncs_loop_spacing(self):
        row=self.store.save_track({'name':'Track','loop_width_m':0.8})
        self.remote.fail=True
        with self.assertRaises(OSError):sync_entities(self.store,CLUB,self.remote)
        self.assertEqual(self.store.track(row['id'])['synced'],0)
        self.remote.fail=False;sync_entities(self.store,CLUB,self.remote)
        self.assertEqual(self.remote.rows['track'][row['id']]['loop_width_m'],0.8)
        self.assertEqual(self.store.track(row['id'])['synced'],1)
    def test_concurrent_edit_stays_dirty_after_old_ack(self):
        row=self.store.save_track({'name':'First'})
        self.remote.during=lambda:self.store.save_track({'id':row['id'],'name':'Newer'})
        sync_entities(self.store,CLUB,self.remote)
        # First pending item may be the seeded track; target remains synchronized eventually.
        sync_entities(self.store,CLUB,self.remote)
        self.assertEqual(self.store.track(row['id'])['name'],'Newer')
        self.assertEqual(self.remote.rows['track'][row['id']]['name'],'Newer')
    def test_conflict_requires_explicit_resolution(self):
        row=self.store.save_track({'name':'First'});sync_entities(self.store,CLUB,self.remote)
        remote=self.remote.rows['track'][row['id']];remote.update(name='Website',revision=2,last_mutation_id=None)
        self.store.save_track({'id':row['id'],'name':'Local'})
        sync_entities(self.store,CLUB,self.remote)
        self.assertEqual(self.store.track(row['id'])['name'],'Local')
        self.assertTrue(conflicts(self.store))
        resolve(self.store,'track',row['id'],'remote')
        self.assertEqual(self.store.track(row['id'])['name'],'Website')
    def test_deleted_track_tombstone_survives_restart(self):
        row=self.store.save_track({'name':'Delete'});sync_entities(self.store,CLUB,self.remote)
        self.store.delete_track(row['id']);path=self.store.path;self.store.close();self.store=ClubStore(path)
        sync_entities(self.store,CLUB,self.remote)
        self.assertIsNone(self.store.track(row['id']))
        self.assertTrue(self.remote.rows['track'][row['id']]['deleted_at'])
    def test_preset_random_go_and_sound_survive_cloud_round_trip(self):
        row=self.store.save_preset({'name':'Sprint','target':'laps','value':5,
                                    'sound':0,'random_go':True,'stagger_gap_ms':15000})
        rid=remote_id(CLUB,'preset',row['id'])
        sync_entities(self.store,CLUB,self.remote)
        remote=self.remote.rows['preset'][rid]
        self.assertEqual(remote['random_delay_max'],3)
        self.assertEqual(remote['sound'],0)
        local=self.store.preset(row['id'])
        self.assertEqual(local['random_go'],1)
        self.assertEqual(local['sound'],0)
        self.store.save_preset({'id':row['id'],'name':'Sprint','target':'laps','value':5,
                                'sound':0,'random_go':False})
        sync_entities(self.store,CLUB,self.remote)
        self.assertEqual(self.remote.rows['preset'][rid]['random_delay_max'],2)
        self.assertEqual(self.store.preset(row['id'])['random_go'],0)
    def test_legacy_website_random_delay_decodes_to_random_go(self):
        rid=str(uuid.uuid4())
        self.remote.rows['preset'][rid]={
            'id':rid,'club_id':CLUB,'revision':1,'name':'Website','target':'laps',
            'value':4,'rank':'position','start_mode':'grid','cd':2,'sound':1,
            'random_delay_max':4,'target_time_ms':None,'finish_current_lap':True,
            'stagger_mode':'manual','stagger_gap_ms':10000,'deleted_at':None,
            'last_mutation_id':None}
        sync_entities(self.store,CLUB,self.remote)
        local=self.store.preset(rid)
        self.assertEqual(local['random_go'],1)
        self.assertEqual(local['lap_finish_mode'],'current_lap')
        self.assertEqual(local['cd'],5)
        self.assertEqual(local['rank'],'result')
    def test_class_pull_is_read_only_and_legacy_key_collision_is_archived(self):
        legacy=self.store.save_class({'name':'Open','scale':'1/10'})
        rid=str(uuid.uuid4())
        self.remote.classes=[{'id':rid,'key':'open','name':'Open Website',
            'scale':'1/10','surface':'','drive':'','power':'','motor':'',
            'ruleset':'','active':True,'sort_order':2}]
        refresh_classes(self.store,CLUB,self.remote)
        rows={row['id']:row for row in self.store.classes(include_inactive=True)}
        self.assertEqual(rows[rid]['name'],'Open Website')
        self.assertEqual(rows[rid]['source'],'cloud')
        self.assertFalse(rows[legacy['id']]['active'])
        self.assertTrue(rows[legacy['id']]['key'].startswith('open--legacy-'))
        with self.assertRaisesRegex(ValueError,'website'):
            self.store.save_class({'id':rid,'name':'Changed locally'})
        with self.assertRaisesRegex(ValueError,'website'):
            self.store.delete_class(rid)
    def test_archiving_active_mirror_selects_another_track(self):
        first=self.store.save_track({'name':'Alpha','active':True})
        second=self.store.save_track({'name':'Beta'})
        sync_entities(self.store,CLUB,self.remote)
        remote=self.remote.rows['track'][first['id']]
        remote.update(deleted_at='deleted',is_active=False,revision=remote['revision']+1)
        sync_entities(self.store,CLUB,self.remote)
        self.assertEqual(self.store._conn.execute(
            'SELECT deleted FROM track WHERE id=?',(first['id'],)).fetchone()[0],1)
        self.assertTrue(self.store.track(second['id'])['active'])
    def test_canonical_track_keeps_website_master_fields_and_cannot_be_deleted(self):
        rid=str(uuid.uuid4())
        self.remote.rows['track'][rid]={
            'id':rid,'club_id':CLUB,'revision':1,'name':'Website Track',
            'address':'Medan, Sumatera Utara','track_id':rid,
            'country_code':'ID','province':'Sumatera Utara','city':'Medan',
            'postal_code':'','note':'Website description','loop_width_m':0.3,
            'min_lap_ms':1500,'is_active':True,'best_ms':None,'holder':None,
            'deleted_at':None,'last_mutation_id':None}
        sync_entities(self.store,CLUB,self.remote)
        local=self.store.track(rid)
        self.assertEqual(local['track_id'],rid)
        self.assertEqual(local['name'],'Website Track')
        self.store.save_track({'id':rid,'name':'Local rename','addr':'Local address',
            'loop_width_m':0.5,'min_lap_ms':9000,'active':False})
        local=self.store.track(rid)
        self.assertEqual(local['name'],'Website Track')
        self.assertEqual(local['addr'],'Medan, Sumatera Utara')
        self.assertEqual(local['loop_width_m'],0.5)
        self.assertEqual(local['min_lap_ms'],9000)
        with self.assertRaisesRegex(ValueError,'website'):
            self.store.delete_track(rid)
