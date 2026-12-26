"""Offline fault injection at the Docker reply boundary. No model or daemon."""
import hashlib
import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from controller import Controller
from runtime import Runtime
from store import Store


def call(key, name, **args):
    return {'id': key, 'type': 'function',
            'function': {'name': name, 'arguments': json.dumps(args)}}


class Script:
    model = 'fixture'

    def identity(self):
        return {'base': 'http://127.0.0.1', 'model': self.model}

    def complete(self, messages):
        if messages[-1]['role'] == 'tool':
            return {'role': 'assistant', 'content': 'done'}, 3, True
        return {'role': 'assistant', 'content': '', 'tool_calls': [
            self.first, call('next', 'list_files')]}, 5, True


class Local(Runtime):
    """Never run model text. Substitute only the transport and desktop lifecycle."""
    def __init__(self, root):
        self.root = Path(root)
        self.visual = set()
        self.effects = self.root / 'effects'
        self.siblings = 0
        self.fault = None
        self.after_write = lambda: None
        self.stop_error = False

    def provision(self, ident):
        self.visual.add(ident)
        return {}

    def stop(self, ident):
        if self.stop_error:
            raise RuntimeError('stop unavailable')

    def activity(self, *args):
        pass

    def export(self, ident):
        return b'', [{'path': 'effects', 'size': self.effects.stat().st_size}]

    def docker(self, *cmd, input=None, **options):
        arg = json.loads(input)
        if arg.get('op') == 'read':
            return subprocess.CompletedProcess(cmd, 1, b'')
        if arg.get('op') == 'list':
            self.siblings += 1
            return subprocess.CompletedProcess(cmd, 0, b'{"ok":true,"result":[]}')
        if arg.get('op') == 'write':
            data = arg['content'].encode()
            answer = {'ok': True, 'result': {'path': arg['path'], 'bytes': len(data),
                                            'sha256': hashlib.sha256(data).hexdigest()}}
            if arg['path'] == 'input/brief.txt':
                return subprocess.CompletedProcess(cmd, 0, json.dumps(answer).encode())
        else:
            answer = {'exit_code': 7, 'stdout': '', 'stderr': 'ordinary failure'}
        if self.fault == 'rejected':
            return subprocess.CompletedProcess(cmd, 1, b'{"ok":false,"write_started":false,"error":"invalid path"}')
        with self.effects.open('ab') as stream:
            stream.write(b'x')
        self.after_write()
        if self.fault == 'timeout':
            raise subprocess.TimeoutExpired(cmd, 42)
        if self.fault == 'broken':
            raise BrokenPipeError('transport closed')
        if self.fault == 'transport':
            raise RuntimeError('lost response')
        if self.fault == 'bad_hash':
            answer['result']['sha256'] = '0' * 64
        if self.fault == 'legacy_error':
            return subprocess.CompletedProcess(cmd, 1, b'{"ok":false,"error":"display failed"}')
        wire = self.fault if isinstance(self.fault, bytes) else json.dumps(answer).encode()
        return subprocess.CompletedProcess(cmd, int(self.fault == 'lost_exit'), wire)


class Outcomes(unittest.TestCase):
    def task(self, fault, first=None):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.runtime = Local(temp.name)
        self.runtime.fault = fault
        self.store = Store(temp.name)
        self.controller = Controller(self.store, self.runtime, slots=1)
        self.addCleanup(self.controller.executor.shutdown)
        self.model = Script()
        self.model.first = first or call('one', 'run_command', command='fixture')
        self.controller.configure(self.model)
        self.ident = self.controller.create('fixture', 'fixture', budget={'max_calls': 2})['id']
        self.store.update(self.ident, status='running')
        self.op = self.ident + ':2:one'

    def worker(self):
        self.controller.run(self.ident, self.model)
        return self.store.get(self.ident)

    def needs_review(self):
        task = self.worker()
        self.assertEqual(self.runtime.effects.read_bytes(), b'x')
        self.assertEqual(task['status'], 'needs_review')
        self.assertEqual([o['id'] for o in self.store.pending(self.ident)], [self.op])
        self.assertEqual(task['messages'][-1]['role'], 'assistant')
        self.assertEqual(self.runtime.siblings, 0)
        self.assertEqual(self.store.budget_state(self.ident)['reserved_calls'], 1)
        with self.assertRaises(ValueError):
            self.controller.action(self.ident, 'resume')

    def test_missing_command_receipts(self):
        for fault in (b'', b'{"exit_code":', b'null', b'{}', b'{"exit_code":false,"stdout":"","stderr":""}',
                      'broken', 'timeout', 'transport', 'lost_exit'):
            with self.subTest(fault=fault):
                self.task(fault)
                self.needs_review()

    def test_file_write_receipts(self):
        for fault in (b'', b'{"ok":true}', 'timeout', 'bad_hash', 'legacy_error'):
            with self.subTest(fault=fault):
                self.task(fault, call('one', 'write_file', path='output/a', content='abc'))
                self.needs_review()

    def test_pause_during_dispatch_then_review(self):
        self.task(b'')
        self.runtime.after_write = lambda: self.controller.action(self.ident, 'pause')
        self.needs_review()
        self.runtime.stop_error = True
        with self.assertRaises(RuntimeError):
            self.controller.action(self.ident, 'review')
        self.assertEqual(len(self.store.pending(self.ident)), 1)
        self.runtime.stop_error = False
        self.controller.action(self.ident, 'review')
        self.assertEqual(self.controller.action(self.ident, 'resume')['status'], 'queued')
        self.assertEqual(self.store.budget_state(self.ident)['remaining_calls'], 1)
        self.store.update(self.ident, status='running')
        task = self.worker()
        self.assertEqual(task['status'], 'completed')
        self.assertIn('效果未知', task['messages'][3]['content'])
        self.assertEqual(self.runtime.effects.read_bytes(), b'x')
        self.assertEqual(self.runtime.siblings, 1)
        self.assertEqual(self.store.budget_state(self.ident)['remaining_calls'], 0)

    def test_review_waits_for_worker_to_save_the_archive(self):
        self.task(b'')
        archiving = threading.Event()
        release = threading.Event()
        export = self.runtime.export

        def hold_archive(ident):
            archiving.set()
            if not release.wait(10):
                raise RuntimeError('archive timed out')
            return export(ident)

        self.runtime.export = hold_archive
        worker = self.controller.executor.submit(self.worker)
        self.controller.active[self.ident] = worker
        try:
            self.assertTrue(archiving.wait(10))
            with self.assertRaises(ValueError):
                self.controller.action(self.ident, 'review')
            self.assertEqual(len(self.store.pending(self.ident)), 1)
        finally:
            release.set()
            worker.result(timeout=10)
            self.controller.active.pop(self.ident, None)
        self.assertEqual(self.controller.action(self.ident, 'review')['status'], 'paused')

    def test_known_nonzero_exit(self):
        self.task(None)
        task = self.worker()
        self.assertEqual(task['status'], 'completed')
        self.assertEqual(self.store.operation(self.op)['result']['exit_code'], 7)
        self.assertEqual(self.runtime.siblings, 1)

    def test_rejected_before_mutation(self):
        for first in (call('one', 'run_command', command='x' * 6001),
                      call('one', 'write_file', path='invalid', content='abc')):
            with self.subTest(tool=first['function']['name']):
                self.task('rejected', first)
                self.worker()
                self.assertFalse(self.runtime.effects.exists())
                self.assertIn('error', self.store.operation(self.op)['result'])
                self.assertFalse(self.store.pending(self.ident))
                self.assertEqual(self.runtime.siblings, 1)

    def test_review_does_not_turn_unknown_time_into_execution_time(self):
        self.task(b'')
        self.needs_review()
        self.controller.action(self.ident, 'review')
        row = next(r for r in self.store.timeline(self.ident)['intervals'] if r['id'] == self.op)
        self.assertEqual(row['outcome'], 'unknown')
        self.assertIsNone(row['seconds'])

    def test_display_error_after_write(self):
        self.task(b'{"ok":false,"write_started":true,"error":"display failed"}',
                  call('one', 'write_file', path='output/a', content='abc'))
        self.needs_review()

    def test_valid_write_receipt(self):
        self.task(None, call('one', 'write_file', path='output/a', content='汉字'))
        self.assertEqual(self.worker()['status'], 'completed')
        self.assertEqual(self.store.operation(self.op)['result']['bytes'], 6)
        self.assertEqual(self.runtime.siblings, 1)

    def test_read_only_failure_does_not_require_review(self):
        self.task(None, call('one', 'read_file', path='missing'))
        self.worker()
        self.assertEqual(self.runtime.siblings, 1)
        self.assertIn('error', self.store.operation(self.op)['result'])
        self.assertFalse(self.store.pending(self.ident))

    def test_inspect_failure_requires_confirmation_of_absence(self):
        runtime = Runtime()
        self.addCleanup(runtime.close)
        ident = 'a' * 16
        for code, output in ((1, b''), (0, b'123abc\n'), (0, b'')):
            with self.subTest(code=code, output=output):
                def docker(*args, **options):
                    if args[0] == 'inspect':
                        return subprocess.CompletedProcess(args, 1, b'[]')
                    self.assertEqual(args, ('ps', '-aq', '--filter', 'name=^/awb-' + ident + '$'))
                    return subprocess.CompletedProcess(args, code, output)
                runtime.docker = docker
                if code or output:
                    with self.assertRaises(RuntimeError):
                        runtime.stop(ident)
                else:
                    self.assertIsNone(runtime.inspect(ident))

    def test_missing_running_flag_is_not_a_stopped_container(self):
        runtime = Runtime()
        self.addCleanup(runtime.close)
        runtime.docker = lambda *a, **kw: subprocess.CompletedProcess(
            a, 0, b'[{"State":{"Running":null}}]')
        with self.assertRaises(RuntimeError):
            runtime.stop('a' * 16)
