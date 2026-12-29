#!/usr/bin/env python3
"""Prepare or sanitize an upstream Telegram Android checkout for QWBZRQGRAM."""
from pathlib import Path
import base64
import os
import re
import sys

root = Path(os.environ["UPSTREAM_DIR"]).resolve()
build_vars = root / "TMessagesProj/src/main/java/org/telegram/messenger/BuildVars.java"
props = root / "gradle.properties"
keystore = root / "TMessagesProj/config/release.keystore"

if len(sys.argv) > 1 and sys.argv[1] == "--sanitize":
    if not build_vars.is_file() or not props.is_file():
        raise SystemExit("Required upstream files not found; refusing to package an incomplete source tree.")
    data = build_vars.read_text(encoding="utf-8")
    data, n1 = re.subn(r"public static int APP_ID = [0-9]+;", "public static int APP_ID = 0;", data, count=1)
    data, n2 = re.subn(r'public static String APP_HASH = "[^"]*";', 'public static String APP_HASH = "";', data, count=1)
    if n1 != 1 or n2 != 1:
        raise SystemExit("Could not safely remove API credentials from source archive.")
    build_vars.write_text(data, encoding="utf-8")

    pdata = props.read_text(encoding="utf-8")
    for key in ("RELEASE_STORE_PASSWORD", "RELEASE_KEY_PASSWORD"):
        pdata, count = re.subn(rf"(?m)^{key}=.*$", f"{key}=", pdata, count=1)
        if count != 1:
            raise SystemExit(f"Could not sanitize {key} from source archive.")
    pdata, count = re.subn(r"(?m)^RELEASE_KEY_ALIAS=.*$", "RELEASE_KEY_ALIAS=", pdata, count=1)
    if count != 1:
        raise SystemExit("Could not sanitize RELEASE_KEY_ALIAS from source archive.")
    props.write_text(pdata, encoding="utf-8")

    if keystore.exists():
        keystore.unlink()
    print("Sanitized API and signing credentials; removed the private keystore from source archive.")
    raise SystemExit(0)

api_id = os.environ.get("TG_API_ID", "").strip()
api_hash = os.environ.get("TG_API_HASH", "").strip()
if not api_id.isdigit() or not re.fullmatch(r"[0-9a-fA-F]{32}", api_hash):
    raise SystemExit("Invalid Telegram API credentials: check TG_API_ID and TG_API_HASH secrets.")

keystore_b64 = os.environ.get("RELEASE_KEYSTORE_BASE64", "").strip()
store_password = os.environ.get("RELEASE_KEYSTORE_PASSWORD", "")
key_password = os.environ.get("RELEASE_KEY_PASSWORD", "")
key_alias = os.environ.get("RELEASE_KEY_ALIAS", "").strip()
if not all((keystore_b64, store_password, key_password, key_alias)):
    raise SystemExit("Missing release signing secrets; configure all four RELEASE_* secrets.")
try:
    key_bytes = base64.b64decode(keystore_b64, validate=True)
except Exception as exc:
    raise SystemExit(f"RELEASE_KEYSTORE_BASE64 is not valid Base64: {exc}")
if not key_bytes:
    raise SystemExit("Decoded release keystore is empty.")
keystore.parent.mkdir(parents=True, exist_ok=True)
keystore.write_bytes(key_bytes)

version_code = os.environ.get("APP_VERSION_CODE", "").strip()
version_name = os.environ.get("APP_VERSION_NAME", "").strip()
if not version_code.isdigit() or not version_name:
    raise SystemExit("APP_VERSION_CODE and APP_VERSION_NAME must be supplied by the workflow.")

data = props.read_text(encoding="utf-8")
replacements = {
    "APP_VERSION_CODE": version_code,
    "APP_VERSION_NAME": version_name,
    "APP_PACKAGE": "app.qwbzrqgram.client",
    "RELEASE_STORE_PASSWORD": store_password,
    "RELEASE_KEY_ALIAS": key_alias,
    "RELEASE_KEY_PASSWORD": key_password,
}
for key, value in replacements.items():
    data, count = re.subn(rf"(?m)^{key}=.*$", lambda _m, v=value: f"{key}={v}", data, count=1)
    if count != 1:
        raise SystemExit(f"Could not safely update {key} in upstream gradle.properties.")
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

# Build only the 64-bit ARM native libraries; this is the target architecture
# used by current ARM64 Android phones, including the QWBZRQGRAM test device.
abi_line = 'abiFilters "armeabi-v7a", "arm64-v8a", "x86", "x86_64"'
if data.count(abi_line) != 1:
    raise SystemExit("Could not safely set the standalone ABI filter to ARM64-only.")
data = data.replace(abi_line, 'abiFilters "arm64-v8a"', 1)
standalone_gradle.write_text(data, encoding="utf-8")

# Route native C/C++ compilation through ccache in both Android modules.
launcher_args = ", '-DCMAKE_C_COMPILER_LAUNCHER=ccache', '-DCMAKE_CXX_COMPILER_LAUNCHER=ccache'"
for gradle_path in (root / "TMessagesProj/build.gradle", standalone_gradle):
    gradle_data = gradle_path.read_text(encoding="utf-8")
    cmake_args = "arguments '-DANDROID_STL=c++_static', '-DANDROID_PLATFORM=android-23'"
    if gradle_data.count(cmake_args) != 1:
        raise SystemExit(f"Could not safely configure ccache in {gradle_path}.")
    gradle_data = gradle_data.replace(cmake_args, cmake_args + launcher_args, 1)
    gradle_path.write_text(gradle_data, encoding="utf-8")

data = build_vars.read_text(encoding="utf-8")
data, n1 = re.subn(r"public static int APP_ID = [0-9]+;", f"public static int APP_ID = {api_id};", data, count=1)
data, n2 = re.subn(r'public static String APP_HASH = "[^"]*";', f'public static String APP_HASH = "{api_hash}";', data, count=1)
if n1 != 1 or n2 != 1:
    raise SystemExit("Could not safely patch BuildVars.java; upstream layout changed.")
build_vars.write_text(data, encoding="utf-8")

# Keep the launcher/app label consistent in every locale, including Russian.
resource_dirs = root / "TMessagesProj/src/main/res"
string_files = sorted(resource_dirs.glob("values*/strings.xml"))
if not string_files:
    raise SystemExit("Could not find Android string resources.")
for strings in string_files:
    data = strings.read_text(encoding="utf-8")
    data, app_count = re.subn(r'(<string name="AppName">).*?(</string>)', r'\1Qwbzrqgram\2', data, count=1)
    data, beta_count = re.subn(r'(<string name="AppNameBeta">).*?(</string>)', r'\1Qwbzrqgram\2', data, count=1)
    if app_count != 1:
        raise SystemExit(f"Could not safely update AppName in {strings}.")
    if beta_count == 0:
        raise SystemExit(f"Could not find AppNameBeta in {strings}.")
    strings.write_text(data, encoding="utf-8")

# Replace Telegram's baked-in wordmark in the main chat-list action bar with the app name.
dialogs_activity = root / "TMessagesProj/src/main/java/org/telegram/ui/DialogsActivity.java"
data = dialogs_activity.read_text(encoding="utf-8")
app_title_line = "                SpannableStringBuilder ssb = new SpannableStringBuilder(getString(R.string.AppName));"
logo_span = "ssb.setSpan(new ImageSpan(logoDrawable), 0, ssb.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);"
if data.count(app_title_line) != 1 or data.count(logo_span) != 1:
    raise SystemExit("Could not safely locate the main chat-list title and Telegram wordmark.")
data = data.replace(app_title_line, '                SpannableStringBuilder ssb = new SpannableStringBuilder("Qwbzrqgram");', 1)
data = data.replace(logo_span, "// QWBZRQGRAM: show the client name as plain text, without Telegram's logo image.", 1)
# Force the final ActionBar title immediately before it is applied. This clears any
# upstream spans or localized title text and guarantees the visible wordmark.
title_apply_line = "                actionBar.setTitle(ssb, statusDrawable);"
if data.count(title_apply_line) != 1:
    raise SystemExit("Could not safely locate the final main chat-list title assignment.")
data = data.replace(title_apply_line, '                ssb.clear();\n                ssb.append("Qwbzrqgram");\n' + title_apply_line, 1)
dialogs_activity.write_text(data, encoding="utf-8")

# Add QWBZRQGRAM settings entry to Telegram's main Settings screen.
settings_activity = root / "TMessagesProj/src/main/java/org/telegram/ui/SettingsActivity.java"
data = settings_activity.read_text(encoding="utf-8")
settings_end_marker = '        items.add(UItem.asCustomShadow(versionView));'
if data.count(settings_end_marker) != 1:
    raise SystemExit("Could not safely locate the end of the main Settings list.")
data = data.replace(settings_end_marker, '''        items.add(UItem.asShadow(null));
        items.add(SettingCell.Factory.of(24, IconBackgroundColors.BLUE.top, IconBackgroundColors.BLUE.bottom, R.drawable.settings_power, getString(R.string.QwbzrqgramSettings), getString(R.string.QwbzrqgramSettingsInfo)));
''' + settings_end_marker, 1)
click_marker = '            case 25:\n                presentSettingFragment(new WalletActivity());'
if data.count(click_marker) != 1:
    raise SystemExit("Could not safely locate the Settings click handler insertion point.")
data = data.replace(click_marker, '''            case 24:
                presentSettingFragment(new QwbzrqgramSettingsActivity());
                break;
            case 25:
                presentSettingFragment(new WalletActivity());''', 1)
settings_activity.write_text(data, encoding="utf-8")

# Add localized labels and descriptions for the QWBZRQGRAM settings page.
english_strings = resource_dirs / "values/strings.xml"
data = english_strings.read_text(encoding="utf-8")
if 'name="QwbzrqgramSettings"' in data:
    raise SystemExit("QWBZRQGRAM settings strings already exist in English resources.")
insert_at = data.rfind("</resources>")
if insert_at < 0:
    raise SystemExit("Could not locate English resources closing tag.")
data = data[:insert_at] + '''    <string name="QwbzrqgramSettings">Qwbzrqgram Settings</string>
    <string name="QwbzrqgramSettingsInfo">Customize your Qwbzrqgram client.</string>
    <string name="QwbzrqgramHideChannelAds">Hide sponsored messages in channels</string>
''' + data[insert_at:]
english_strings.write_text(data, encoding="utf-8")

russian_strings = resource_dirs / "values-ru/strings.xml"
if russian_strings.is_file():
    data = russian_strings.read_text(encoding="utf-8")
    if 'name="QwbzrqgramSettings"' in data:
        raise SystemExit("QWBZRQGRAM settings strings already exist in Russian resources.")
    insert_at = data.rfind("</resources>")
    if insert_at < 0:
        raise SystemExit("Could not locate Russian resources closing tag.")
    data = data[:insert_at] + '''    <string name="QwbzrqgramSettings">Настройки Qwbzrqgram</string>
    <string name="QwbzrqgramSettingsInfo">Настройка клиента Qwbzrqgram.</string>
    <string name="QwbzrqgramHideChannelAds">Отключить рекламу в каналах</string>
''' + data[insert_at:]
    russian_strings.write_text(data, encoding="utf-8")

# Apply the local channel-sponsored-message filter.
chat_activity = root / "TMessagesProj/src/main/java/org/telegram/ui/ChatActivity.java"
data = chat_activity.read_text(encoding="utf-8")
import_marker = "import org.telegram.messenger.MessagesController;"
if data.count(import_marker) != 1:
    raise SystemExit("Could not safely add QWBZRQGRAM config import to ChatActivity.")
data = data.replace(import_marker, import_marker + "\nimport org.telegram.messenger.QwbzrqgramConfig;", 1)
ad_marker = "    private void addSponsoredMessages(boolean animated) {\n"
if data.count(ad_marker) != 1:
    raise SystemExit("Could not safely locate channel sponsored-message insertion point.")
data = data.replace(ad_marker, ad_marker + '''        if (ChatObject.isChannel(currentChat) && QwbzrqgramConfig.hideChannelAds()) {
            sponsoredMessagesAdded = true;
            return;
        }
''', 1)
chat_activity.write_text(data, encoding="utf-8")

# Persist the default-on channel-ad preference in Telegram's global app settings.
config_file = root / "TMessagesProj/src/main/java/org/telegram/messenger/QwbzrqgramConfig.java"
if config_file.exists():
    raise SystemExit("QWBZRQGRAM config class already exists; refusing to overwrite it.")
config_file.write_text("""package org.telegram.messenger;

/** Local preferences for the QWBZRQGRAM client. */
public final class QwbzrqgramConfig {
    private static final String KEY_HIDE_CHANNEL_ADS = "qwbzrqgram_hide_channel_ads";

    private QwbzrqgramConfig() {
    }

    /** Channel sponsored messages are hidden by default. */
    public static boolean hideChannelAds() {
        return MessagesController.getGlobalMainSettings().getBoolean(KEY_HIDE_CHANNEL_ADS, true);
    }

    public static void setHideChannelAds(boolean enabled) {
        MessagesController.getGlobalMainSettings()
                .edit()
                .putBoolean(KEY_HIDE_CHANNEL_ADS, enabled)
                .apply();
    }
}
""", encoding="utf-8")

# A dedicated, native QWBZRQGRAM settings page with one persistent switch.
settings_page = root / "TMessagesProj/src/main/java/org/telegram/ui/QwbzrqgramSettingsActivity.java"
if settings_page.exists():
    raise SystemExit("QWBZRQGRAM settings page already exists; refusing to overwrite it.")
settings_page.write_text("""package org.telegram.ui;

import android.content.Context;
import android.view.Gravity;
import android.view.View;
import android.widget.FrameLayout;

import org.telegram.messenger.LocaleController;
import org.telegram.messenger.QwbzrqgramConfig;
import org.telegram.messenger.R;
import org.telegram.ui.ActionBar.ActionBar;
import org.telegram.ui.ActionBar.BaseFragment;
import org.telegram.ui.ActionBar.Theme;
import org.telegram.ui.Cells.TextCheckCell;
import org.telegram.ui.Components.LayoutHelper;

public class QwbzrqgramSettingsActivity extends BaseFragment {

    @Override
    public View createView(Context context) {
        setHasOwnBackground(true);
        actionBar.setBackButtonImage(R.drawable.ic_ab_back);
        actionBar.setBackButtonContentDescription(LocaleController.getString(R.string.AccDescrGoBack));
        actionBar.setTitle(LocaleController.getString(R.string.QwbzrqgramSettings));
        actionBar.setActionBarMenuOnItemClick(new ActionBar.ActionBarMenuOnItemClick() {
            @Override
            public void onItemClick(int id) {
                if (id == -1) {
                    finishFragment();
                }
            }
        });

        FrameLayout content = new FrameLayout(context);
        content.setBackgroundColor(Theme.getColor(Theme.key_windowBackgroundGray));

        TextCheckCell hideChannelAds = new TextCheckCell(context);
        hideChannelAds.setBackgroundColor(Theme.getColor(Theme.key_windowBackgroundWhite));
        hideChannelAds.setTextAndCheck(
                LocaleController.getString(R.string.QwbzrqgramHideChannelAds),
                QwbzrqgramConfig.hideChannelAds(),
                false
        );
        hideChannelAds.setOnClickListener(v -> {
            boolean enabled = !QwbzrqgramConfig.hideChannelAds();
            QwbzrqgramConfig.setHideChannelAds(enabled);
            hideChannelAds.setChecked(enabled);
        });
        content.addView(hideChannelAds, LayoutHelper.createFrame(
                LayoutHelper.MATCH_PARENT, 50, Gravity.TOP
        ));

        fragmentView = content;
        return fragmentView;
    }
}
""", encoding="utf-8")

print("Patched upstream preparation script with app-name localization, QWBZRQGRAM settings page, and default-on channel sponsored-message filtering.");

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

print(f"Prepared QWBZRQGRAM release signing and branding (version {version_name}, code {version_code}).")
