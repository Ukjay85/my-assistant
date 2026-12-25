"""Build MyAssistantSetup.exe: one file that installs My Assistant on a Windows PC. Python is included in it.

Run:  python pc/build.py [folder of the Python to include]
Needs the C# compiler that comes with Windows (.NET Framework 4)."""
import glob
import os
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
PY = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.environ["LOCALAPPDATA"], "Programs", "Python", "Python315")
CSC = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), r"Microsoft.NET\Framework64\v4.0.30319\csc.exe")
OUT = os.path.join(HERE, "MyAssistantSetup.exe")
PROGRAM = ["assistant.pyw", "core.py", "cheapest.py", "mail.py", "messages.py", "sites.py", "tray.py", "watch.py", "writer.py"]
SKIP_FOLDERS = {"test", "tests", "idle_test", "idlelib", "ensurepip", "site-packages", "turtledemo", "__pycache__", "venv",
                "pydoc_data", "demos", "nmake"}
SKIP_ENDINGS = (".lib", ".sh", ".ico", ".cat", ".pyc")


def tree(zf, folder, name):
    for where, folders, files in os.walk(folder):
        folders[:] = sorted(f for f in folders if f.lower() not in SKIP_FOLDERS)
        for f in sorted(files):
            if not f.lower().endswith(SKIP_ENDINGS) and not f.lower().startswith(("_test", "_ctypes_test")):
                full = os.path.join(where, f)
                zf.write(full, name + "/" + os.path.relpath(full, folder).replace("\\", "/"))


def main():
    os.makedirs(os.path.join(HERE, "build"), exist_ok=True)
    payload = os.path.join(HERE, "build", "payload.zip")
    dll = os.path.basename(sorted(glob.glob(os.path.join(PY, "python3??.dll")))[0])
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for f in ("pythonw.exe", dll, "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
            zf.write(os.path.join(PY, f), f)
        zf.write(os.path.join(PY, "LICENSE.txt"), "Python license.txt")
        # Only these folders are used, whatever else is set up on the computer.
        zf.writestr(dll[:-4] + "._pth", dll[:-4] + ".zip\nDLLs\napp\n")
        zf.write(library(dll[:-4] + ".zip"), dll[:-4] + ".zip")
        for folder in ("DLLs", "tcl"):
            tree(zf, os.path.join(PY, folder), folder)
        for f in PROGRAM:
            zf.write(os.path.join(APP, f), "app/" + f)
        tree_keep_icons(zf, os.path.join(APP, "assets"), "app/assets")
        zf.writestr("app/installed.txt", "Put here by the installer. Saved tasks are kept in %APPDATA%\\My Assistant.\n")
        count = len(zf.namelist())
    subprocess.run([CSC, "/nologo", "/target:winexe", "/optimize+", "/warn:4", "/win32icon:" + os.path.join(APP, "assets", "logo.ico"),
                    "/resource:" + payload + ",payload.zip", "/out:" + OUT,
                    "/r:System.Windows.Forms.dll,System.Drawing.dll,System.IO.Compression.dll,System.IO.Compression.FileSystem.dll,Microsoft.CSharp.dll",
                    os.path.join(HERE, "Setup.cs")], check=True)
    print(f"{OUT}: {os.path.getsize(OUT) / 1e6:.1f} MB, {count} files inside")


def library(name):
    """Python's own library as one ready-made file, so installing copies far fewer files and is much quicker."""
    work = os.path.join(HERE, "build", "Lib")
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(os.path.join(PY, "Lib"), work, ignore=lambda folder, names: [
        n for n in names if n.lower() in SKIP_FOLDERS or n.lower().endswith(SKIP_ENDINGS)])
    subprocess.run([os.path.join(PY, "python.exe"), "-I", "-m", "compileall", "-b", "-q", work], check=True)
    packed = os.path.join(HERE, "build", name)
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_STORED) as zf:  # the installer file compresses it
        for where, folders, files in os.walk(work):
            folders.sort()
            for f in sorted(files):
                if not f.endswith(".py"):
                    full = os.path.join(where, f)
                    zf.write(full, os.path.relpath(full, work).replace("\\", "/"))
    return packed


def tree_keep_icons(zf, folder, name):
    for f in sorted(os.listdir(folder)):
        zf.write(os.path.join(folder, f), name + "/" + f)


if __name__ == "__main__":
    main()
