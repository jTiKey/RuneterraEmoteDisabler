# PyInstaller settings, used by build.bat

# parts of the libraries that the app never uses, left out to keep the .exe small
UNUSED_MODULES = [
    # image formats, fonts and color profiles: the app only draws the face
    'PIL._avif', 'PIL.AvifImagePlugin', 'PIL._webp', 'PIL.WebPImagePlugin', 'PIL._imagingft', 'PIL._imagingcms',
    # encryption: the only connection is plain HTTP to the game on the same PC
    'ssl', '_ssl', '_hashlib',
    # development tools
    'pydoc', 'pydoc_data', 'unittest', 'doctest', 'pdb',
]
UNUSED_DATA = ('_tcl_data/tzdata/', '_tcl_data/msgs/', '_tk_data/msgs/', '_tk_data/images/')

a = Analysis(['ui.py'], excludes=UNUSED_MODULES)
a.datas = [item for item in a.datas if not item[0].replace('\\', '/').startswith(UNUSED_DATA)]

exe = EXE(
    PYZ(a.pure),
    a.scripts,
    a.binaries,
    a.datas,
    name='EmoteDisabler',
    icon='icon.ico',
    console=False,
    upx=False,  # compressed executables are often flagged by antiviruses
)
