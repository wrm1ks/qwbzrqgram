#!/usr/bin/env python3
"""Prepare or sanitize an upstream Telegram Android checkout for QWBZRQGRAM."""
from pathlib import Path
import os
import re
import sys

root = Path(os.environ["UPSTREAM_DIR"]).resolve()
build_vars = root / "TMessagesProj/src/main/java/org/telegram/messenger/BuildVars.java"

if len(sys.argv) > 1 and sys.argv[1] == "--sanitize":
    if not build_vars.is_file():
        raise SystemExit("BuildVars.java not found; refusing to package an incomplete source tree.")
    data = build_vars.read_text(encoding="utf-8")
    data, n1 = re.subn(r"public static int APP_ID = [0-9]+;", "public static int APP_ID = 0;", data, count=1)
    data, n2 = re.subn(r'public static String APP_HASH = "[^"]*";', 'public static String APP_HASH = "";', data, count=1)
    if n1 != 1 or n2 != 1:
        raise SystemExit("Could not safely remove credentials from source archive.")
    build_vars.write_text(data, encoding="utf-8")
    print("Sanitized API credentials from the distributable source tree.")
    raise SystemExit(0)

api_id = os.environ.get("TG_API_ID", "").strip()
api_hash = os.environ.get("TG_API_HASH", "").strip()
if not api_id.isdigit() or not re.fullmatch(r"[0-9a-fA-F]{32}", api_hash):
    raise SystemExit("Invalid Telegram API credentials: check TG_API_ID and TG_API_HASH secrets.")

props = root / "gradle.properties"
data = props.read_text(encoding="utf-8")
data, v1 = re.subn(r"(?m)^APP_VERSION_CODE=.*$", "APP_VERSION_CODE=1", data, count=1)
data, v2 = re.subn(r"(?m)^APP_VERSION_NAME=.*$", "APP_VERSION_NAME=0.1.0", data, count=1)
# Use our own application ID; Firebase's upstream config is not registered for this package.
data, v3 = re.subn(r"(?m)^APP_PACKAGE=.*$", "APP_PACKAGE=app.qwbzrqgram.client", data, count=1)
if (v1, v2, v3) != (1, 1, 1):
    raise SystemExit("Could not safely update upstream gradle.properties; upstream layout changed.")
props.write_text(data, encoding="utf-8")

# The upstream standalone module applies Google's Services Gradle plugin, which
# rejects our independent application ID because it is not registered in Telegram's
# Firebase project. Keep the Firebase libraries in the app, but do not bind this fork
# to Telegram's Firebase project. Push delivery needs a separate QWBZRQGRAM Firebase
# registration if/when we decide to enable it.
standalone_gradle = root / "TMessagesProj_AppStandalone/build.gradle"
data = standalone_gradle.read_text(encoding="utf-8")
firebase_plugin_line = "apply plugin: 'com.google.gms.google-services'"
firebase_plugin_count = data.count(firebase_plugin_line)
if firebase_plugin_count != 1:
    raise SystemExit("Could not safely disable the upstream Google Services plugin.")
data = data.replace(firebase_plugin_line, "", 1)
standalone_gradle.write_text(data, encoding="utf-8")

data = build_vars.read_text(encoding="utf-8")
data, n1 = re.subn(r"public static int APP_ID = [0-9]+;", f"public static int APP_ID = {api_id};", data, count=1)
data, n2 = re.subn(r'public static String APP_HASH = "[^"]*";', f'public static String APP_HASH = "{api_hash}";', data, count=1)
if n1 != 1 or n2 != 1:
    raise SystemExit("Could not safely patch BuildVars.java; upstream layout changed.")
build_vars.write_text(data, encoding="utf-8")

strings = root / "TMessagesProj/src/main/res/values/strings.xml"
data = strings.read_text(encoding="utf-8")
data, n = re.subn(r'(<string name="AppName">).*?(</string>)', r'\1QWBZRQGRAM\2', data, count=1)
if n != 1:
    raise SystemExit("Could not find AppName string.")
strings.write_text(data, encoding="utf-8")

icon = root / "TMessagesProj/src/main/res/drawable/qwbzrqgram_launcher.xml"
icon.write_text("""<?xml version="1.0" encoding="utf-8"?>
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="108dp"
    android:height="108dp"
    android:viewportWidth="108"
    android:viewportHeight="108">
    <path android:fillColor="#17152B" android:pathData="M0,0h108v108h-108z"/>
    <path android:fillColor="#8B72F8" android:pathData="M24,25h60a12,12 0,0 1,12 12v31a12,12 0,0 1,-12 12h-24l-19,14v-14h-17a12,12 0,0 1,-12 -12v-31a12,12 0,0 1,12 -12z"/>
    <path android:fillColor="#FFFFFF" android:pathData="M37,48a5,5 0,1 0,0 10a5,5 0,1 0,0 -10M54,48a5,5 0,1 0,0 10a5,5 0,1 0,0 -10M71,48a5,5 0,1 0,0 10a5,5 0,1 0,0 -10"/>
</vector>
""", encoding="utf-8")

manifest = root / "TMessagesProj/config/release/AndroidManifest_standalone.xml"
data = manifest.read_text(encoding="utf-8")
data = data.replace('android:icon="@mipmap/ic_launcher_sa"', 'android:icon="@drawable/qwbzrqgram_launcher"')
data = data.replace('android:roundIcon="@mipmap/ic_launcher_sa"', 'android:roundIcon="@drawable/qwbzrqgram_launcher"')
manifest.write_text(data, encoding="utf-8")

print("Prepared QWBZRQGRAM branding and app credentials.")
