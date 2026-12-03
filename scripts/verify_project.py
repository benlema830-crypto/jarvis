"""Run inert checks and save a concise local report. No live assistant requests."""
import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    report = {'time_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'checks': []}
    python = sys.executable
    node = shutil.which('node')
    for label, command in [
            ('lint', [python, '-m', 'ruff', 'check', '.']),
            ('unit', [python, 'scripts/run_tests.py']),
            ('clip_unit', [python, '-m', 'unittest', 'discover', '-s', 'clip-farm']),
            ('brain_browser', [python, 'tests/check_brain_browser.py']),
            ('hud_browser', [python, 'tests/check_hud_browser.py']),
            ('workshop_browser', [python, 'tests/check_workshop_browser.py']),
            ('holo_browser', [python, 'tests/check_holo_browser.py']),
            ('hand_inertia', [node, 'tests/check_hand_inertia.js']),
            ('model_sway', [node, 'tests/check_model_sway.js'])]:
        print(f'Running {label}...', flush=True)
        started = time.monotonic()
        try:
            if command[0] is None:
                status, output = 'skipped', 'Node.js is unavailable.'
            else:
                result = subprocess.run(command, cwd=ROOT, capture_output=True,
                                        encoding='utf-8', errors='replace', timeout=600 if label == 'unit' else 180,
                                        env=dict(os.environ, JARVIS_UNDER_TEST='1', JARVIS_OLLAMA_ENABLED='0',
                                                 PYTHONIOENCODING='utf-8'))
                output = result.stdout + result.stderr
                status = 'failed' if result.returncode else 'passed'
                if not result.returncode and output.strip().startswith('SKIP:'):
                    status = 'skipped'
        except subprocess.TimeoutExpired:
            output, status = 'Check timed out.', 'failed'
        except OSError as error:
            output, status = str(error), 'failed'
        report['checks'].append({'name': label, 'status': status,
            'seconds': round(time.monotonic() - started, 2), 'output': output[-12000:]})
        print(f'{label}: {status}', flush=True)
    destination = ROOT / 'data/reports/project-verification.json'
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(f'Report: {destination}')
    return int(any(check['status'] == 'failed' for check in report['checks']))


if __name__ == '__main__':
    sys.exit(main())
