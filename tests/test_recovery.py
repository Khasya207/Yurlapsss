import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app.club import ClubStore
from app.config import Config
from app.decoder import DecoderClient
from app.webapp import AppContext, EventBus, make_handler

CLUB = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ClubStore(Path(self.tmp.name) / 'club.sqlite3')
        self.store.set_club(club_id=CLUB)
        self.store.save_track({'name': 'Actual track', 'active': True})

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_receiver_survives_callback_error_without_replaying(self):
        engine = Mock()
        engine.on_passing.side_effect = [RuntimeError('database failure'), None]
        receiver = DecoderClient(engine, 'tcp://127.0.0.1:5556')
        with patch('app.config.default_data_dir', return_value=Path(self.tmp.name)):
            with self.assertLogs('app.decoder', level='ERROR'):
                self.assertFalse(receiver.process_message('P 100 YUL 123 -20 5 90000'))
            self.assertTrue(receiver.process_message('P 200 YUL 123 -20 5 90000'))
        self.assertEqual(engine.on_passing.call_count, 2)
        self.assertEqual(receiver.rx_counts['P'], 2)
        self.assertIn('database failure', (Path(self.tmp.name)/'receiver-errors.log').read_text())

    def test_status_poll_acquires_context_before_store(self):
        engine = Mock(on_event=None)
        ctx = AppContext(Config(), engine, None, EventBus())
        ctx._club = self.store
        ctx._cloud = Mock(status=lambda: {})
        lock = self.store.lock
        test = self
        class OrderedLock:
            def __enter__(self):
                test.assertTrue(ctx._club_lock._is_owned(), 'store/context lock inversion')
                lock.acquire()
            def __exit__(self, *args):
                lock.release()
        self.store.lock = OrderedLock()
        handler = object.__new__(make_handler(ctx))
        handler.path = '/api/cloud/status'
        handler._host_ok = lambda: True
        handler._cloud_local = lambda: True
        handler._origin_ok = lambda: True
        handler._token_ok = lambda qs: True
        handler._json = lambda data: data
        try:
            self.assertTrue(handler.do_GET()['ok'])
        finally:
            self.store.lock = lock
