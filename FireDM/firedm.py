#!/usr/bin/env python3   
"""
    FireDM

    multi-connections internet download manager, based on "LibCurl", and "youtube_dl".

    :copyright: (c) 2019-2021 by Mahmoud Elshahat.
    :license: GNU LGPLv3, see LICENSE for more details.
"""

import os
import sys

# If this script is launched with a Python interpreter that does not have
# FireDM's dependencies installed (e.g. double-clicking firedm.py uses the
# system Python, while the project dependencies live in .venv), restart
# once with the project virtual-environment interpreter instead of dying
# with ModuleNotFoundError. GUI launches (no arguments) use pythonw.exe so
# no console window flashes on screen.
try:
    import certifi  # noqa: F401
    import pycurl  # noqa: F401
except ImportError:
    _here = os.path.dirname(os.path.abspath(__file__))
    _venv_dir = os.path.join(_here, '.venv')
    if os.name == 'nt':
        _names = ('pythonw.exe', 'python.exe') if len(sys.argv) < 2 else ('python.exe', 'pythonw.exe')
        _candidates = [os.path.join(_venv_dir, 'Scripts', n) for n in _names]
    else:
        _candidates = [os.path.join(_venv_dir, 'bin', 'python')]
    _venv_python = next((c for c in _candidates if os.path.isfile(c)), None)
    if _venv_python and os.environ.get('FIREDM_VENV_REEXEC') != '1' \
            and os.path.realpath(sys.executable) != os.path.realpath(_venv_python):
        os.environ['FIREDM_VENV_REEXEC'] = '1'
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        os.execv(_venv_python, [_venv_python, os.path.abspath(__file__)] + sys.argv[1:])

from firedm import FireDM

FireDM.main()
