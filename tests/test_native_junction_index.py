import os
from pathlib import Path
import subprocess

import pytest


def test_native_junction_index_matches_fresh_for_all_live_edits():
    python = os.environ.get('SMILEPCB_KICAD_PYTHON')
    if not python:
        pytest.skip('Select native KiCad interpreter')
    root = Path(__file__).resolve().parents[1]
    probe = Path(__file__).with_name('native_junction_index_probe.py')
    subprocess.run([python, str(probe), 'empty', 'single', 'paired',
                    'none', 'resolved', 'active', 'held', 'zone'],
                   cwd=root, env={**os.environ, 'PYTHONPATH': str(root)}, timeout=45, check=True)
