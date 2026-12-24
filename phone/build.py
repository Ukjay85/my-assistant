"""Build the phone app: python build.py [project folder] -> MyAssistant.apk

Uses the tools in the android-tools folder. The signing key there must be kept: Android only accepts an update
signed with the same key."""
import glob
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(os.path.expanduser("~"), "android-tools")
JAVA = glob.glob(os.path.join(TOOLS, "jdk", "*", "bin"))[0]
BUILD = glob.glob(os.path.join(TOOLS, "build-tools", "*"))[0]
ANDROID = glob.glob(os.path.join(TOOLS, "platform", "*", "android.jar"))[0]
KEY = os.path.join(TOOLS, "my-assistant.keystore")
OUT = os.path.join(ROOT, "build")


def run(*command):
    env = dict(os.environ, JAVA_HOME=os.path.dirname(JAVA), PATH=JAVA + os.pathsep + os.environ["PATH"])
    done = subprocess.run(command, env=env, capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"{os.path.basename(command[0])} failed:\n{done.stdout}{done.stderr}")
    return done.stdout


def java(name, *rest):
    return run(os.path.join(JAVA, name + ".exe"), *rest)


shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(os.path.join(OUT, "classes"))
link = [os.path.join(BUILD, "aapt2.exe"), "link", "-I", ANDROID, "--manifest", os.path.join(ROOT, "AndroidManifest.xml"),
        "-o", os.path.join(OUT, "app.apk"), "--java", os.path.join(OUT, "gen"), "--min-sdk-version", "26",
        "--target-sdk-version", "35"]
if os.path.isdir(os.path.join(ROOT, "res")):
    run(os.path.join(BUILD, "aapt2.exe"), "compile", "--dir", os.path.join(ROOT, "res"), "-o", os.path.join(OUT, "res.zip"))
    link.append(os.path.join(OUT, "res.zip"))
if os.path.isdir(os.path.join(ROOT, "assets")):
    link += ["-A", os.path.join(ROOT, "assets")]
run(*link)
sources = [f for d in ("src", os.path.join("build", "gen")) for f in glob.glob(os.path.join(ROOT, d, "**", "*.java"), recursive=True)]
java("javac", "-encoding", "UTF-8", "-Xlint:-options", "-source", "11", "-target", "11", "-classpath", ANDROID,
     "-d", os.path.join(OUT, "classes"), *sources)
classes = glob.glob(os.path.join(OUT, "classes", "**", "*.class"), recursive=True)
java("java", "-cp", os.path.join(BUILD, "lib", "d8.jar"), "com.android.tools.r8.D8", "--release", "--min-api", "26",
     "--lib", ANDROID, "--output", OUT, *classes)
with zipfile.ZipFile(os.path.join(OUT, "app.apk"), "a", zipfile.ZIP_DEFLATED) as z:
    z.write(os.path.join(OUT, "classes.dex"), "classes.dex")
run(os.path.join(BUILD, "zipalign.exe"), "-f", "4", os.path.join(OUT, "app.apk"), os.path.join(OUT, "aligned.apk"))
if not os.path.exists(KEY):
    java("keytool", "-genkeypair", "-keystore", KEY, "-alias", "app", "-storepass", "my-assistant", "-keyalg", "RSA",
         "-keysize", "2048", "-validity", "20000", "-dname", "CN=My Assistant")
final = os.path.join(ROOT, "MyAssistant.apk")
signer = os.path.join(BUILD, "lib", "apksigner.jar")
java("java", "-jar", signer, "sign", "--ks", KEY, "--ks-pass", "pass:my-assistant", "--out", final,
     os.path.join(OUT, "aligned.apk"))
java("java", "-jar", signer, "verify", "--min-sdk-version", "26", final)
print("Built", final, round(os.path.getsize(final) / 1024), "KB")
