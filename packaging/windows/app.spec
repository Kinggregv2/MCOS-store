# -*- mode: python -*-
# PyInstaller: the store for Windows (build.ps1) and Mac (mac-kit), one folder.
import os

root = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
src = os.path.join(root, "src")
datas = [(os.path.join(root, "data", "no-cover.png"), "."), (os.path.join(root, "VERSION"), ".")]
signing_root = os.path.join(root, "data", "mcos-signing-root.crt")
if os.path.exists(signing_root):
    datas.append((signing_root, "."))
a = Analysis([os.path.join(src, "mcos-store")], pathex=[src],
             hiddenimports=["mcos_store_admin", "mcos_store_catalog", "mcos_store_extensions", "mcos_store_github", "mcos_store_desktop"], datas=datas,
             excludes=["tkinter"], runtime_hooks=[os.path.join(SPECPATH, "runtime.py")])
pyz = PYZ(a.pure)
utf8 = [("X utf8_mode=1", None, "OPTION")]  # files are UTF-8, like on Linux
icon = os.path.join(root, "data", "icon.png")
icon = icon if os.path.exists(icon) else "NONE"
gui = EXE(pyz, a.scripts, utf8, exclude_binaries=True, name="MCOS Store", console=False, icon=icon)
coll = COLLECT(gui, a.binaries, a.datas, name="MCOS Store")
