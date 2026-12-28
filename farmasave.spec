# -*- mode: python ; coding: utf-8 -*-

import os
import sys
from PyInstaller.utils.hooks import collect_data_files

try:
    from flet_cli.__pyinstaller.utils import get_flet_bin_path
except Exception:
    get_flet_bin_path = None

datas = [('src/assets', 'assets')]
datas += collect_data_files('flet', includes=['**/*.json'])

if get_flet_bin_path is not None:
    flet_bin = get_flet_bin_path()
    if flet_bin and os.path.isdir(flet_bin):
        datas.append((flet_bin, 'flet_desktop/app'))

hiddenimports = [
    'flet_desktop',
    'fpdf',
    'PIL.Image',
    'PIL.ImageDraw',
    'PIL.ImageFont',
    'PIL.PngImagePlugin',
    'qrcode.image.pil',
]

excludes = [
    'setuptools', 'pkg_resources', 'wheel', '_distutils_hack', 'pip',
    '_pyrepl', 'doctest', 'pdb', 'pydoc', 'test', 'watchdog',
    'tkinter', '_tkinter',
    'pygments', 'markdown_it', 'mdurl', 'oauthlib',
    'flet.cli', 'flet.testing', 'flet.pytest_plugin',
    'flet.auth', 'flet.canvas', 'flet.utils.griffe_deprecations',
    'PIL.AvifImagePlugin', 'PIL.WebPImagePlugin',
    'PIL.ImageCms', 'PIL.SpiderImagePlugin',
]

a = Analysis(
    [os.path.join('src', 'main.py')],
    pathex=['src'],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

_DROP_PIL_SUBSTRINGS = ('_avif', '_imagingft', '_webp', '_imagingcms')
_DUP_FLUTTER_SUBSTRINGS = (
    'libmpv', 'flutter_windows', 'libflutter_linux', 'libegl', 'libglesv2',
    'd3dcompiler_47', 'vk_swiftshader', 'vulkan-1', 'rive_native',
    '_plugin.dll', '_plugin.so', 'dartjni', 'flutter_local_notifications',
)


def _keep_binary(entry):
    dest_norm = entry[0].replace('\\', '/').lower()
    if any(sub in dest_norm for sub in _DROP_PIL_SUBSTRINGS):
        return False
    if not dest_norm.startswith('flet_desktop/app/') and any(
        sub in dest_norm for sub in _DUP_FLUTTER_SUBSTRINGS
    ):
        return False
    return True


a.binaries = [item for item in a.binaries if _keep_binary(item)]

pyz = PYZ(a.pure)

exe_args = [pyz, a.scripts]
if sys.platform == 'win32':
    from PyInstaller.building.api import Splash
    splash = Splash(
        'src/assets/splash.jpg',
        binaries=a.binaries,
        datas=a.datas,
        text_pos=None,
        text_size=12,
        minify_script=True,
        always_on_top=True,
    )
    exe_args += [splash, splash.binaries]

exe_args += [a.binaries, a.datas, []]

exe = EXE(
    *exe_args,
    name='PharmaSave',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='src/assets/icon.png',
)
