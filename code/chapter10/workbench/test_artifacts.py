"""Offline publication checks. Run python -m unittest test_artifacts."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import tempfile
import threading
from types import SimpleNamespace
from urllib.request import urlopen
import unittest
import zipfile
from unittest.mock import Mock, patch

from controller import Controller
from runtime import Runtime
from server import Handler, ThreadingHTTPServer
from store import Store


def export(content):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w') as archive:
        archive.writestr('index.html', content)
    return data.getvalue(), [{'path': 'index.html', 'size': len(content)}]


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        self.ident = self.store.create('test', 'test', {})['id']
        self.controller = Controller(self.store, Mock())
        self.addCleanup(self.controller.shutdown)
        self.folder = self.store.root / 'artifacts'

    def publish(self, payload, passed=True):
        self.controller.runtime.export.return_value = payload
        return self.controller.snapshot(self.ident, {'passed': passed})

    def test_failed_commit_preserves_legacy_delivery(self):
        self.folder.mkdir()
        old, files = export('old')
        path = self.folder / (self.ident + '.zip')
        path.write_bytes(old)
        legacy = {'files': files, 'check': {'passed': True}}
        self.store.update(self.ident, artifact=legacy)
        with patch.object(self.store, 'update', side_effect=OSError):
            with self.assertRaises(OSError):
                self.publish(export('new'), False)
        self.assertEqual(self.store.get(self.ident)['artifact'], legacy)
        self.assertEqual(path.read_bytes(), old)

    def test_first_failed_commit_has_no_public_download(self):
        with patch.object(self.store, 'update', side_effect=OSError):
            with self.assertRaises(OSError):
                self.publish(export('new'))
        self.assertFalse((self.folder / (self.ident + '.zip')).exists())
        self.assertFalse(self.store.get(self.ident)['artifact'])

    def test_reader_keeps_revision_across_commit_and_retry(self):
        old = export('old')
        new = export('new')
        self.publish(old)
        task = self.store.get(self.ident)
        self.publish(new, False)
        latest = self.publish(new, True)
        self.assertEqual(self.store.artifact_path(task).read_bytes(), old[0])
        self.assertEqual(latest['sha256'], hashlib.sha256(new[0]).hexdigest())
        self.assertTrue(latest['check']['passed'])
        self.assertEqual(len(list(self.folder.iterdir())), 2)
        self.assertEqual(self.store.artifact_path(self.store.get(self.ident)).read_bytes(), new[0])

    def test_missing_revision_never_falls_back_to_legacy(self):
        self.publish(export('new'))
        task = self.store.get(self.ident)
        (self.folder / (self.ident + '.zip')).write_bytes(export('old')[0])
        self.store.artifact_path(task).unlink()
        with self.assertRaises(FileNotFoundError):
            self.store.artifact_path(task).read_bytes()
        for value in ('../other', None, ''):
            task['artifact']['sha256'] = value
            with self.assertRaises(ValueError):
                self.store.artifact_path(task)

    def test_text_request_keeps_manifest_revision_when_writer_commits(self):
        self.publish(export('old'))
        reader = Store(self.store.root)
        captured, resume = threading.Event(), threading.Event()
        original = reader.get

        def read_then_wait(ident):
            task = original(ident)
            captured.set()
            if not resume.wait(5):
                raise TimeoutError
            return task

        reader.get = read_then_wait
        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            server.app = SimpleNamespace(store=reader, runtime=SimpleNamespace(name=lambda _: None))
            server.preview = False
            url = f'http://127.0.0.1:{server.server_port}/api/tasks/{self.ident}/file?path=index.html'

            def fetch():
                with urlopen(url, timeout=10) as response:
                    return json.load(response)['content']

            server.timeout = 5
            with ThreadPoolExecutor(2) as pool:
                pool.submit(server.handle_request)
                result = pool.submit(fetch)
                try:
                    self.assertTrue(captured.wait(5))
                    self.publish(export('new'))
                finally:
                    resume.set()
                self.assertEqual(result.result(), 'old')

    def test_write_failure_removes_temp_without_changing_pointer(self):
        self.publish(export('old'))
        task = self.store.get(self.ident)
        path = self.store.artifact_path(task)
        with patch('controller.Path.replace', side_effect=OSError):
            with self.assertRaises(OSError):
                self.publish(export('new'))
        self.assertEqual(list(self.folder.iterdir()), [path])
        self.assertEqual(self.store.get(self.ident)['artifact'], task['artifact'])

    def test_changed_existing_archive_is_not_reused(self):
        payload = export('old')
        self.publish(payload)
        task = self.store.get(self.ident)
        self.store.artifact_path(task).write_bytes(b'corrupt')
        with self.assertRaises(ValueError):
            self.publish(payload, False)
        self.assertEqual(self.store.get(self.ident)['artifact'], task['artifact'])

    def test_export_reuses_bytes_across_clock_ticks_including_repair_checks(self):
        runtime = Mock()
        runtime.file.return_value = [
            {'path': '说明.txt', 'data': base64.b64encode(b'one')},
            {'path': 'cache.pyc', 'data': b''},
        ]
        self.ident = self.store.create('repair', 'test', {}, kind='code_repair')['id']

        def save(second, passed):
            with patch('zipfile.time.localtime', return_value=(2026, 1, 1, 0, 0, second, 0, 1, -1)):
                return self.publish(Runtime.export(runtime, self.ident), passed)

        first = save(0, False)
        retry = save(4, True)
        self.assertEqual(first['sha256'], retry['sha256'])
        task = self.store.get(self.ident)
        self.assertTrue(task['artifact']['check']['passed'])
        with zipfile.ZipFile(self.store.artifact_path(task)) as archive:
            self.assertEqual(archive.namelist(),
                             ['说明.txt', '_workbench/test_booking.py', '_workbench/README.md'])
            self.assertTrue(all(item.compress_type == zipfile.ZIP_DEFLATED
                                for item in archive.infolist()))
        with patch('tasks.REPAIR_TESTS', '# revised'):
            self.assertNotEqual(save(4, True)['sha256'], retry['sha256'])
        runtime.file.return_value[0]['data'] = base64.b64encode(b'two')
        self.assertNotEqual(save(4, True)['sha256'], retry['sha256'])
