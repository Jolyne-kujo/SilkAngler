# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
root = Path(SPECPATH)
a = Analysis([str(root/'main.py')], pathex=[str(root)], binaries=[],
             datas=[(str(root/'signals.npz'),'.'),
                    (str(root.parent/'LICENSE'),'.'),
                    (str(root.parent/'THIRD_PARTY_NOTICES.txt'),'.')], hiddenimports=[],
             excludes=['matplotlib','pytest','IPython','pandas','scipy','numpy.f2py','PIL.ImageQt'])
# This application reads raw frames only.
a.binaries = [b for b in a.binaries if 'opencv_videoio_ffmpeg' not in b[0].lower()]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='丝之歌钓鱼助手', debug=False,
          strip=False, upx=False, console=False, icon=str(root/'float.ico'))
