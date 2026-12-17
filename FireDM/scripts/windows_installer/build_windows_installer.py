#!/usr/bin/env python3
"""
Build a Windows installer for FireDM (Inno Setup + cx_Freeze).

Usage (Windows):
    python -m pip install -r requirements.txt
    python -m pip install cx_Freeze
    python scripts/windows_installer/build_windows_installer.py

Requirements:
    - Python 3.10+ on Windows
    - Inno Setup 6 installed (ISCC.exe in PATH or installed in a standard location)
    - FFmpeg "ffmpeg.exe" (+ optional ffprobe.exe); passed with --ffmpeg-dir,
      found in ./ffmpeg, ./bin, PATH, or downloaded automatically
    - Deno "deno.exe" (JavaScript runtime for YouTube); passed with --deno,
      found in ./deno.exe, ./bin, PATH, or downloaded automatically
    - Node.js can be used instead of Deno if Deno can't be bundled, but Deno is
      preferred by yt-dlp. If no runtime is found and downloads are disabled,
      the app still works but some YouTube formats may be missing.

Options:
    --skip-tools        don't bundle ffmpeg / deno
    --no-download-tools don't auto-download missing ffmpeg / deno
    --skip-installer    build only the cx_Freeze app folder, don't run Inno Setup
    --iscc PATH         path to Inno Setup compiler ISCC.exe
    --ffmpeg-dir PATH   folder containing ffmpeg.exe
    --deno PATH         path to deno.exe
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

# --------------------------------------------------------------------------------------
# paths
# --------------------------------------------------------------------------------------

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parents[1]          # .../FireDM
REPO_ROOT = PROJECT_ROOT.parent               # repo root
BUILD_DIR = SCRIPT_DIR / 'build'
APP_BUILD_DIR = BUILD_DIR / 'FireDM'
DIST_DIR = PROJECT_ROOT / 'dist'
ICON_FILE = PROJECT_ROOT / 'icons' / '48_32_16.ico'
ISS_FILE = SCRIPT_DIR / 'FireDM_Installer.iss'
LAUNCHER = SCRIPT_DIR / 'FireDM_GUI.py'

# make project imports work
sys.path.insert(0, str(PROJECT_ROOT))

# version
version_module = {}
with open(PROJECT_ROOT / 'firedm' / 'version.py', encoding='utf-8') as f:
    exec(f.read(), version_module)
VERSION = version_module.get('__version__', '1.0.0')

APP_NAME = 'FireDM'

# --------------------------------------------------------------------------------------
# tool discovery
# --------------------------------------------------------------------------------------

FFMPEG_DOWNLOAD_URL = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip'
DENO_DOWNLOAD_URL = 'https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip'


def log(msg):
    print(f'[build] {msg}', flush=True)


def find_exe(name, extra_dirs=()):
    """find executable in extra folders, app folders, then PATH"""
    exe_name = name if name.lower().endswith('.exe') else name + '.exe'

    candidates = []
    for folder in extra_dirs:
        candidates.append(Path(folder) / exe_name)

    candidates += [
        PROJECT_ROOT / exe_name,
        PROJECT_ROOT / 'bin' / exe_name,
        PROJECT_ROOT / 'ffmpeg' / exe_name,
        PROJECT_ROOT / 'tools' / exe_name,
        REPO_ROOT / exe_name,
        REPO_ROOT / 'bin' / exe_name,
    ]

    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()

    found = shutil.which(name) or shutil.which(exe_name)
    return Path(found).resolve() if found else None


def find_iscc(explicit_path=None):
    """locate Inno Setup compiler"""
    if explicit_path:
        p = Path(explicit_path)
        if p.is_file():
            return p.resolve()
        p2 = p / 'ISCC.exe'
        if p2.is_file():
            return p2.resolve()
        raise FileNotFoundError(f'ISCC.exe not found at {explicit_path}')

    found = shutil.which('ISCC') or shutil.which('iscc') or shutil.which('ISCC.exe')
    if found:
        return Path(found).resolve()

    local = os.getenv('LOCALAPPDATA', '')
    username_home = Path.home()
    program_files = os.getenv('ProgramFiles', r'C:\Program Files')
    program_files_x86 = os.getenv('ProgramFiles(x86)', r'C:\Program Files (x86)')

    candidates = [
        Path(program_files_x86) / 'Inno Setup 6' / 'ISCC.exe',
        Path(program_files) / 'Inno Setup 6' / 'ISCC.exe',
        Path(local) / 'Programs' / 'Inno Setup 6' / 'ISCC.exe',
        username_home / 'AppData' / 'Local' / 'Programs' / 'Inno Setup 6' / 'ISCC.exe',
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()

    raise FileNotFoundError(
        'Inno Setup compiler (ISCC.exe) not found. Install Inno Setup 6: '
        'winget install JRSoftware.InnoSetup, or pass --iscc PATH'
    )


def download_file(url, target):
    log(f'downloading {url}')
    target.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(url, target)


def ensure_ffmpeg(allow_download=True):
    """return folder containing ffmpeg.exe"""
    found = find_exe('ffmpeg')
    if found:
        log(f'ffmpeg found: {found}')
        return found.parent

    if not allow_download:
        return None

    # download + extract BtbN FFmpeg
    tools_dir = BUILD_DIR / 'tools' / 'ffmpeg'
    tools_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        z_fp = Path(tmp) / 'ffmpeg.zip'
        download_file(FFMPEG_DOWNLOAD_URL, z_fp)

        with zipfile.ZipFile(z_fp, 'r') as z:
            names = z.namelist()
            normalized = [n.replace('\\', '/') for n in names]

            for original, norm in zip(names, normalized):
                norm_l = norm.lower()
                if norm_l.endswith('/bin/ffmpeg.exe') or norm_l.endswith('/ffmpeg.exe'):
                    with z.open(original) as src, open(tools_dir / 'ffmpeg.exe', 'wb') as dst:
                        shutil.copyfileobj(src, dst)
                    break
            else:
                raise RuntimeError('ffmpeg.exe not found in downloaded archive')

            # also extract ffprobe.exe if available
            for original, norm in zip(names, normalized):
                norm_l = norm.lower()
                if norm_l.endswith('/bin/ffprobe.exe') or norm_l.endswith('/ffprobe.exe'):
                    with z.open(original) as src, open(tools_dir / 'ffprobe.exe', 'wb') as dst:
                        shutil.copyfileobj(src, dst)
                    break

    if not (tools_dir / 'ffmpeg.exe').is_file():
        raise RuntimeError('failed to obtain ffmpeg.exe')

    return tools_dir


def ensure_deno(allow_download=True):
    """return path to deno.exe"""
    found = find_exe('deno')
    if found:
        log(f'deno found: {found}')
        return found

    if not allow_download:
        return None

    tools_dir = BUILD_DIR / 'tools' / 'deno'
    tools_dir.mkdir(parents=True, exist_ok=True)
    target = tools_dir / 'deno.exe'

    with tempfile.TemporaryDirectory() as tmp:
        z_fp = Path(tmp) / 'deno.zip'
        download_file(DENO_DOWNLOAD_URL, z_fp)
        with zipfile.ZipFile(z_fp, 'r') as z:
            for member in z.namelist():
                if member.lower().endswith('deno.exe'):
                    with z.open(member) as src, open(target, 'wb') as dst:
                        shutil.copyfileobj(src, dst)
                    break
            else:
                raise RuntimeError('deno.exe not found in downloaded archive')

    if not target.is_file():
        raise RuntimeError('failed to obtain deno.exe')

    return target


# --------------------------------------------------------------------------------------
# cx_Freeze build
# --------------------------------------------------------------------------------------

def build_app():
    from cx_Freeze import Executable, setup  # noqa

    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR, ignore_errors=True)
    APP_BUILD_DIR.mkdir(parents=True, exist_ok=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    packages = [
        # app
        'firedm',
        'firedm.tkview',
        'firedm.controller',
        'firedm.video',
        'firedm.brain',
        'firedm.worker',
        'firedm.systray',
        'firedm.update',
        # tkinter / gui
        'tkinter',
        'tkinter.ttk',
        'tkinter.font',
        'tkinter.filedialog',
        'tkinter.messagebox',
        'PIL',
        'PIL.Image',
        'PIL.ImageTk',
        'awesometkinter',
        # download engine
        'pycurl',
        'certifi',
        # video extractors
        'yt_dlp',
        'yt_dlp_ejs',
        'youtube_dl',
        'plyer',
        'pystray',
        'packaging',
    ]

    excludes = [
        'numpy', 'test', 'tests', 'unittest', 'setuptools', 'PySide2', 'PySide6',
        'PyQt5', 'PyQt6', 'wx', 'matplotlib', 'notebook', 'IPython', 'scipy',
        'pandas', 'cv2', 'torch', 'tensorflow',
    ]

    include_files = []
    if ICON_FILE.is_file():
        include_files.append((str(ICON_FILE), 'FireDM.ico'))

    log('building FireDM app folder with cx_Freeze ...')
    setup(
        name=APP_NAME,
        version=VERSION,
        description='FireDM Download Manager',
        author='FireDM',
        options={
            'build_exe': {
                'build_exe': str(APP_BUILD_DIR),
                'packages': packages,
                'excludes': excludes,
                'includes': [],
                'include_files': include_files,
                'include_msvcr': True,
                'optimize': 1,
            }
        },
        executables=[
            Executable(
                str(LAUNCHER),
                base='gui',
                target_name='FireDM.exe',
                icon=str(ICON_FILE) if ICON_FILE.is_file() else None,
                copyright='FireDM - GNU LGPLv3',
                shortcut_name='FireDM',
                shortcut_dir='ProgramMenuFolder',
            )
        ],
        script_args=['build'],
    )


def copy_tools(skip_tools=False, allow_download=True, ffmpeg_dir=None, deno_path=None):
    if skip_tools:
        return

    # ---------------- FFmpeg ----------------
    ffmpeg_folder = None
    if ffmpeg_dir:
        ffmpeg_folder = Path(ffmpeg_dir).resolve()
    else:
        try:
            ffmpeg_folder = ensure_ffmpeg(allow_download=allow_download)
        except Exception as e:
            log(f'warning: ffmpeg not bundled: {e}')

    if ffmpeg_folder:
        ffmpeg_exe = ffmpeg_folder / 'ffmpeg.exe'
        if ffmpeg_exe.is_file():
            shutil.copy2(ffmpeg_exe, APP_BUILD_DIR / 'ffmpeg.exe')
            log(f'bundled ffmpeg: {ffmpeg_exe}')

        ffprobe_exe = ffmpeg_folder / 'ffprobe.exe'
        if ffprobe_exe.is_file():
            shutil.copy2(ffprobe_exe, APP_BUILD_DIR / 'ffprobe.exe')
            log(f'bundled ffprobe: {ffprobe_exe}')
    else:
        log('warning: ffmpeg.exe was not bundled; app will try to find/download it at runtime')

    # ---------------- Deno (JavaScript runtime for yt-dlp / YouTube) ----------------
    deno_exe = None
    if deno_path:
        deno_exe = Path(deno_path).resolve()
    else:
        try:
            deno_exe = ensure_deno(allow_download=allow_download)
        except Exception as e:
            log(f'warning: deno not bundled: {e}')

    if deno_exe and deno_exe.is_file():
        shutil.copy2(deno_exe, APP_BUILD_DIR / 'deno.exe')
        log(f'bundled deno: {deno_exe}')
    else:
        log('warning: deno.exe was not bundled; yt-dlp will try Node/Bun or reduced formats')


def build_installer(iscc_path=None):
    iscc = find_iscc(iscc_path)

    iss_args = [
        str(iscc),
        str(ISS_FILE),
        f'/DMyAppVersion={VERSION}',
        f'/DMyBuildDir={APP_BUILD_DIR}',
        f'/DMyOutputDir={DIST_DIR}',
        f'/DMyIconFile={ICON_FILE}',
    ]

    log('building Windows installer with Inno Setup ...')
    log(' '.join(iss_args))
    subprocess.run(iss_args, check=True)

    output_fp = DIST_DIR / f'{APP_NAME}_Setup_{VERSION}.exe'
    if output_fp.is_file():
        log(f'installer created: {output_fp}')
    else:
        log(f'Inno Setup finished; check {DIST_DIR}')


# --------------------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description='Build FireDM Windows installer')
    parser.add_argument('--skip-tools', action='store_true', help='do not bundle ffmpeg / deno')
    parser.add_argument('--no-download-tools', action='store_true', help='do not auto-download missing tools')
    parser.add_argument('--skip-installer', action='store_true', help='build app folder only, no Inno Setup')
    parser.add_argument('--iscc', help='path to Inno Setup ISCC.exe')
    parser.add_argument('--ffmpeg-dir', help='folder containing ffmpeg.exe (and ffprobe.exe)')
    parser.add_argument('--deno', help='path to deno.exe')
    args = parser.parse_args()

    if os.name != 'nt':
        log('warning: this build script targets Windows; cx_Freeze Windows builds must run on Windows')

    build_app()
    copy_tools(
        skip_tools=args.skip_tools,
        allow_download=not args.no_download_tools,
        ffmpeg_dir=args.ffmpeg_dir,
        deno_path=args.deno,
    )

    if not args.skip_installer:
        build_installer(iscc_path=args.iscc)

    log('done')


if __name__ == '__main__':
    main()
