"""Builds dist/CrimsonDesertNav.zip, which runs without Python.

    python -m venv build/env
    build\\env\\Scripts\\python -m pip install pyinstaller==6.22.3
    build\\env\\Scripts\\python build_exe.py
"""
import os
import shutil
import sys

import PyInstaller.__main__

HERE = os.path.dirname(os.path.abspath(__file__))
NAME, VERSION = "CrimsonDesertNav", (0, 1, 0, 0)
INFO = f"""VSVersionInfo(ffi=FixedFileInfo(filevers={VERSION}, prodvers={VERSION}), kids=[
StringFileInfo([StringTable("040904B0", [
StringStruct("FileDescription", "Unofficial Crimson Desert road navigation (read-only)"),
StringStruct("FileVersion", "0.1.0"), StringStruct("ProductName", "{NAME}"),
StringStruct("ProductVersion", "0.1.0"), StringStruct("LegalCopyright", "GPL-3.0-or-later")])]),
VarFileInfo([VarStruct("Translation", [1033, 1200])])])
"""


def main():
    os.chdir(HERE)
    os.makedirs("build", exist_ok=True)
    with open("build/version.txt", "w", encoding="utf-8") as f:
        f.write(INFO)
    PyInstaller.__main__.run([
        "nav_test.pyw", "--name", NAME, "--onedir", "--windowed", "--noupx", "--noconfirm", "--clean",
        "--icon", os.path.join(HERE, "app.ico"), "--version-file", os.path.join(HERE, "build", "version.txt"),
        "--add-data", os.path.join(HERE, "languages") + os.pathsep + "languages", "--specpath", "build"])
    for name in ("README.md", "LICENSE"):
        shutil.copy(name, os.path.join("dist", NAME))
    shutil.copy(os.path.join(sys.base_prefix, "LICENSE.txt"), os.path.join("dist", NAME, "PYTHON_LICENSE.txt"))
    print(shutil.make_archive(os.path.join("dist", NAME), "zip", "dist", NAME))


if __name__ == "__main__":
    main()
