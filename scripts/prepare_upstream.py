#!/usr/bin/env python3
"""Prepare an upstream Telegram Android checkout for the unofficial QWBZRQGRAM build."""
from pathlib import Path
import os
import re

root = Path(os.environ["UPSTREAM_DIR"]).resolve()
api_id = os.environ.get("TG_API_ID", "").strip()
api_hash = os.environ.get("TG_API_HASH", "").strip()
if not api_id.isdigit() or not api_hash:
    raise SystemExit("Set GitHub Actions secrets TG_API_ID and TG_API_HASH before building.")

props = root / "gradle.properties"
data = props.read_text(encoding="utf-8")
data = re.sub(r"(?m)^APP_VERSION_CODE=.*$", "APP_VERSION_CODE=1", data)
data = re.sub(r"(?m)^APP_VERSION_NAME=.*$", "APP_VERSION_NAME=0.1.0", data)
data = re.sub(r"(?m)^APP_PACKAGE=.*$", "APP_PACKAGE=app.qwbzrqgram.client", data)
props.write_text(data, encoding="utf-8")

build_vars = root / "TMessagesProj/src/main/java/org/telegram/messenger/BuildVars.java"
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
    <path android:fillColor="#8B72F8" android:pathData="M54,14a40,40 0,1 0,0 80a40,40 0,1 0,0 -80"/>
    <path android:fillColor="#FFFFFF" android:pathData="M29,37L79,25Q84,24 81,31L62,79Q59,86 55,80L45,64L33,55Q27,51 34,48L64,36L42,53L55,68L69,39L29,37Z"/>
    <path android:fillColor="#DCD5FF" android:pathData="M45,64L55,68L51,79Q49,84 46,79Z"/>
</vector>
""", encoding="utf-8")

manifest = root / "TMessagesProj/config/release/AndroidManifest_standalone.xml"
data = manifest.read_text(encoding="utf-8")
data = data.replace('android:icon="@mipmap/ic_launcher_sa"', 'android:icon="@drawable/qwbzrqgram_launcher"')
data = data.replace('android:roundIcon="@mipmap/ic_launcher_sa"', 'android:roundIcon="@drawable/qwbzrqgram_launcher"')
manifest.write_text(data, encoding="utf-8")

print("Prepared QWBZRQGRAM app id, version, label and launcher icon.")
