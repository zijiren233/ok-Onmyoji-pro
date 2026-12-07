import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.startup_probe import run_probe
from tests._support import requires_ok


PROJECT = Path(__file__).resolve().parents[1]


class StartupProbeTests(unittest.TestCase):
    @requires_ok
    def test_config_and_caller_screenshots_are_read_only(self):
        with tempfile.TemporaryDirectory() as name:
            caller = Path(name)
            settings = caller / 'configs' / 'instance_2'
            settings.mkdir(parents=True)
            paths = [settings / 'DailyTask.json']
            paths[0].write_bytes(b'{}')
            launcher_config = caller / 'app.json'
            launcher_config.write_text('invalid', encoding='utf-8')
            paths.append(launcher_config)
            for directory in ('screenshots/evidence', 'click_screenshots', 'logs'):
                folder = caller / directory
                folder.mkdir(parents=True)
                marker = folder / 'keep.png'
                marker.write_bytes(b'keep')
                os.utime(marker, (1_600_000_000, 1_600_000_000))
                paths.append(marker)
            original = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}
            before = set(caller.rglob('*'))
            with patch.dict(os.environ, {'PYAPPIFY_APP_JSON_PATH': str(launcher_config)}):
                result = subprocess.run(
                    [sys.executable, '-B', str(PROJECT / 'tools/startup_probe.py'),
                     '--config-dir', str(settings), '--instance', '2'],
                    cwd=caller, capture_output=True, timeout=100)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
            self.assertEqual(set(caller.rglob('*')), before)
            self.assertEqual({p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}, original)

    def test_missing_config_source_fails(self):
        with tempfile.TemporaryDirectory() as name:
            with self.assertRaises(FileNotFoundError):
                run_probe(PROJECT, config_dir=Path(name) / 'missing')


if __name__ == '__main__':
    unittest.main()
