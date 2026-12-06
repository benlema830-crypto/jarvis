"""Build Jarvis's app for the bedroom projector (projector_app/) into data/projector-app.apk.

    .venv\\Scripts\\python.exe scripts\\build_projector_app.py

projector.py installs the result on the projector the next time it shows one of Jarvis's pages there. Run this
again after changing projector_app/ (and raise the version in its manifest and in projector.APP_VERSION).

It needs Java to run (a plain runtime is enough: the compiler is a download too). The first run downloads Google's
Android build tools, the Android 9 library and the Eclipse Java compiler into vendor/android-build (about 140 MB,
not kept in git); each must match the checksum below, which is what was downloaded and used on 2026-12-05.
The app is signed with a key made here on the first run (data/projector-app.keystore). The projector only takes
an update signed with the same key, so if that file is lost the app has to be uninstalled once before the next one.
"""
import hashlib
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "projector_app"
TOOLS = ROOT / "vendor" / "android-build"
WORK = TOOLS / "work"
APK = ROOT / "data" / "projector-app.apk"
KEYSTORE = ROOT / "data" / "projector-app.keystore"
PASSWORD = "android"     # the key signs one home-made app for one projector; it guards nothing else
DOWNLOADS = {
    "build-tools.zip": ("https://dl.google.com/android/repository/build-tools_r34-windows.zip",
                        "9be665ad74ef22bf0e489b37db465074484df79b95f26d759945d5c25a47b326"),
    "platform.zip": ("https://dl.google.com/android/repository/platform-28_r06.zip",
                     "8452dbbf9668a428abb243c4f02a943b7aa83af3cca627629a15c4c09f28e7bd"),
    "ecj.jar": ("https://repo1.maven.org/maven2/org/eclipse/jdt/ecj/3.33.0/ecj-3.33.0.jar",
                "f7686c4960cf70c2ebc5c500a73a8cfc04541b730c18f1c5c21329889b137f45"),
}
BUILD_TOOLS, ANDROID = TOOLS / "bt" / "android-14", TOOLS / "pf" / "android-9" / "android.jar"
FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def run(*command):
    done = subprocess.run([str(part) for part in command], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=300, creationflags=FLAGS)
    if done.returncode:
        raise SystemExit(f"{Path(str(command[0])).name} failed:\n{(done.stdout + done.stderr).strip()[-2000:]}")
    return done.stdout


def tools():
    """The build tools in place, downloaded and checked on the first run."""
    TOOLS.mkdir(parents=True, exist_ok=True)
    for name, (address, checksum) in DOWNLOADS.items():
        path = TOOLS / name
        if not path.exists():
            print(f"downloading {name}")
            urllib.request.urlretrieve(address, path)
        if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
            raise SystemExit(f"{path} is not the file this was built with (checksum differs). Delete it to download "
                             "again; a new version is a deliberate change to DOWNLOADS.")
    for name, folder, marker in (("build-tools.zip", TOOLS / "bt", BUILD_TOOLS / "aapt2.exe"),
                                 ("platform.zip", TOOLS / "pf", ANDROID)):
        if not marker.exists():
            with zipfile.ZipFile(TOOLS / name) as packed:
                packed.extractall(folder)


def pictures(folder):
    """Its icon on the projector's home screen: the night display's red ring on black, square and as a banner."""
    from PIL import Image, ImageDraw
    folder.mkdir(parents=True)
    for name, (width, height) in (("icon", (192, 192)), ("banner", (320, 180))):
        big = Image.new("RGB", (width * 4, height * 4), "black")
        draw, cx, cy, r = ImageDraw.Draw(big), width * 2, height * 2, min(width, height) * 4 * .3
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline="#f01e14", width=round(r * .2))
        draw.ellipse((cx - r / 3, cy - r / 3, cx + r / 3, cy + r / 3), fill="#f01e14")
        big.resize((width, height), Image.LANCZOS).save(folder / f"{name}.png")


def main():
    java, keytool = shutil.which("java"), shutil.which("keytool")
    if not java or not keytool:
        raise SystemExit("Java isn't installed (java and keytool are needed), so the app can't be built.")
    tools()
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    pictures(WORK / "res" / "drawable")
    run(BUILD_TOOLS / "aapt2.exe", "compile", "--dir", WORK / "res", "-o", WORK / "res.zip")
    run(BUILD_TOOLS / "aapt2.exe", "link", "-o", WORK / "bare.apk", "-I", ANDROID,
        "--manifest", SOURCE / "AndroidManifest.xml", "-A", SOURCE / "assets", WORK / "res.zip")
    run(java, "-jar", TOOLS / "ecj.jar", "-source", "1.8", "-target", "1.8", "-nowarn", "-bootclasspath", ANDROID,
        "-d", WORK / "classes", SOURCE / "src")
    run(java, "-cp", BUILD_TOOLS / "lib" / "d8.jar", "com.android.tools.r8.D8", "--lib", ANDROID, "--min-api", "24",
        "--output", WORK, *sorted((WORK / "classes").rglob("*.class")))
    with zipfile.ZipFile(WORK / "bare.apk", "a", zipfile.ZIP_DEFLATED) as apk:
        apk.write(WORK / "classes.dex", "classes.dex")
    run(BUILD_TOOLS / "zipalign.exe", "-f", "4", WORK / "bare.apk", WORK / "aligned.apk")
    KEYSTORE.parent.mkdir(exist_ok=True)
    if not KEYSTORE.exists():
        run(keytool, "-genkeypair", "-keystore", KEYSTORE, "-storepass", PASSWORD, "-keypass", PASSWORD,
            "-alias", "jarvis", "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
            "-dname", "CN=Jarvis projector app")
    run(java, "-jar", BUILD_TOOLS / "lib" / "apksigner.jar", "sign", "--ks", KEYSTORE, "--ks-pass",
        f"pass:{PASSWORD}", "--ks-key-alias", "jarvis", "--out", APK, WORK / "aligned.apk")
    run(java, "-jar", BUILD_TOOLS / "lib" / "apksigner.jar", "verify", APK)
    print(f"built {APK} ({APK.stat().st_size:,} bytes)")


if __name__ == "__main__":
    sys.exit(main())
