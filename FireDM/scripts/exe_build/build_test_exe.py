#!/usr/bin/env python3
"""
    FireDM -- test build for Windows (cx_Freeze)

    Builds a runnable copy of FireDM you can start by double-clicking:

        <workspace>\\dist\\FireDM\\FireDM-GUI.exe  (GUI, no console window)
        <workspace>\\dist\\FireDM\\firedm.exe      (console build, for CLI use)

    (The two names must differ by more than case: on Windows
    FireDM.exe and firedm.exe would be the same file.)

    Run it with the project venv interpreter, from anywhere:

        FireDM\\.venv\\Scripts\\python.exe FireDM\\scripts\\exe_build\\build_test_exe.py

    Pass "msi" to also create a Windows installer:

        FireDM\\.venv\\Scripts\\python.exe FireDM\\scripts\\exe_build\\build_test_exe.py msi

    which writes dist\\FireDM-<version>-win64.msi (per-machine install
    into Program Files\\FireDM with a Start Menu shortcut, via
    cx_Freeze's bdist_msi). The dist\\FireDM folder build is refreshed
    as part of the same run. Requires the `msilib` module on
    Python 3.13+ (pip package `python-msilib`); it is installed
    automatically if missing.

    Unlike exe-fullbuild.py this script does not download anything:
    it freezes the packages already installed in the venv and, if an
    `ffmpeg` is found on PATH (or next to it, `ffprobe`), copies those
    executables next to FireDM.exe so video/audio merging works without
    a system install. If ffmpeg is not found the build still succeeds;
    FireDM will offer to download ffmpeg at runtime, or use one from PATH.

    The previous build folder dist\\FireDM is deleted and recreated.
"""

import os
import shutil
import subprocess
import sys
import uuid

# "msi" mode: cx_Freeze's bdist_msi needs `msilib`, which was removed from
# the standard library in Python 3.13 (it now ships as the `python-msilib`
# pip package). Install it on demand, before cx_Freeze is imported.
_msi_mode = "msi" in sys.argv[1:]
if _msi_mode:
    try:
        import msilib  # noqa: F401
    except ImportError:
        print("msilib not found, installing python-msilib ...")
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "python-msilib"],
            check=True,
        )

from cx_Freeze import Executable, setup

APP_NAME = "FireDM"

# <workspace>/FireDM/scripts/exe_build/build_test_exe.py -> project = .../FireDM
_fp = os.path.realpath(os.path.abspath(__file__))
_current_folder = os.path.dirname(_fp)
_project_folder = os.path.dirname(os.path.dirname(_current_folder))
_workspace_folder = os.path.dirname(_project_folder)

# cx_Freeze finds the local `firedm` package through sys.path
sys.path.insert(0, _project_folder)

# to run setup.py directly: "build" freezes the app folder,
# "msi" additionally packages it into an .msi installer
_command_args = [a for a in sys.argv[1:] if a != "msi"]
_setup_command = "bdist_msi" if _msi_mode else "build"
if _setup_command not in _command_args:
    _command_args.append(_setup_command)
sys.argv = [sys.argv[0], *_command_args]

# get version
_version = {}
with open(os.path.join(_project_folder, "firedm", "version.py")) as f:
    exec(f.read(), _version)
version = _version["__version__"]

main_script_path = os.path.join(_project_folder, "firedm.py")
icon_path = os.path.join(_project_folder, "icons", "48_32_16.ico")

# output folder: <workspace>/dist/FireDM
app_folder = os.path.join(_workspace_folder, "dist", APP_NAME)
if os.path.normpath(app_folder) != os.path.join(
    _workspace_folder, "dist", APP_NAME
):
    raise RuntimeError(f"refusing to clean unexpected folder: {app_folder}")
print(f"Building {APP_NAME} {version} -> {app_folder}")
# Keep settings/download list from a previous portable build: the app
# stores them next to the exe, and rebuilding should not wipe them.
_preserved = {}
for _name in ("setting.cfg", "downloads.dat", "thumbnails.dat", "user_themes.cfg"):
    _fp = os.path.join(app_folder, _name)
    if os.path.isfile(_fp):
        with open(_fp, "rb") as fh:
            _preserved[_name] = fh.read()
shutil.rmtree(app_folder, ignore_errors=True)
shutil.rmtree(os.path.join(_workspace_folder, "build"), ignore_errors=True)

# Import names (not pip names) of everything firedm.py / firedm package needs.
# `packages` freezes the package together with all of its submodules.
packages = [
    "firedm",
    "tkinter",
    "PIL",
    "certifi",
    "pycurl",
    "yt_dlp",
    "yt_dlp_ejs",
    "youtube_dl",
    "awesometkinter",
    "pystray",
    "plyer",
]

excludes = [
    "numpy",
    "pandas",
    "scipy",
    "PySide2",
    "PySide6",
    "PyQt5",
    "PyQt6",
    "test",
    "tests",
    "unittest",
]

# Files cx_Freeze would not know to copy from a loose package layout.
# certifi: utils.py passes certifi.where() (cacert.pem) to pycurl as CAINFO,
# so the .pem must exist in lib/certifi next to the frozen code.
# yt_dlp_ejs: ships JS solver files loaded at runtime via importlib.resources.
# These go through include_files (not post-build copies) so that the MSI
# staging tree -- copied from the build_exe output -- contains them too.
def _package_data_include_files(pkg_dir_name):
    """(src, dest) pairs for the non-.py data files of an installed package."""
    src = None
    for entry in sys.path:
        candidate = os.path.join(entry, pkg_dir_name)
        if os.path.isdir(candidate):
            src = candidate
            break
    if not src:
        print(f"warning: package folder not found: {pkg_dir_name}")
        return []
    pairs = []
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            if name.endswith((".py", ".pyc")):
                continue
            rel = os.path.relpath(os.path.join(root, name), src)
            pairs.append(
                (
                    os.path.join(root, name),
                    os.path.join("lib", pkg_dir_name, rel),
                )
            )
    return pairs


include_files = []
for _pkg in ("certifi", "yt_dlp_ejs"):
    include_files += _package_data_include_files(_pkg)

# ffmpeg/ffprobe next to the executables (check_ffmpeg() looks there first)
_ffmpeg = shutil.which("ffmpeg")
if _ffmpeg:
    for _exe in ("ffmpeg.exe", "ffprobe.exe"):
        _src = os.path.join(os.path.dirname(_ffmpeg), _exe)
        if os.path.isfile(_src):
            include_files.append((_src, _exe))
else:
    print("warning: ffmpeg not found on PATH, not bundled into the build")

executables = [
    Executable(
        main_script_path,
        base="gui",
        target_name=f"{APP_NAME}-GUI.exe",
        icon=icon_path,
        # used by bdist_msi for the Start Menu shortcut (ignored for the
        # plain folder build); this must be executables[0] because
        # cx_Freeze's "launch on finish" launches the first executable
        shortcut_name=APP_NAME,
        shortcut_dir="ProgramMenuFolder",
    ),
    Executable(
        main_script_path,
        base="console",
        target_name="firedm.exe",
        icon=icon_path,
    ),
]

# Stable GUIDs for the MSI: the upgrade code never changes (future
# versions upgrade in place instead of side-by-side), the product code
# is derived from the version so a rebuild of the same version keeps
# the same identity. Derived deterministically, nothing to look up.
_app_url = "https://github.com/afzl-wtu/firedm"
_upgrade_code = (
    "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, f"{_app_url}#upgrade")).upper() + "}"
)
_product_code = (
    "{"
    + str(uuid.uuid5(uuid.NAMESPACE_URL, f"{_app_url}#product-{version}")).upper()
    + "}"
)

_msi_path = os.path.join(_workspace_folder, "dist", f"{APP_NAME}-{version}-win64.msi")

_build_exe_options = {
    "packages": packages,
    "excludes": excludes,
    "include_files": include_files,
    # keep packages as loose folders in lib/ (not a zip) so data
    # files such as certifi/cacert.pem stay reachable by path
    "zip_exclude_packages": ["*"],
    "build_exe": app_folder,
    "include_msvcr": True,
}

setup_options = {"build_exe": _build_exe_options}
if _msi_mode:
    setup_options["bdist_msi"] = {
        # per-machine install: Program Files\\FireDM (UAC prompt on install)
        "all_users": True,
        "upgrade_code": _upgrade_code,
        "product_code": _product_code,
        "product_name": APP_NAME,
        "product_version": version,
        "dist_dir": os.path.join(_workspace_folder, "dist"),
        "output_name": os.path.basename(_msi_path),
        "install_icon": icon_path,
        "launch_on_finish": True,
        "summary_data": {
            "author": "Mahmoud Elshahat",
            "comments": "FireDM download manager setup",
            "keywords": "download manager, youtube, yt-dlp, firedm",
        },
    }

setup(
    name=APP_NAME,
    version=version,
    description="FireDM Download Manager (test build)",
    author="Mahmoud Elshahat",
    author_email="info.pyidm@gmail.com",
    url=_app_url,
    options=setup_options,
    executables=executables,
)

# ---------------------------------------------------------------------------
# Post-processing
# ---------------------------------------------------------------------------
_lib = os.path.join(app_folder, "lib")


def _copy_package_data(pkg_dir_name):
    """Copy any non-.py data files of an installed package into lib/<pkg>."""
    src = None
    for entry in sys.path:
        candidate = os.path.join(entry, pkg_dir_name)
        if os.path.isdir(candidate):
            src = candidate
            break
    if not src:
        print(f"warning: package folder not found: {pkg_dir_name}")
        return
    dst = os.path.join(_lib, pkg_dir_name)
    os.makedirs(dst, exist_ok=True)
    copied = 0
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            if name.endswith((".py", ".pyc")):
                continue
            target_dir = os.path.join(dst, os.path.relpath(root, src))
            os.makedirs(target_dir, exist_ok=True)
            shutil.copy2(os.path.join(root, name), os.path.join(target_dir, name))
            copied += 1
    print(f"copied {copied} data file(s) of {pkg_dir_name} -> {dst}")


for _pkg in ("certifi", "yt_dlp_ejs"):
    _copy_package_data(_pkg)

# ffmpeg/ffprobe next to FireDM-GUI.exe (check_ffmpeg() looks there first);
# already in include_files above, this copy covers the folder build layout
if _ffmpeg:
    for _exe in ("ffmpeg.exe", "ffprobe.exe"):
        _src = os.path.join(os.path.dirname(_ffmpeg), _exe)
        if os.path.isfile(_src):
            shutil.copy2(_src, os.path.join(app_folder, _exe))
            print(f"bundled {_src}")
else:
    print("warning: ffmpeg not found on PATH, not bundled")

# short notes for whoever tests this build
with open(os.path.join(app_folder, "README-TEST.txt"), "w", encoding="utf-8") as fh:
    fh.write(
        f"""FireDM {version} -- test build
=============================

Run:  double-click FireDM-GUI.exe  (GUI)
      or firedm.exe in a terminal for command-line use, e.g.
          firedm.exe -v
          firedm.exe "https://example.com/somefile"

Settings/download list are stored next to FireDM-GUI.exe in
setting.cfg / downloads.dat in this folder (if this folder is not
writable, %APPDATA%\\.FireDM by afzal.website is used instead).

Downloads go to your Windows Downloads folder by default.

Rebuild (from the workspace root):
  FireDM\\.venv\\Scripts\\python.exe FireDM\\scripts\\exe_build\\build_test_exe.py
"""
    )

# restore settings preserved from the previous build (see above)
for _name, _data in _preserved.items():
    with open(os.path.join(app_folder, _name), "wb") as fh:
        fh.write(_data)
    print(f"preserved {_name} from previous build")

# setup() may drop a *.egg-info folder in the current directory; remove it
for _junk in ("FireDM.egg-info",):
    shutil.rmtree(os.path.join(os.getcwd(), _junk), ignore_errors=True)

print("Done ...........")
print(f"Test it: {os.path.join(app_folder, f'{APP_NAME}-GUI.exe')}")
if _msi_mode:
    print(f"Installer: {_msi_path}")
