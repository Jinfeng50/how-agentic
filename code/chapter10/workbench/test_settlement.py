"""Offline regression checks for the settlement acceptance contract."""
import io
import shlex
import unittest
import zipfile

from settlement import check_archive, material
from tasks import check_delivery


VALID = 'screening,paid_orders,revenue\n午后场,3,40.20\n晚间场,1,59.80\n'


def archive(summary):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as bundle:
        bundle.writestr('summary.csv', summary)
        bundle.writestr('report.md', 'Settlement report')
        bundle.writestr('summarize.py', 'pass')
    return buffer.getvalue()


class StubRuntime:
    """Exercise check_delivery's real orchestration without Docker or model calls."""
    def __init__(self, rerun=None, exit_code=0):
        self.rerun = rerun
        self.exit_code = exit_code
        self.files = {'output/recheck.csv': VALID}

    def export(self, ident):
        return archive(VALID), []

    def file(self, ident, op, path, content=None):
        if op == 'write':
            self.files[path] = content
            return {}
        if op == 'read':
            return {'content': self.files[path]}
        raise AssertionError(op)

    def shell(self, ident, command):
        args = shlex.split(command)
        if args[:2] == ['python3', 'output/summarize.py']:
            if self.rerun is not None:
                self.files[args[-1]] = self.rerun
            return {'exit_code': self.exit_code}
        if args[:2] == ['rm', '-f']:
            self.files.pop(args[2], None)
            return {'exit_code': 0}
        raise AssertionError(command)


class SettlementAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.task = {'id': 'test', 'kind': 'settlement', 'attachments': [material()]}

    def test_exact_summary(self):
        self.assertTrue(check_archive(self.task, archive(VALID))['passed'])
        self.assertTrue(check_archive(self.task, archive('\ufeff' + VALID))['passed'])

    def test_overprecision_does_not_round_to_expected(self):
        values = ('40.2001', '40.1999', '40.2', '40.200', '4.020E1')
        for value in values:
            with self.subTest(value=value):
                self.assertFalse(
                    check_archive(self.task, archive(VALID.replace('40.20', value)))['passed']
                )

    def test_invalid_schema(self):
        cases = [
            VALID.replace('revenue', 'revenue,extra').replace('40.20', '40.20,x').replace('59.80', '59.80,x'),
            VALID.replace('40.20', '40.20,x'),
            VALID.replace('screening,paid_orders,revenue', 'screening,paid_orders,revenue,revenue')
                 .replace('40.20', '40.20,40.20').replace('59.80', '59.80,59.80'),
        ]
        for summary in cases:
            with self.subTest(summary=summary):
                self.assertFalse(check_archive(self.task, archive(summary))['passed'])

    def test_duplicate_and_missing_rows(self):
        self.assertFalse(check_archive(self.task, archive(VALID + '午后场,3,40.20\n'))['passed'])
        self.assertFalse(check_archive(self.task, archive(VALID.splitlines()[0] + '\n'))['passed'])

    def test_rerun_must_generate_a_fresh_file(self):
        result = check_delivery(StubRuntime(), self.task)
        self.assertFalse(result['passed'])
        self.assertFalse(result['script_reproduces'])

    def test_rerun_uses_same_precision_contract(self):
        result = check_delivery(StubRuntime(VALID.replace('59.80', '59.8001')), self.task)
        self.assertFalse(result['passed'])
        self.assertFalse(result['script_reproduces'])

    def test_rerun_must_exit_successfully(self):
        result = check_delivery(StubRuntime(VALID, exit_code=1), self.task)
        self.assertFalse(result['passed'])

    def test_fresh_matching_rerun_passes(self):
        runtime = StubRuntime(VALID)
        result = check_delivery(runtime, self.task)
        self.assertTrue(result['passed'])
        self.assertTrue(result['script_reproduces'])
        # The temporary result is removed, but a pre-existing user file is untouched.
        self.assertEqual(runtime.files['output/recheck.csv'], VALID)
        self.assertFalse(any(path.startswith('output/recheck-') for path in runtime.files))
        runtime.rerun = None
        self.assertFalse(check_delivery(runtime, self.task)['passed'])

    def test_weekend_material_and_bom_rerun(self):
        self.task['attachments'] = [material('weekend')]
        summary = 'screening,paid_orders,revenue\n家庭场,2,200.50\n午夜场,2,45.05\n'
        self.assertTrue(check_archive(self.task, archive(summary))['passed'])
        runtime = StubRuntime('\ufeff' + summary)
        runtime.export = lambda ident: (archive(summary), [])
        self.assertTrue(check_delivery(runtime, self.task)['passed'])


if __name__ == '__main__':
    unittest.main()
