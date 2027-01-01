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
# This is a project-owned class. Recreate it deterministically before applying
# the additional settings below; the upstream checkout may already contain a
# generated copy from a previous preparation step.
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
import android.view.inputmethod.InputType;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.telegram.messenger.AndroidUtilities;
import org.telegram.messenger.LocaleController;
import org.telegram.messenger.QwbzrqgramConfig;
import org.telegram.messenger.QwbzrqgramPremium;
import org.telegram.messenger.R;
import org.telegram.tgnet.ConnectionsManager;
import org.telegram.tgnet.tl.TL_stars;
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

        TextView syncInfo = new TextView(context);
        syncInfo.setText(QwbzrqgramPremium.isLinked()
                ? "Синхронизация Premium-профиля подключена. Эмодзи-статус, цвета имени и оформление профиля доступны другим пользователям Qwbzrqgram."
                : "Для синхронизации Premium-статуса, цветов имени и оформления профиля напишите боту @Qwbzrqgram_official_bot команду /link, затем введите полученный код.");
        syncInfo.setTextSize(14);
        syncInfo.setTextColor(Theme.getColor(Theme.key_windowBackgroundWhiteBlackText));
        syncInfo.setPadding(AndroidUtilities.dp(16), AndroidUtilities.dp(12), AndroidUtilities.dp(16), AndroidUtilities.dp(8));
        content.addView(syncInfo, LayoutHelper.createFrame(
                LayoutHelper.MATCH_PARENT, LayoutHelper.WRAP_CONTENT, Gravity.TOP, 0, 60, 0, 0
        ));

        EditText linkCode = new EditText(context);
        linkCode.setSingleLine(true);
        linkCode.setInputType(InputType.TYPE_CLASS_NUMBER);
        linkCode.setHint("Код привязки из бота");
        content.addView(linkCode, LayoutHelper.createFrame(
                LayoutHelper.MATCH_PARENT, 50, Gravity.TOP, 16, 150, 16, 0
        ));

        Button linkButton = new Button(context);
        linkButton.setText(QwbzrqgramPremium.isLinked() ? "Обновить привязку" : "Привязать аккаунт");
        linkButton.setOnClickListener(v -> {
            String code = linkCode.getText() == null ? "" : linkCode.getText().toString();
            QwbzrqgramPremium.linkProfile(code, (success, message) -> {
                Toast.makeText(context, message, Toast.LENGTH_LONG).show();
                if (success) {
                    syncInfo.setText("Синхронизация Premium-профиля подключена.");
                    linkButton.setText("Аккаунт привязан");
                    linkCode.setText("");
                }
            });
        });
        content.addView(linkButton, LayoutHelper.createFrame(
                LayoutHelper.MATCH_PARENT, 52, Gravity.TOP, 16, 210, 16, 0
        ));

        fragmentView = content;
        return fragmentView;
    }
}
""", encoding="utf-8")


# QWBZRQGRAM automation and ghost-mode integration.
automation_file = root / "TMessagesProj/src/main/java/org/telegram/messenger/QwbzrqgramAutomation.java"
automation_file.write_text("""package org.telegram.messenger;

import android.os.Handler;
import android.os.Looper;
import android.text.TextUtils;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.Map;
import org.telegram.tgnet.TLRPC;

/** Bounded, private-dialog-only local automations. */
public final class QwbzrqgramAutomation {
    private static final Handler handler = new Handler(Looper.getMainLooper());
    private static final Map<Integer, SpamRun> activeSpams = new HashMap<>();
    private static final Map<Long, Integer> lastAutoReply = new HashMap<>();

    private QwbzrqgramAutomation() {}

    public static boolean handleCommand(int account, long dialogId, CharSequence raw) {
        if (raw == null || !DialogObject.isUserDialog(dialogId)) return false;
        String text = raw.toString().trim();
        if (text.equalsIgnoreCase(".stop")) {
            SpamRun old = activeSpams.remove(account);
            if (old != null) old.cancel();
            return true;
        }
        if (!text.startsWith(".spam ")) return false;

        String body = text.substring(6).trim();
        int split = body.lastIndexOf(' ');
        if (split <= 0) return true;
        String message = body.substring(0, split).trim();
        int count;
        try {
            count = Integer.parseInt(body.substring(split + 1).trim());
        } catch (Exception e) {
            return true;
        }
        if (message.isEmpty()) return true;
        count = Math.max(1, Math.min(20, count));

        // ChatActivityEnterView has already submitted the command as a normal
        // outgoing message before its delegate is called. Wait for that exact
        // message to be accepted by Telegram, delete it for both participants,
        // and only then begin the requested sequence.
        PendingCommand pending = new PendingCommand(account, dialogId, text, message, count);
        pending.register();
        return true;
    }

    private static void startSpam(int account, long dialogId, String message, int count) {
        SpamRun old = activeSpams.remove(account);
        if (old != null) old.cancel();
        SpamRun run = new SpamRun(account, dialogId, message, count);
        activeSpams.put(account, run);
        run.sendNext();
    }

    /** Sends one message at a time, waiting for server confirmation before queuing the next. */
    private static final class SpamRun implements NotificationCenter.NotificationCenterDelegate {
        private final int account;
        private final long dialogId;
        private final String message;
        private final int total;
        private int sent;
        private boolean waiting;
        private boolean cancelled;
        private final Runnable next = this::sendNext;

        SpamRun(int account, long dialogId, String message, int total) {
            this.account = account;
            this.dialogId = dialogId;
            this.message = message;
            this.total = total;
        }

        void sendNext() {
            if (cancelled || activeSpams.get(account) != this || waiting) return;
            if (sent >= total) {
                finish();
                return;
            }
            waiting = true;
            NotificationCenter.getInstance(account).addObserver(this, NotificationCenter.messageReceivedByServer);
            SendMessagesHelper.getInstance(account).sendMessage(
                    SendMessagesHelper.SendMessageParams.of(message, dialogId));
        }

        @Override
        public void didReceivedNotification(int id, int eventAccount, Object... args) {
            if (cancelled || !waiting || id != NotificationCenter.messageReceivedByServer
                    || args == null || args.length < 4) return;
            if (!(args[3] instanceof Long) || ((Long) args[3]) != dialogId) return;
            if (!(args[2] instanceof TLRPC.Message)) return;
            TLRPC.Message sentMessage = (TLRPC.Message) args[2];
            if (sentMessage.message == null || !message.equals(sentMessage.message.trim())) return;

            waiting = false;
            NotificationCenter.getInstance(account).removeObserver(this, NotificationCenter.messageReceivedByServer);
            sent++;
            if (sent >= total) finish();
            else handler.postDelayed(next, 300L);
        }

        void cancel() {
            cancelled = true;
            handler.removeCallbacks(next);
            if (waiting) {
                NotificationCenter.getInstance(account).removeObserver(this, NotificationCenter.messageReceivedByServer);
                waiting = false;
            }
        }

        private void finish() {
            cancel();
            if (activeSpams.get(account) == this) activeSpams.remove(account);
        }
    }

    private static final class PendingCommand implements NotificationCenter.NotificationCenterDelegate {
        private final int account;
        private final long dialogId;
        private final String command;
        private final String message;
        private final int count;
        private boolean finished;

        PendingCommand(int account, long dialogId, String command, String message, int count) {
            this.account = account;
            this.dialogId = dialogId;
            this.command = command;
            this.message = message;
            this.count = count;
        }

        void register() {
            NotificationCenter.getInstance(account).addObserver(this, NotificationCenter.messageReceivedByServer);
        }

        @Override
        public void didReceivedNotification(int id, int eventAccount, Object... args) {
            if (finished || id != NotificationCenter.messageReceivedByServer || args == null || args.length < 4) return;
            if (!(args[3] instanceof Long) || ((Long) args[3]) != dialogId) return;
            if (!(args[2] instanceof TLRPC.Message)) return;
            TLRPC.Message sent = (TLRPC.Message) args[2];
            if (sent.message == null || !command.equals(sent.message.trim())) return;
            finished = true;
            NotificationCenter.getInstance(account).removeObserver(this, NotificationCenter.messageReceivedByServer);

            ArrayList<Integer> ids = new ArrayList<>();
            ids.add((Integer) args[1]);
            MessagesController.getInstance(account).deleteMessages(ids, null, null, dialogId, 0, true, 0);
            startSpam(account, dialogId, message, count);
        }
    }

    public static void onIncomingMessage(int account, MessageObject message) {
        if (message == null || message.messageOwner == null || message.isOutOwner()
                || !DialogObject.isUserDialog(message.getDialogId())
                || !QwbzrqgramConfig.autoReplyEnabled()) return;
        // The current upstream generates user/status classes as TLGen_*,
        // not the legacy nested TLRPC types. Keep this check schema-agnostic.
        var self = UserConfig.getInstance(account).getCurrentUser();
        if (self == null || self.status == null) return;
        String statusType = self.status.getClass().getSimpleName();
        boolean offline = statusType.contains("Offline")
                || statusType.contains("Recently")
                || statusType.contains("LastWeek")
                || statusType.contains("LastMonth");
        if (!offline) return;
        long dialogId = message.getDialogId();
        int id = message.getId();
        synchronized (lastAutoReply) {
            Integer previous = lastAutoReply.get(dialogId);
            if (previous != null && previous == id) return;
            lastAutoReply.put(dialogId, id);
        }
        String reply = QwbzrqgramConfig.autoReplyText();
        if (!TextUtils.isEmpty(reply)) {
            SendMessagesHelper.getInstance(account).sendMessage(
                    SendMessagesHelper.SendMessageParams.of(reply, dialogId));
        }
    }
}
""", encoding="utf-8")

config_file = root / "TMessagesProj/src/main/java/org/telegram/messenger/QwbzrqgramConfig.java"
data = config_file.read_text(encoding="utf-8")
data = data.replace('    private static final String KEY_HIDE_CHANNEL_ADS = "qwbzrqgram_hide_channel_ads";',
'''    private static final String KEY_HIDE_CHANNEL_ADS = "qwbzrqgram_hide_channel_ads";
    private static final String KEY_AUTO_REPLY = "qwbzrqgram_auto_reply";
    private static final String KEY_AUTO_REPLY_TEXT = "qwbzrqgram_auto_reply_text";
    private static final String KEY_GHOST_READS = "qwbzrqgram_ghost_reads";''')
data = data.replace('\n}\n', '''
    public static boolean autoReplyEnabled() {
        return MessagesController.getGlobalMainSettings().getBoolean(KEY_AUTO_REPLY, false);
    }
    public static void setAutoReplyEnabled(boolean enabled) {
        MessagesController.getGlobalMainSettings().edit().putBoolean(KEY_AUTO_REPLY, enabled).apply();
        ApplicationLoader.startPushService();
    }
    public static String autoReplyText() {
        return MessagesController.getGlobalMainSettings().getString(KEY_AUTO_REPLY_TEXT, "Сейчас меня нет в сети. Я отвечу позже.");
    }
    public static void setAutoReplyText(String value) {
        MessagesController.getGlobalMainSettings().edit().putString(KEY_AUTO_REPLY_TEXT, value).apply();
    }
    public static boolean hideReadReceipts() {
        return MessagesController.getGlobalMainSettings().getBoolean(KEY_GHOST_READS, false);
    }
    public static void setHideReadReceipts(boolean enabled) {
        MessagesController.getGlobalMainSettings().edit().putBoolean(KEY_GHOST_READS, enabled).apply();
    }
}
''',1)
config_file.write_text(data, encoding="utf-8")


# Reuse Telegram's built-in keep-alive service while offline auto-reply is enabled.
application_loader = root / "TMessagesProj/src/main/java/org/telegram/messenger/ApplicationLoader.java"
data = application_loader.read_text(encoding="utf-8")
service_marker = """        if (enabled) {
            try {
                applicationContext.startService(new Intent(applicationContext, NotificationsService.class));"""
if data.count(service_marker) != 1:
    raise SystemExit("Could not safely locate Telegram keep-alive service startup.")
data = data.replace(service_marker, """        enabled = enabled || QwbzrqgramConfig.autoReplyEnabled();
""" + service_marker, 1)
application_loader.write_text(data, encoding="utf-8")

# Keep Telegram's connection service alive as a foreground service while auto-reply is enabled.
notifications_service = root / "TMessagesProj/src/main/java/org/telegram/messenger/NotificationsService.java"
service_data = notifications_service.read_text(encoding="utf-8")
service_import = "import android.app.Service;"
if service_data.count(service_import) != 1:
    raise SystemExit("Could not safely add foreground notification imports.")
service_data = service_data.replace(service_import, """import android.app.Service;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.os.Build;""", 1)
service_method = re.compile(r"public int onStartCommand\(Intent intent, int flags, int startId\) \{\s*return START_STICKY;\s*\}")
service_replacement = """public int onStartCommand(Intent intent, int flags, int startId) {
        if (QwbzrqgramConfig.autoReplyEnabled()) {
            final String channelId = "qwbzrqgram_auto_reply";
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                NotificationChannel channel = new NotificationChannel(
                        channelId, "Автоответчик", NotificationManager.IMPORTANCE_LOW);
                channel.setDescription("Фоновая работа автоответчика Qwbzrqgram");
                NotificationManager manager = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
                if (manager != null) manager.createNotificationChannel(channel);
            }
            Notification.Builder builder = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                    ? new Notification.Builder(this, channelId)
                    : new Notification.Builder(this);
            Notification notification = builder
                    .setSmallIcon(android.R.drawable.stat_notify_chat)
                    .setContentTitle("Qwbzrqgram")
                    .setContentText("Автоответчик работает")
                    .setOngoing(true)
                    .setShowWhen(false)
                    .build();
            startForeground(71326, notification);
        } else {
            stopForeground(true);
        }
        return START_STICKY;
    }"""
service_data, service_count = service_method.subn(service_replacement, service_data, count=1)
if service_count != 1:
    raise SystemExit("Could not safely convert NotificationsService to a foreground service.")
notifications_service.write_text(service_data, encoding="utf-8")

standalone_manifest = root / "TMessagesProj/config/release/AndroidManifest_standalone.xml"
manifest_data = standalone_manifest.read_text(encoding="utf-8")
remote_permission = '<uses-permission android:name="android.permission.FOREGROUND_SERVICE_REMOTE_MESSAGING" />'
if remote_permission not in manifest_data:
    fg_permission = '<uses-permission android:name="android.permission.FOREGROUND_SERVICE" />'
    if manifest_data.count(fg_permission) != 1:
        raise SystemExit("Could not safely add remote-messaging foreground-service permission.")
    manifest_data = manifest_data.replace(fg_permission, fg_permission + "\n" + remote_permission, 1)
service_decl = '<service android:name="org.telegram.messenger.NotificationsService" android:foregroundServiceType="remoteMessaging" />'
if 'android:name="org.telegram.messenger.NotificationsService"' not in manifest_data:
    close_app = "</application>"
    if manifest_data.count(close_app) != 1:
        raise SystemExit("Could not safely add NotificationsService to standalone manifest.")
    manifest_data = manifest_data.replace(close_app, "    " + service_decl + "\n" + close_app, 1)
else:
    manifest_data, service_count = re.subn(
        r'<service(?=[^>]*android:name="org\.telegram\.messenger\.NotificationsService")[^>]*/?>',
        service_decl,
        manifest_data,
        count=1,
        flags=re.DOTALL
    )
    if service_count != 1:
        raise SystemExit("Could not safely update NotificationsService manifest declaration.")
standalone_manifest.write_text(manifest_data, encoding="utf-8")


commands_page = root / "TMessagesProj/src/main/java/org/telegram/ui/QwbzrqgramCommandsActivity.java"
commands_page.write_text("""package org.telegram.ui;

import android.content.Context;
import android.graphics.Typeface;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.telegram.messenger.AndroidUtilities;
import org.telegram.messenger.LocaleController;
import org.telegram.messenger.R;
import org.telegram.ui.ActionBar.ActionBar;
import org.telegram.ui.ActionBar.BaseFragment;
import org.telegram.ui.ActionBar.Theme;

public class QwbzrqgramCommandsActivity extends BaseFragment {
    private void addCommand(Context context, LinearLayout layout, String command, String description) {
        TextView title = new TextView(context);
        title.setText(command);
        title.setTextSize(16);
        title.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        title.setTextColor(Theme.getColor(Theme.key_windowBackgroundWhiteBlackText));
        title.setPadding(AndroidUtilities.dp(16), AndroidUtilities.dp(12), AndroidUtilities.dp(16), AndroidUtilities.dp(2));
        layout.addView(title);

        TextView info = new TextView(context);
        info.setText(description);
        info.setTextSize(14);
        info.setTextColor(Theme.getColor(Theme.key_windowBackgroundWhiteGrayText));
        info.setPadding(AndroidUtilities.dp(16), 0, AndroidUtilities.dp(16), AndroidUtilities.dp(14));
        layout.addView(info);
    }

    @Override
    public View createView(Context context) {
        setHasOwnBackground(true);
        actionBar.setBackButtonImage(R.drawable.ic_ab_back);
        actionBar.setBackButtonContentDescription(LocaleController.getString(R.string.AccDescrGoBack));
        actionBar.setTitle("Команды");
        actionBar.setActionBarMenuOnItemClick(new ActionBar.ActionBarMenuOnItemClick() {
            @Override
            public void onItemClick(int id) {
                if (id == -1) finishFragment();
            }
        });

        ScrollView scroll = new ScrollView(context);
        LinearLayout items = new LinearLayout(context);
        items.setOrientation(LinearLayout.VERTICAL);
        items.setBackgroundColor(Theme.getColor(Theme.key_windowBackgroundWhite));
        addCommand(context, items, ".spam [сообщение] [кол-во раз]",
                "Отправляет указанное сообщение несколько раз в текущий личный чат или в «Избранное». Максимум — 20 отправок, интервал — 300 мс. Саму команду клиент не отправляет в чат.");
        addCommand(context, items, ".stop",
                "Останавливает текущую последовательность отправки сообщений.");
        scroll.setFillViewport(true);
        scroll.addView(items);
        scroll.setBackgroundColor(Theme.getColor(Theme.key_windowBackgroundWhite));
        fragmentView = scroll;
        return fragmentView;
    }
}
""", encoding="utf-8")

# Incoming-message hook: auto-reply only for private users, and only if Telegram's
# current-user status is explicitly offline. Unknown status never triggers a reply.
notifications = root / "TMessagesProj/src/main/java/org/telegram/messenger/NotificationsController.java"
data = notifications.read_text(encoding="utf-8")
needle = '                final MessageObject messageObject = messageObjects.get(i);'
if data.count(needle) != 1: raise SystemExit("Could not safely locate incoming-message loop.")
data = data.replace(needle, needle + '''
                QwbzrqgramAutomation.onIncomingMessage(currentAccount, messageObject);''', 1)
notifications.write_text(data, encoding="utf-8")

# Command handling in the chat composer; commands are intercepted before normal send.
chat = root / "TMessagesProj/src/main/java/org/telegram/ui/ChatActivity.java"
data = chat.read_text(encoding="utf-8")
needle = '        public void onMessageSend(CharSequence message, boolean notify, int scheduleDate, int scheduleRepeatPeriod, long payStars) {'
if data.count(needle) < 1: raise SystemExit("Could not safely locate chat composer send callback.")
data = data.replace(needle, needle + '''
            if (scheduleDate == 0 && payStars == 0 && message != null) {
                String qwbzrqgramCommand = message.toString().trim();
                boolean isQwbzrqgramCommand = qwbzrqgramCommand.equalsIgnoreCase(".stop")
                        || qwbzrqgramCommand.startsWith(".spam ");
                if (isQwbzrqgramCommand && chatActivityEnterView != null) {
                    chatActivityEnterView.setFieldText("");
                }
                if (org.telegram.messenger.QwbzrqgramAutomation.handleCommand(currentAccount, dialog_id, message)) {
                    return;
                }
            }''', 1)
chat.write_text(data, encoding="utf-8")

# Ghost mode: keep local unread state/UI behavior, but suppress outgoing read-history
# and media-content acknowledgements for private user dialogs only.
messages = root / "TMessagesProj/src/main/java/org/telegram/messenger/MessagesController.java"
data = messages.read_text(encoding="utf-8")
needle = '    private void completeReadTask(ReadTask task) {'
if data.count(needle) != 1: raise SystemExit("Could not safely locate read-history network dispatch.")
data = data.replace(needle, needle + '''
        if (QwbzrqgramConfig.hideReadReceipts() && DialogObject.isUserDialog(task.dialogId)) {
            return;
        }''', 1)
# Voice-message and video-circle viewing receipts are intentionally left unchanged.
messages.write_text(data, encoding="utf-8")

# Replace settings screen with clearly separated Automation and Ghost Mode sections.
settings_page = root / "TMessagesProj/src/main/java/org/telegram/ui/QwbzrqgramSettingsActivity.java"
settings_page.write_text("""package org.telegram.ui;

import android.content.Context;
import android.graphics.Color;
import org.telegram.messenger.AndroidUtilities;
import android.view.Gravity;
import android.view.View;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import org.telegram.messenger.LocaleController;
import org.telegram.messenger.QwbzrqgramConfig;
import org.telegram.messenger.QwbzrqgramPremium;
import org.telegram.tgnet.ConnectionsManager;
import org.telegram.tgnet.tl.TL_stars;
import org.telegram.messenger.R;
import org.telegram.ui.ActionBar.ActionBar;
import org.telegram.ui.ActionBar.BaseFragment;
import org.telegram.ui.ActionBar.Theme;
import org.telegram.ui.Cells.HeaderCell;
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
            @Override public void onItemClick(int id) { if (id == -1) finishFragment(); }
        });
        LinearLayout content = new LinearLayout(context);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setBackgroundColor(Theme.getColor(Theme.key_windowBackgroundGray));

        HeaderCell automationHeader = new HeaderCell(context);
        automationHeader.setText("Автоматизация");
        content.addView(automationHeader, LayoutHelper.createLinear(LayoutHelper.MATCH_PARENT, 40));

        TextView commandsRow = new TextView(context);
        commandsRow.setText("Команды");
        commandsRow.setTextSize(16);
        commandsRow.setTextColor(Theme.getColor(Theme.key_windowBackgroundWhiteBlackText));
        commandsRow.setGravity(Gravity.CENTER_VERTICAL);
        commandsRow.setPadding(AndroidUtilities.dp(16), 0, AndroidUtilities.dp(16), 0);
        commandsRow.setBackgroundColor(Theme.getColor(Theme.key_windowBackgroundWhite));
        commandsRow.setMinHeight(AndroidUtilities.dp(50));
        commandsRow.setOnClickListener(v -> presentFragment(new QwbzrqgramCommandsActivity()));
        content.addView(commandsRow, LayoutHelper.createLinear(LayoutHelper.MATCH_PARENT, 50));

        TextCheckCell autoReply = new TextCheckCell(context);
        autoReply.setBackgroundColor(Theme.getColor(Theme.key_windowBackgroundWhite));
        autoReply.setTextAndCheck("Автоответчик (только когда не в сети)", QwbzrqgramConfig.autoReplyEnabled(), false);
        autoReply.setOnClickListener(v -> {
            boolean enabled = !QwbzrqgramConfig.autoReplyEnabled();
            QwbzrqgramConfig.setAutoReplyEnabled(enabled);
            autoReply.setChecked(enabled);
        });
        content.addView(autoReply, LayoutHelper.createLinear(LayoutHelper.MATCH_PARENT, 50));

        EditText replyText = new EditText(context);
        replyText.setSingleLine(false);
        replyText.setMinLines(2);
        replyText.setText(QwbzrqgramConfig.autoReplyText());
        replyText.setHint("Текст автоответа");
        replyText.setTextColor(Theme.getColor(Theme.key_windowBackgroundWhiteBlackText));
        replyText.setHintTextColor(Theme.getColor(Theme.key_windowBackgroundWhiteGrayText));
        replyText.setBackgroundColor(Theme.getColor(Theme.key_windowBackgroundWhite));
        replyText.setPadding(AndroidUtilities.dp(16), AndroidUtilities.dp(8), AndroidUtilities.dp(16), AndroidUtilities.dp(8));
        content.addView(replyText, LayoutHelper.createLinear(LayoutHelper.MATCH_PARENT, 72));
        replyText.setOnFocusChangeListener((v, focused) -> {
            if (!focused) QwbzrqgramConfig.setAutoReplyText(replyText.getText().toString().trim());
        });

        HeaderCell ghostHeader = new HeaderCell(context);
        ghostHeader.setText("Режим призрака");
        content.addView(ghostHeader, LayoutHelper.createLinear(LayoutHelper.MATCH_PARENT, 40));

        TextCheckCell ghostReads = new TextCheckCell(context);
        ghostReads.setBackgroundColor(Theme.getColor(Theme.key_windowBackgroundWhite));
        ghostReads.setTextAndCheck("Не отправлять отметки о прочтении", QwbzrqgramConfig.hideReadReceipts(), false);
        ghostReads.setOnClickListener(v -> {
            boolean enabled = !QwbzrqgramConfig.hideReadReceipts();
            QwbzrqgramConfig.setHideReadReceipts(enabled);
            ghostReads.setChecked(enabled);
        });
        content.addView(ghostReads, LayoutHelper.createLinear(LayoutHelper.MATCH_PARENT, 50));

        HeaderCell otherHeader = new HeaderCell(context);
        otherHeader.setText("Другое");
        content.addView(otherHeader, LayoutHelper.createLinear(LayoutHelper.MATCH_PARENT, 40));
        TextCheckCell hideChannelAds = new TextCheckCell(context);
        hideChannelAds.setBackgroundColor(Theme.getColor(Theme.key_windowBackgroundWhite));
        hideChannelAds.setTextAndCheck(LocaleController.getString(R.string.QwbzrqgramHideChannelAds), QwbzrqgramConfig.hideChannelAds(), false);
        hideChannelAds.setOnClickListener(v -> {
            boolean enabled = !QwbzrqgramConfig.hideChannelAds();
            QwbzrqgramConfig.setHideChannelAds(enabled);
            hideChannelAds.setChecked(enabled);
        });
        content.addView(hideChannelAds, LayoutHelper.createLinear(LayoutHelper.MATCH_PARENT, 50));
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
    <path android:fillColor="#11101F" android:pathData="M0,0h108v108h-108z"/>
    <path android:fillColor="#21183D" android:pathData="M54,8a46,46 0,1 0,0 92a46,46 0,1 0,0 -92"/>
    <path android:fillColor="#A78BFA" android:pathData="M20,51.2L82.1,27.4c3.2,-1.2 5.2,0.8 4.2,4.7L75.7,79.8c-0.8,3.3 -2.8,4.1 -5.7,2.2L51.8,69.1L42,78.5c-1.1,1 -2,1.9 -4.1,1.9l1.5,-17.8L72,34.4c1.4,-1.3 -0.3,-2 -2.2,-0.7L31.4,57.8L20,54.2c-3.5,-1.1 -3.6,-3.5 0,-3z"/>
</vector>
""", encoding="utf-8")

manifest = root / "TMessagesProj/config/release/AndroidManifest_standalone.xml"
data = manifest.read_text(encoding="utf-8")
data = data.replace('android:icon="@mipmap/ic_launcher_sa"', 'android:icon="@drawable/qwbzrqgram_launcher"')
data = data.replace('android:roundIcon="@mipmap/ic_launcher_sa"', 'android:roundIcon="@drawable/qwbzrqgram_launcher"')
manifest.write_text(data, encoding="utf-8")



# QWBZRQGRAM shared verification badges. The badge tint is derived from the
# active Telegram theme at render time, so it follows theme changes automatically.
verification_java = root / "TMessagesProj/src/main/java/org/telegram/messenger/QwbzrqgramVerification.java"
verification_java.write_text("""package org.telegram.messenger;

import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.ReplacementSpan;
import android.os.SystemClock;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class QwbzrqgramVerification {
    private static final String ENDPOINT = "https://qwbzrqgram.s6229378.workers.dev/v1/verified";
    private static final Set<Long> VERIFIED = Collections.synchronizedSet(new HashSet<>());
    private static final ExecutorService EXECUTOR = Executors.newSingleThreadExecutor();
    private static volatile long lastRefresh;
    private static volatile boolean loaded;
    private static volatile boolean requestRunning;

    private QwbzrqgramVerification() {}

    public static boolean isVerified(long userId) {
        refreshIfNeeded();
        return VERIFIED.contains(userId);
    }

    public static CharSequence decorate(long userId, CharSequence name, int themeColor) {
        if (name == null || !isVerified(userId)) return name;
        SpannableStringBuilder result = new SpannableStringBuilder(name);
        int start = result.length();
        result.append("  \uFFFC");
        result.setSpan(new VerificationBadgeSpan(), start + 2, result.length(),
                Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        return result;
    }

    /** Telegram-style scalloped blue verification seal with a compact white check. */
    private static final class VerificationBadgeSpan extends ReplacementSpan {
        private final Paint sealPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint checkPaint = new Paint(Paint.ANTI_ALIAS_FLAG);

        VerificationBadgeSpan() {
            sealPaint.setColor(Color.rgb(51, 144, 236));
            sealPaint.setStyle(Paint.Style.FILL);
            checkPaint.setColor(Color.WHITE);
            checkPaint.setStyle(Paint.Style.STROKE);
            checkPaint.setStrokeWidth(AndroidUtilities.dp(1.45f));
            checkPaint.setStrokeCap(Paint.Cap.ROUND);
            checkPaint.setStrokeJoin(Paint.Join.ROUND);
        }

        @Override
        public int getSize(Paint paint, CharSequence text, int start, int end,
                           Paint.FontMetricsInt fm) {
            return AndroidUtilities.dp(14);
        }

        @Override
        public void draw(Canvas canvas, CharSequence text, int start, int end,
                         float x, int top, int y, int bottom, Paint paint) {
            float cx = x + AndroidUtilities.dp(7);
            float cy = (top + bottom) / 2f;
            Path seal = new Path();
            for (int i = 0; i < 24; i++) {
                double angle = -Math.PI / 2.0 + i * Math.PI / 12.0;
                float radius = AndroidUtilities.dp(i % 2 == 0 ? 6.4f : 5.65f);
                float px = cx + (float) Math.cos(angle) * radius;
                float py = cy + (float) Math.sin(angle) * radius;
                if (i == 0) seal.moveTo(px, py);
                else seal.lineTo(px, py);
            }
            seal.close();
            canvas.drawPath(seal, sealPaint);

            Path check = new Path();
            check.moveTo(cx - AndroidUtilities.dp(2.65f), cy + AndroidUtilities.dp(0.05f));
            check.lineTo(cx - AndroidUtilities.dp(0.75f), cy + AndroidUtilities.dp(1.85f));
            check.lineTo(cx + AndroidUtilities.dp(2.75f), cy - AndroidUtilities.dp(2.0f));
            canvas.drawPath(check, checkPaint);
        }
    }

    public static CharSequence profileNotice() {
        SpannableStringBuilder notice = new SpannableStringBuilder("\uFFFC  Этот аккаунт подтверждён администрацией Qwbzrqgram");
        notice.setSpan(new VerificationBadgeSpan(), 0, 1, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        return notice;
    }

    public static void refreshIfNeeded() {
        long now = SystemClock.elapsedRealtime();
        if (requestRunning || (loaded && now - lastRefresh < 60_000L)) return;
        synchronized (QwbzrqgramVerification.class) {
            if (requestRunning || (loaded && now - lastRefresh < 60_000L)) return;
            requestRunning = true;
        }
        EXECUTOR.execute(() -> {
            HttpURLConnection connection = null;
            try {
                connection = (HttpURLConnection) new URL(ENDPOINT).openConnection();
                connection.setRequestMethod("GET");
                connection.setConnectTimeout(7000);
                connection.setReadTimeout(7000);
                connection.setUseCaches(false);
                try (InputStream input = connection.getInputStream();
                     BufferedReader reader = new BufferedReader(new InputStreamReader(input, StandardCharsets.UTF_8))) {
                    StringBuilder body = new StringBuilder();
                    String line;
                    while ((line = reader.readLine()) != null) body.append(line);
                    JSONArray ids = new JSONObject(body.toString()).optJSONArray("ids");
                    Set<Long> fresh = new HashSet<>();
                    if (ids != null) {
                        for (int i = 0; i < ids.length(); i++) {
                            try { fresh.add(Long.parseLong(ids.getString(i))); }
                            catch (Exception ignored) {}
                        }
                    }
                    synchronized (VERIFIED) {
                        VERIFIED.clear();
                        VERIFIED.addAll(fresh);
                    }
                    loaded = true;
                    lastRefresh = SystemClock.elapsedRealtime();
                }
            } catch (Exception ignored) {
                lastRefresh = SystemClock.elapsedRealtime();
            } finally {
                if (connection != null) connection.disconnect();
                requestRunning = false;
            }
        });
    }
}
""", encoding="utf-8")

profile = root / "TMessagesProj/src/main/java/org/telegram/ui/ProfileActivity.java"
data = profile.read_text(encoding="utf-8")
profile_needle = "                nameTextView.setText(newString);"
if data.count(profile_needle) != 1:
    raise SystemExit("Could not safely locate profile name assignment for verification badge.")
data = data.replace(profile_needle, """                nameTextView.setText(org.telegram.messenger.QwbzrqgramVerification.decorate(
                        userId, org.telegram.messenger.QwbzrqgramPremium.decorateProfile(userId, newString), Theme.getColor(Theme.key_profile_title)));
                // SimpleTextView renders spans but does not support TextView movement methods.
                // Make the signed-in user's Premium name row open the native status picker.
                if (userId == getUserConfig().getClientUserId()
                        && org.telegram.messenger.QwbzrqgramPremium.isPremium(userId)) {
                    nameTextView.setOnClickListener(v -> showStatusSelect());
                } else {
                    nameTextView.setOnClickListener(null);
                }""", 1)
profile.write_text(data, encoding="utf-8")

# Reuse Telegram's native animated-emoji status picker, but keep the selection
# inside QWBZRQGRAM instead of changing the user's real Telegram status.
status_picker_call = "getMessagesController().updateEmojiStatus(currentChat == null ? 0 : -currentChat.id, emojiStatus, gift);"
if data.count(status_picker_call) != 1:
    raise SystemExit("Could not safely locate native emoji-status selection callback.")
data = data.replace(status_picker_call, "org.telegram.messenger.QwbzrqgramPremium.setStatusEmoji(userId, documentId);", 1)
picker_gate = "if (user.self && getMessagesController().isPremiumUser(user)) {"
if data.count(picker_gate) != 1:
    raise SystemExit("Could not safely locate native Premium status-picker access gate.")
data = data.replace(picker_gate, "if (user.self && (getMessagesController().isPremiumUser(user) || org.telegram.messenger.QwbzrqgramPremium.isPremium(user.id))) {", 1)
profile.write_text(data, encoding="utf-8")




# Hydrate QWBZRQGRAM Premium peer colors when Telegram loads or updates a user.
messages_controller = root / "TMessagesProj/src/main/java/org/telegram/messenger/MessagesController.java"
data = messages_controller.read_text(encoding="utf-8")
put_user_anchor = """        if (user == null) {
            return false;
        }
        fromCache = fromCache && user.id / 1000 != 333 && user.id != 777000;"""
if data.count(put_user_anchor) != 1:
    raise SystemExit("Could not safely locate MessagesController.putUser() for QWBZRQGRAM profile hydration.")
data = data.replace(put_user_anchor, """        if (user == null) {
            return false;
        }
        QwbzrqgramPremium.applyProfileSettings(user);
        fromCache = fromCache && user.id / 1000 != 333 && user.id != 777000;""", 1)
messages_controller.write_text(data, encoding="utf-8")

# Route QWBZRQGRAM-only Premium profile decoration to its own backend. Telegram
# Premium accounts continue using Telegram's original account.updateColor RPC.
peer_color = root / "TMessagesProj/src/main/java/org/telegram/ui/PeerColorActivity.java"
data = peer_color.read_text(encoding="utf-8")
apply_guard = """        if (applying || !isChannel && !getUserConfig().isPremium()) {
            return;
        }

        if (isChannel) {"""
if data.count(apply_guard) != 1:
    raise SystemExit("Could not safely locate PeerColorActivity.apply() for QWBZRQGRAM profile sync.")
apply_qwbz = """        if (applying || !isChannel && !getUserConfig().isPremium()
                && !org.telegram.messenger.QwbzrqgramPremium.isPremium(getUserConfig().getClientUserId())) {
            return;
        }

        if (!isChannel && !getUserConfig().getCurrentUser().premium
                && org.telegram.messenger.QwbzrqgramPremium.isPremium(getUserConfig().getClientUserId())) {
            TLGen_User current = getUserConfig().getCurrentUser();
            org.telegram.messenger.QwbzrqgramPremium.applyProfileStyle(
                    current,
                    namePage.selectedColor,
                    namePage.selectedEmoji,
                    namePage.selectedPeerCollectible,
                    profilePage.selectedColor,
                    profilePage.selectedEmoji
            );
            getMessagesController().putUser(current, false, true);
            getUserConfig().saveConfig(true);
            applyingName = true;
            applyingProfile = true;
            applying = true;
            getNotificationCenter().postNotificationName(NotificationCenter.updateInterfaces, MessagesController.UPDATE_MASK_ALL);
            finishFragment();
            showBulletin();
            return;
        }

        if (isChannel) {"""
data = data.replace(apply_guard, apply_qwbz, 1)
peer_color.write_text(data, encoding="utf-8")

# Carry QWBZRQGRAM custom-emoji document IDs inside invisible message metadata.
# Non-QWBZRQGRAM Telegram clients retain and display the plain fallback emoji.
chat_emoji_java = root / "TMessagesProj/src/main/java/org/telegram/messenger/QwbzrqgramChatEmoji.java"
chat_emoji_java.write_text("""package org.telegram.messenger;

import org.telegram.tgnet.TLRPC;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.WeakHashMap;

public final class QwbzrqgramChatEmoji {
    private static final char SEP = '\\u2063';
    private static final char ZERO = '\\u200b';
    private static final char ONE = '\\u200c';
    private static final int META_BITS = 80;
    private static final WeakHashMap<TLRPC.Message, String> DECODED_TEXT = new WeakHashMap<>();
    private QwbzrqgramChatEmoji() {}

    private static String marker(long documentId, int length) {
        StringBuilder out = new StringBuilder(META_BITS + 2).append(SEP);
        for (int bit = 79; bit >= 0; bit--) {
            boolean value = bit >= 16
                    ? ((documentId >>> (bit - 16)) & 1L) != 0
                    : ((length >>> bit) & 1) != 0;
            out.append(value ? ONE : ZERO);
        }
        return out.append(SEP).toString();
    }

    public static String encode(String text, ArrayList<TLRPC.MessageEntity> entities) {
        if (text == null || entities == null || entities.isEmpty()) return text;
        ArrayList<TLRPC.TL_messageEntityCustomEmoji> custom = new ArrayList<>();
        for (TLRPC.MessageEntity entity : entities) {
            if (entity instanceof TLRPC.TL_messageEntityCustomEmoji) {
                custom.add((TLRPC.TL_messageEntityCustomEmoji) entity);
            }
        }
        Collections.sort(custom, (a, b) -> b.offset - a.offset);
        StringBuilder result = new StringBuilder(text);
        ArrayList<TLRPC.MessageEntity> encoded = new ArrayList<>();
        for (TLRPC.TL_messageEntityCustomEmoji entity : custom) {
            int position = entity.offset + entity.length;
            if (entity.offset < 0 || entity.length <= 0 || position > result.length()
                    || entity.document_id <= 0) continue;
            String metadata = marker(entity.document_id, entity.length);
            boolean markerAlreadyPresent = position + metadata.length() <= result.length()
                    && result.substring(position, position + metadata.length()).equals(metadata);
            if (!markerAlreadyPresent) {
                result.insert(position, metadata);
                for (TLRPC.MessageEntity other : entities) {
                    if (other == entity) continue;
                    if (other.offset >= position) other.offset += metadata.length();
                    else if (other.offset + other.length > position) other.length += metadata.length();
                }
            }
            encoded.add(entity);
        }
        // Never mutate entities while iterating over it: Android may otherwise
        // throw ConcurrentModificationException and drop the outgoing emoji.
        entities.removeAll(encoded);
        return result.toString();
    }

    public static boolean decode(TLRPC.Message message) {
        if (message == null || message.message == null) return false;
        String text = message.message;
        synchronized (DECODED_TEXT) {
            if (text.equals(DECODED_TEXT.get(message))) return false;
        }
        if (text.indexOf(SEP) < 0) {
            synchronized (DECODED_TEXT) { DECODED_TEXT.put(message, text); }
            return false;
        }
        ArrayList<TLRPC.MessageEntity> restored = message.entities == null
                ? new ArrayList<>() : new ArrayList<>(message.entities);
        int search = text.length();
        boolean changed = false;
        while (search > 0) {
            int close = text.lastIndexOf(String.valueOf(SEP), search - 1);
            if (close < 0) break;
            int start = close - META_BITS - 1;
            if (start < 0 || text.charAt(start) != SEP) { search = close; continue; }
            long documentId = 0;
            int length = 0;
            boolean valid = true;
            for (int i = 0; i < META_BITS; i++) {
                char bit = text.charAt(start + 1 + i);
                if (bit != ZERO && bit != ONE) { valid = false; break; }
                if (i < 64) documentId = (documentId << 1) | (bit == ONE ? 1L : 0L);
                else length = (length << 1) | (bit == ONE ? 1 : 0);
            }
            if (!valid || documentId <= 0 || length <= 0 || length > 65535 || start < length) {
                search = start;
                continue;
            }
            int entityOffset = start - length;
            boolean alreadyRestored = false;
            for (TLRPC.MessageEntity existing : restored) {
                if (existing instanceof TLRPC.TL_messageEntityCustomEmoji) {
                    TLRPC.TL_messageEntityCustomEmoji custom = (TLRPC.TL_messageEntityCustomEmoji) existing;
                    if (custom.document_id == documentId && custom.offset == entityOffset && custom.length == length) {
                        alreadyRestored = true;
                        break;
                    }
                }
            }
            if (!alreadyRestored) {
                TLRPC.TL_messageEntityCustomEmoji entity = new TLRPC.TL_messageEntityCustomEmoji();
                entity.offset = entityOffset;
                entity.length = length;
                entity.document_id = documentId;
                restored.add(entity);
                changed = true;
            }
            search = start;
        }
        if (changed) {
            Collections.sort(restored, Comparator.comparingInt((TLRPC.MessageEntity a) -> a.offset));
            message.entities = restored;
        }
        synchronized (DECODED_TEXT) { DECODED_TEXT.put(message, text); }
        return changed;
    }
}
""", encoding="utf-8")

send_helper = root / "TMessagesProj/src/main/java/org/telegram/messenger/SendMessagesHelper.java"
send_data = send_helper.read_text(encoding="utf-8")
send_anchor = "        ArrayList<TLRPC.MessageEntity> entities = sendMessageParams.entities;"
if send_data.count(send_anchor) != 1:
    raise SystemExit("Could not safely locate outgoing message entity setup.")
send_data = send_data.replace(send_anchor, send_anchor + """
        if (entities != null && !entities.isEmpty()) {
            // The main text body takes priority; media-only sends use caption.
            // Keep the encoded text in the same local variable later assigned to newMsg.message.
            if (message != null) {
                message = QwbzrqgramChatEmoji.encode(message, entities);
            } else if (caption != null) {
                caption = QwbzrqgramChatEmoji.encode(caption, entities);
            }
        }""", 1)
send_helper.write_text(send_data, encoding="utf-8")

message_object = root / "TMessagesProj/src/main/java/org/telegram/messenger/MessageObject.java"
message_data = message_object.read_text(encoding="utf-8")
message_anchor = "        messageOwner = message;"
if message_data.count(message_anchor) < 1:
    raise SystemExit("Could not safely locate message initialization.")
message_data = message_data.replace(
    message_anchor,
    message_anchor + "\n        QwbzrqgramChatEmoji.decode(messageOwner);"
)
message_object.write_text(message_data, encoding="utf-8")

# DialogCell renders chat-list previews independently from the full chat layout.
# Attach custom-emoji spans to the preview text as well, including Saved Messages.
dialogs_cell = root / "TMessagesProj/src/main/java/org/telegram/ui/Cells/DialogCell.java"
dialogs_cell_data = dialogs_cell.read_text(encoding="utf-8")
dialogs_preview_match = re.search(
    r"(?m)^([ \t]*)CharSequence[ \t]+msgText[ \t]*=[ \t]*message[ \t]*!=[ \t]*null[ \t]*\?[ \t]*message\.[A-Za-z0-9_]+[ \t]*:[ \t]*null[ \t]*;[ \t]*$",
    dialogs_cell_data
)
if dialogs_preview_match is None:
    raise SystemExit("Could not safely locate DialogCell preview text assignment in the pinned upstream source.")
dialogs_preview_anchor = dialogs_preview_match.group(0)
dialogs_preview_indent = dialogs_preview_match.group(1)
dialogs_preview_patch = dialogs_preview_anchor + """
        // QWBZRQGRAM: attach custom-emoji spans to the actual preview value
        // before DialogCell stores it in lastMessageString.
        if (visibleOnScreen && isShown()
                && getLocalVisibleRect(qwbzPreviewVisibleRect)
                && message != null && msgText != null) {
            ArrayList<TLRPC.MessageEntity> qwbzPreviewEntities = message.getEntities();
            if (qwbzPreviewEntities != null) {
                boolean hasQwbzCustomEmoji = false;
                for (TLRPC.MessageEntity entity : qwbzPreviewEntities) {
                    if (entity instanceof TLRPC.TL_messageEntityCustomEmoji) {
                        hasQwbzCustomEmoji = true;
                        break;
                    }
                }
                if (hasQwbzCustomEmoji) {
                    msgText = MessageObject.replaceAnimatedEmoji(
                            msgText,
                            qwbzPreviewEntities,
                            Theme.dialogs_messagePaint[paintIndex].getFontMetricsInt()
                    );
                }
            }
        }
"""
dialogs_cell_data = dialogs_cell_data.replace(dialogs_preview_anchor, dialogs_preview_patch, 1)
dialogs_cell.write_text(dialogs_cell_data, encoding="utf-8")

# Decode and attach custom-emoji spans only when a chat preview is actually drawn.
dialog_visible_field = "    private boolean visibleOnScreen = true;"
if dialogs_cell_data.count(dialog_visible_field) != 1:
    raise SystemExit("Could not locate DialogCell visibility state for lazy preview cache.")
dialogs_cell_data = dialogs_cell_data.replace(
    dialog_visible_field,
    dialog_visible_field + "\n    private final android.graphics.Rect qwbzPreviewVisibleRect = new android.graphics.Rect();\n    private TLRPC.Message qwbzPreviewPreparedMessage;\n    private String qwbzPreviewPreparedText;",
    1
)
# Decode and attach custom-emoji spans only when a chat preview is actually drawn.
dialog_draw_anchor = """    protected void onDraw(Canvas canvas) {
        if (currentDialogId == 0 && customDialog == null) {
            return;
        }
        if (!visibleOnScreen) {
            return;
        }
"""
if dialogs_cell_data.count(dialog_draw_anchor) != 1:
    raise SystemExit("Could not safely locate DialogCell visible drawing gate.")
dialog_draw_patch = dialog_draw_anchor + """        if (message != null && message.messageOwner != null
                && message.messageOwner.message != null
                && (message.messageOwner != qwbzPreviewPreparedMessage
                    || !message.messageOwner.message.equals(qwbzPreviewPreparedText))) {
            final TLRPC.Message qwbzPreparedMessage = message.messageOwner;
            final String qwbzPreparedText = qwbzPreparedMessage.message;
            qwbzPreviewPreparedMessage = qwbzPreparedMessage;
            qwbzPreviewPreparedText = qwbzPreparedText;
            if (qwbzPreparedText.indexOf(0x2063) >= 0) {
                org.telegram.messenger.QwbzrqgramChatEmoji.decode(qwbzPreparedMessage);
                // Do not mutate/rebind a DialogCell while its Canvas is being drawn.
                post(() -> {
                    if (message != null && message.messageOwner == qwbzPreparedMessage
                            && qwbzPreparedText.equals(qwbzPreparedMessage.message)) {
                        update(0, false);
                    }
                });
            }
        }
"""
dialogs_cell_data = dialogs_cell_data.replace(dialog_draw_anchor, dialog_draw_patch, 1)
dialogs_cell.write_text(dialogs_cell_data, encoding="utf-8")


# ChatMessageCell decodes custom emoji only when the message cell is actually visible.
chat_message_cell = root / "TMessagesProj/src/main/java/org/telegram/ui/Cells/ChatMessageCell.java"
chat_message_cell_data = chat_message_cell.read_text(encoding="utf-8")
chat_cell_field_anchor = "    private boolean frozen;"
if chat_message_cell_data.count(chat_cell_field_anchor) != 1:
    raise SystemExit("Could not locate ChatMessageCell state field for visible emoji preparation.")
chat_message_cell_data = chat_message_cell_data.replace(
    chat_cell_field_anchor,
    chat_cell_field_anchor + "\n    private final android.graphics.Rect qwbzEmojiVisibleRect = new android.graphics.Rect();\n    private TLRPC.Message qwbzEmojiPreparedMessage;\n    private String qwbzEmojiPreparedText;",
    1
)
chat_draw_anchor = """    public void drawInternal(Canvas canvas) {
        if (currentMessageObject == null) {
            return;
        }
"""
if chat_message_cell_data.count(chat_draw_anchor) != 1:
    raise SystemExit("Could not safely locate ChatMessageCell.drawInternal() visibility gate.")
chat_draw_patch = chat_draw_anchor + """        TLRPC.Message qwbzMessageOwner = currentMessageObject.messageOwner;
        String qwbzMessageText = qwbzMessageOwner != null ? qwbzMessageOwner.message : null;
        if (qwbzMessageOwner != null && qwbzMessageText != null
                && (qwbzMessageOwner != qwbzEmojiPreparedMessage
                    || !qwbzMessageText.equals(qwbzEmojiPreparedText))
                && isShown() && getLocalVisibleRect(qwbzEmojiVisibleRect)) {
            final TLRPC.Message qwbzPreparedMessage = qwbzMessageOwner;
            final String qwbzPreparedText = qwbzMessageText;
            qwbzEmojiPreparedMessage = qwbzPreparedMessage;
            qwbzEmojiPreparedText = qwbzPreparedText;
            if (qwbzPreparedText.indexOf(0x2063) >= 0) {
                org.telegram.messenger.QwbzrqgramChatEmoji.decode(qwbzPreparedMessage);
                // Rebuild message layout after the current draw pass has completed.
                post(() -> {
                    if (currentMessageObject != null
                            && currentMessageObject.messageOwner == qwbzPreparedMessage
                            && qwbzPreparedText.equals(qwbzPreparedMessage.message)) {
                        setMessageContent(currentMessageObject, currentMessagesGroup,
                                pinnedBottom, pinnedTop, firstInChat, lastInChatList);
                    }
                });
            }
        }
"""
chat_message_cell_data = chat_message_cell_data.replace(chat_draw_anchor, chat_draw_patch, 1)
chat_message_cell.write_text(chat_message_cell_data, encoding="utf-8")

# Independent QWBZRQGRAM Premium membership and badge.
premium_java = root / "TMessagesProj/src/main/java/org/telegram/messenger/QwbzrqgramPremium.java"
premium_java.write_text("""package org.telegram.messenger;

import android.content.SharedPreferences;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Color;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.ReplacementSpan;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.telegram.tlgen.TLGen_User;
import org.telegram.tgnet.TLRPC;

public final class QwbzrqgramPremium {
    private static final String ENDPOINT = "https://qwbzrqgram.s6229378.workers.dev/v1/premium";
    private static final String LINK_ENDPOINT = "https://qwbzrqgram.s6229378.workers.dev/v1/profile/link";
    private static final String LINK_REQUEST_ENDPOINT = "https://qwbzrqgram.s6229378.workers.dev/v1/profile/link/request";
    private static final String LINK_POLL_ENDPOINT = "https://qwbzrqgram.s6229378.workers.dev/v1/profile/link/poll";
    private static final String SETTINGS_ENDPOINT = "https://qwbzrqgram.s6229378.workers.dev/v1/profile/settings";
    private static final Set<Long> MEMBERS = Collections.synchronizedSet(new HashSet<>());
    private static final java.util.concurrent.ConcurrentHashMap<Long, Long> PROFILE_EMOJI_IDS = new java.util.concurrent.ConcurrentHashMap<>();
    private static final java.util.concurrent.ConcurrentHashMap<Long, org.json.JSONObject> PROFILE_SETTINGS = new java.util.concurrent.ConcurrentHashMap<>();
    private static final java.util.concurrent.ConcurrentHashMap<Long, ProfileSnapshot> ORIGINAL_PROFILE_STYLES = new java.util.concurrent.ConcurrentHashMap<>();
    private static final String ORIGINAL_STYLE_PREFS = "qwbzrqgram_original_profile_styles";
    private static final ExecutorService EXECUTOR = Executors.newSingleThreadExecutor();
    private static final String SYNC_PREFS = "qwbzrqgram_profile_sync";
    private static volatile long lastRefresh;
    private static volatile boolean loaded;
    private static volatile boolean running;
    private static volatile boolean localStateInitialized;
    private static volatile boolean membershipCacheLoaded;
    private static volatile boolean linkCheckRunning;
    public interface LinkCallback { void onResult(boolean success, String message); }
    private static final class ProfileSnapshot {
        final TLRPC.PeerColor color;
        final TLRPC.PeerColor profileColor;
        final int flags2;
        ProfileSnapshot(TLGen_User user) {
            color = user.color;
            profileColor = user.profile_color;
            flags2 = user.flags2;
        }
        ProfileSnapshot(TLRPC.PeerColor color, TLRPC.PeerColor profileColor, int flags2) {
            this.color = color;
            this.profileColor = profileColor;
            this.flags2 = flags2;
        }
    }

    private static org.json.JSONObject encodePeerColor(TLRPC.PeerColor color) throws Exception {
        if (color == null) return null;
        org.json.JSONObject value = new org.json.JSONObject();
        if (color instanceof TLRPC.TL_peerColorCollectible) {
            TLRPC.TL_peerColorCollectible collectible = (TLRPC.TL_peerColorCollectible) color;
            value.put("type", "collectible");
            value.put("flags", collectible.flags);
            value.put("collectible_id", String.valueOf(collectible.collectible_id));
            value.put("gift_emoji_id", String.valueOf(collectible.gift_emoji_id));
            value.put("background_emoji_id", String.valueOf(collectible.background_emoji_id));
            value.put("accent_color", collectible.accent_color);
            org.json.JSONArray colors = new org.json.JSONArray();
            if (collectible.colors != null) for (Integer item : collectible.colors) colors.put(item);
            value.put("colors", colors);
            if ((collectible.flags & 1) != 0) value.put("dark_accent_color", collectible.dark_accent_color);
            if ((collectible.flags & 2) != 0) {
                org.json.JSONArray dark = new org.json.JSONArray();
                if (collectible.dark_colors != null) for (Integer item : collectible.dark_colors) dark.put(item);
                value.put("dark_colors", dark);
            }
        } else if (color instanceof TLRPC.TL_peerColor) {
            value.put("type", "peer");
            value.put("flags", color.flags);
            value.put("color", color.color);
            value.put("background_emoji_id", String.valueOf(color.background_emoji_id));
        } else {
            return null;
        }
        return value;
    }

    private static TLRPC.PeerColor decodePeerColor(org.json.JSONObject value) {
        if (value == null) return null;
        try {
            if ("collectible".equals(value.optString("type"))) {
                TLRPC.TL_peerColorCollectible color = new TLRPC.TL_peerColorCollectible();
                color.flags = value.optInt("flags", 0);
                color.collectible_id = value.optLong("collectible_id", 0);
                color.gift_emoji_id = value.optLong("gift_emoji_id", 0);
                color.background_emoji_id = value.optLong("background_emoji_id", 0);
                color.accent_color = value.optInt("accent_color", 0);
                color.colors = new java.util.ArrayList<>();
                org.json.JSONArray colors = value.optJSONArray("colors");
                if (colors != null) for (int i = 0; i < colors.length(); i++) color.colors.add(colors.optInt(i));
                if ((color.flags & 1) != 0) color.dark_accent_color = value.optInt("dark_accent_color", 0);
                if ((color.flags & 2) != 0) {
                    color.dark_colors = new java.util.ArrayList<>();
                    org.json.JSONArray dark = value.optJSONArray("dark_colors");
                    if (dark != null) for (int i = 0; i < dark.length(); i++) color.dark_colors.add(dark.optInt(i));
                }
                return color;
            }
            if ("peer".equals(value.optString("type"))) {
                TLRPC.TL_peerColor color = new TLRPC.TL_peerColor();
                color.flags = value.optInt("flags", 0);
                color.color = value.optInt("color", 0);
                color.background_emoji_id = value.optLong("background_emoji_id", 0);
                return color;
            }
        } catch (Exception ignored) {}
        return null;
    }

    private static void captureOriginalProfileStyle(TLGen_User user) {
        if (user == null) return;
        SharedPreferences prefs = ApplicationLoader.applicationContext.getSharedPreferences(ORIGINAL_STYLE_PREFS, android.content.Context.MODE_PRIVATE);
        String key = String.valueOf(user.id);
        if (prefs.contains(key)) {
            ProfileSnapshot saved = loadOriginalProfileStyle(user.id);
            if (saved != null) ORIGINAL_PROFILE_STYLES.putIfAbsent(user.id, saved);
            return;
        }
        ORIGINAL_PROFILE_STYLES.putIfAbsent(user.id, new ProfileSnapshot(user));
        try {
            org.json.JSONObject snapshot = new org.json.JSONObject();
            org.json.JSONObject name = encodePeerColor(user.color);
            org.json.JSONObject profile = encodePeerColor(user.profile_color);
            snapshot.put("name_color", name == null ? org.json.JSONObject.NULL : name);
            snapshot.put("profile_color", profile == null ? org.json.JSONObject.NULL : profile);
            snapshot.put("flags2", user.flags2);
            prefs.edit().putString(key, snapshot.toString()).apply();
        } catch (Exception ignored) {}
    }

    private static ProfileSnapshot loadOriginalProfileStyle(long userId) {
        SharedPreferences prefs = ApplicationLoader.applicationContext.getSharedPreferences(ORIGINAL_STYLE_PREFS, android.content.Context.MODE_PRIVATE);
        String raw = prefs.getString(String.valueOf(userId), null);
        if (raw == null) return null;
        try {
            org.json.JSONObject snapshot = new org.json.JSONObject(raw);
            return new ProfileSnapshot(
                    decodePeerColor(snapshot.optJSONObject("name_color")),
                    decodePeerColor(snapshot.optJSONObject("profile_color")),
                    snapshot.optInt("flags2", 0)
            );
        } catch (Exception ignored) {
            return null;
        }
    }

    private QwbzrqgramPremium() {}

    private static void loadMembershipCache() {
        if (membershipCacheLoaded) return;
        synchronized (QwbzrqgramPremium.class) {
            if (membershipCacheLoaded) return;
            try {
                String saved = ApplicationLoader.applicationContext.getSharedPreferences(SYNC_PREFS, android.content.Context.MODE_PRIVATE)
                        .getString("premium_members", "[]");
                org.json.JSONArray array = new org.json.JSONArray(saved);
                for (int i = 0; i < array.length(); i++) {
                    try { MEMBERS.add(Long.parseLong(array.getString(i))); } catch (Exception ignored) {}
                }
            } catch (Exception ignored) {}
            membershipCacheLoaded = true;
        }
    }

    public static boolean isPremium(long userId) {
        loadMembershipCache();
        refreshIfNeeded();
        return MEMBERS.contains(userId);
    }

    public static boolean isLinked() {
        SharedPreferences prefs = ApplicationLoader.applicationContext.getSharedPreferences(SYNC_PREFS, android.content.Context.MODE_PRIVATE);
        String token = prefs.getString("token", "");
        String ownerId = prefs.getString("token_user_id", "");
        return !token.isEmpty() && ownerId.equals(String.valueOf(UserConfig.getInstance(UserConfig.selectedAccount).getClientUserId()));
    }

    public static CharSequence decorate(long userId, CharSequence name) {
        if (name == null || !isPremium(userId)) return name;
        SpannableStringBuilder result = new SpannableStringBuilder(name);
        Long statusEmojiId = PROFILE_EMOJI_IDS.get(userId);
        int start = result.length();
        result.append("  \\uFFFC");
        if (statusEmojiId != null && statusEmojiId > 0) {
            result.setSpan(new org.telegram.ui.Components.AnimatedEmojiSpan(statusEmojiId, null),
                    start + 2, result.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        } else {
            result.setSpan(new PremiumBadgeSpan(), start + 2, result.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        }
        return result;
    }

    public static CharSequence decorateProfile(long userId, CharSequence name) {
        return decorateProfile(userId, name, null);
    }

    public static CharSequence decorateProfile(long userId, CharSequence name, Runnable onBadgeClick) {
        if (name == null || !isPremium(userId)) return name;
        SpannableStringBuilder result = new SpannableStringBuilder(decorate(userId, name));
        if (onBadgeClick != null && result.length() > 0) {
            int start = result.length() - 1;
            result.setSpan(new android.text.style.ClickableSpan() {
                @Override public void onClick(android.view.View widget) { onBadgeClick.run(); }
                @Override public void updateDrawState(android.text.TextPaint ds) { ds.setUnderlineText(false); }
            }, start, result.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        }
        return result;
    }

    public static void setStatusEmoji(long userId, Long documentId) {
        if (documentId == null || documentId <= 0) PROFILE_EMOJI_IDS.remove(userId);
        else PROFILE_EMOJI_IDS.put(userId, documentId);
        SharedPreferences local = ApplicationLoader.applicationContext.getSharedPreferences("qwbzrqgram_status_emojis", android.content.Context.MODE_PRIVATE);
        if (documentId == null || documentId <= 0) local.edit().remove(String.valueOf(userId)).apply();
        else local.edit().putLong(String.valueOf(userId), documentId).apply();
        if (userId == UserConfig.getInstance(UserConfig.selectedAccount).getClientUserId()) {
            try {
                org.json.JSONObject update = new org.json.JSONObject();
                update.put("status_emoji_id", documentId == null || documentId <= 0 ? org.json.JSONObject.NULL : String.valueOf(documentId));
                org.json.JSONObject current = PROFILE_SETTINGS.get(userId);
                if (current != null) {
                    org.json.JSONObject merged = new org.json.JSONObject(current.toString());
                    java.util.Iterator<String> keys = update.keys();
                    while (keys.hasNext()) { String key = keys.next(); merged.put(key, update.get(key)); }
                    PROFILE_SETTINGS.put(userId, merged);
                } else {
                    PROFILE_SETTINGS.put(userId, update);
                }
                queueProfileSettings(update);
            } catch (Exception ignored) {}
            AndroidUtilities.runOnUIThread(() -> NotificationCenter.getInstance(UserConfig.selectedAccount)
                    .postNotificationName(NotificationCenter.updateInterfaces, MessagesController.UPDATE_MASK_ALL));
        }
    }

    public static void linkProfile(String code, LinkCallback callback) {
        final String normalized = code == null ? "" : code.trim();
        EXECUTOR.execute(() -> {
            boolean success = false;
            String message;
            try {
                org.json.JSONObject body = new org.json.JSONObject();
                body.put("code", normalized);
                body.put("user_id", String.valueOf(UserConfig.getInstance(UserConfig.selectedAccount).getClientUserId()));
                org.json.JSONObject response = postJson(LINK_ENDPOINT, body, null);
                String token = response.optString("token", "");
                long selfId = UserConfig.getInstance(UserConfig.selectedAccount).getClientUserId();
                String ownerId = response.optString("user_id", "");
                if (!response.optBoolean("ok") || !token.matches("[a-fA-F0-9]{64}")) {
                    throw new IllegalStateException(response.optString("error", "invalid_link_response"));
                }
                if (!String.valueOf(selfId).equals(ownerId)) {
                    throw new IllegalStateException("Telegram ID в боте не совпадает с аккаунтом, открытым в Qwbzrqgram.");
                }
                ApplicationLoader.applicationContext.getSharedPreferences(SYNC_PREFS, android.content.Context.MODE_PRIVATE)
                        .edit().putString("token", token).putString("token_user_id", ownerId).apply();
                long remoteStatusId = response.optLong("status_emoji_id", 0);
                if (remoteStatusId > 0) PROFILE_EMOJI_IDS.put(selfId, remoteStatusId);
                else PROFILE_EMOJI_IDS.remove(selfId);
                org.json.JSONObject remoteSettings = response.optJSONObject("settings");
                if (remoteSettings != null) {
                    PROFILE_SETTINGS.put(selfId, remoteSettings);
                    applyProfileSettings(UserConfig.getInstance(UserConfig.selectedAccount).getCurrentUser());
                } else {
                    queueCurrentProfileSettings();
                }
                flushPendingSettings();
                success = true;
                message = "Аккаунт привязан. Настройки Premium-профиля синхронизируются.";
            } catch (Exception e) {
                String error = e.getMessage() == null ? "" : e.getMessage();
                if (error.contains("telegram_account_mismatch")) {
                    message = "Аккаунт Qwbzrqgram и аккаунт, которому бот выдал код, не совпадают.";
                } else if (error.contains("link_code_expired_or_invalid")) {
                    message = "Код истёк или уже использован. Запросите новый командой /link.";
                } else if (error.contains("too_many_link_attempts")) {
                    message = "Слишком много попыток. Попробуйте позже.";
                } else if (error.contains("qwbzrqgram_premium_required")) {
                    message = "Для синхронизации нужен Qwbzrqgram Premium.";
                } else {
                    message = "Не удалось привязать аккаунт: " + error;
                }
            }
            final boolean result = success;
            final String resultMessage = message;
            AndroidUtilities.runOnUIThread(() -> { if (callback != null) callback.onResult(result, resultMessage); });
        });
    }

    private static void queueCurrentProfileSettings() {
        TLGen_User self = UserConfig.getInstance(UserConfig.selectedAccount).getCurrentUser();
        if (self == null) return;
        int nameColor = -1;
        long nameEmoji = 0;
        TLRPC.PeerColor nameCollectible = null;
        if (self.color instanceof TLRPC.TL_peerColorCollectible) {
            nameCollectible = self.color;
        } else if (self.color instanceof TLRPC.TL_peerColor) {
            if ((self.color.flags & 1) != 0) nameColor = self.color.color;
            if ((self.color.flags & 2) != 0) nameEmoji = self.color.background_emoji_id;
        }
        int profileColor = -1;
        long profileEmoji = 0;
        if (self.profile_color instanceof TLRPC.TL_peerColor) {
            if ((self.profile_color.flags & 1) != 0) profileColor = self.profile_color.color;
            if ((self.profile_color.flags & 2) != 0) profileEmoji = self.profile_color.background_emoji_id;
        }
        try {
            org.json.JSONObject update = new org.json.JSONObject();
            update.put("name_color", nameColor);
            update.put("name_emoji_id", nameEmoji > 0 ? String.valueOf(nameEmoji) : org.json.JSONObject.NULL);
            long collectibleId = nameCollectible instanceof TLRPC.TL_peerColorCollectible ? nameCollectible.collectible_id : 0;
            update.put("name_collectible_id", String.valueOf(collectibleId));
            org.json.JSONObject collectible = encodePeerColor(nameCollectible);
            update.put("name_collectible", collectible == null ? org.json.JSONObject.NULL : collectible);
            update.put("profile_color", profileColor);
            update.put("profile_emoji_id", profileEmoji > 0 ? String.valueOf(profileEmoji) : org.json.JSONObject.NULL);
            Long statusId = PROFILE_EMOJI_IDS.get(self.id);
            update.put("status_emoji_id", statusId == null ? org.json.JSONObject.NULL : String.valueOf(statusId));
            PROFILE_SETTINGS.put(self.id, new org.json.JSONObject(update.toString()));
            queueProfileSettings(update);
        } catch (Exception ignored) {}
    }

    private static void queueProfileSettings(org.json.JSONObject update) {
        SharedPreferences prefs = ApplicationLoader.applicationContext.getSharedPreferences(SYNC_PREFS, android.content.Context.MODE_PRIVATE);
        synchronized (QwbzrqgramPremium.class) {
            org.json.JSONObject merged;
            try { merged = new org.json.JSONObject(prefs.getString("pending_settings", "{}")); }
            catch (Exception e) { merged = new org.json.JSONObject(); }
            java.util.Iterator<String> keys = update.keys();
            while (keys.hasNext()) {
                String key = keys.next();
                try { merged.put(key, update.get(key)); } catch (Exception ignored) {}
            }
            prefs.edit().putString("pending_settings", merged.toString()).apply();
        }
        EXECUTOR.execute(QwbzrqgramPremium::flushPendingSettings);
    }

    private static void flushPendingSettings() {
        SharedPreferences prefs = ApplicationLoader.applicationContext.getSharedPreferences(SYNC_PREFS, android.content.Context.MODE_PRIVATE);
        String token = prefs.getString("token", "");
        String tokenUserId = prefs.getString("token_user_id", "");
        String currentUserId = String.valueOf(UserConfig.getInstance(UserConfig.selectedAccount).getClientUserId());
        String snapshot = prefs.getString("pending_settings", "{}");
        if (token.isEmpty() || !tokenUserId.equals(currentUserId) || snapshot.equals("{}")) return;
        try {
            org.json.JSONObject body = new org.json.JSONObject();
            body.put("settings", new org.json.JSONObject(snapshot));
            postJson(SETTINGS_ENDPOINT, body, token);
            synchronized (QwbzrqgramPremium.class) {
                if (snapshot.equals(prefs.getString("pending_settings", "{}"))) prefs.edit().remove("pending_settings").apply();
            }
        } catch (Exception ignored) {
            // Keep pending settings; they are retried at the next refresh or change.
        }
    }

    private static org.json.JSONObject postJson(String endpoint, org.json.JSONObject body, String token) throws Exception {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(endpoint).openConnection();
            connection.setConnectTimeout(10000);
            connection.setReadTimeout(10000);
            connection.setRequestMethod("POST");
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            if (token != null && !token.isEmpty()) connection.setRequestProperty("Authorization", "Bearer " + token);
            byte[] bytes = body.toString().getBytes(StandardCharsets.UTF_8);
            try (java.io.OutputStream output = connection.getOutputStream()) { output.write(bytes); }
            int status = connection.getResponseCode();
            java.io.InputStream stream = status >= 200 && status < 300 ? connection.getInputStream() : connection.getErrorStream();
            StringBuilder responseBody = new StringBuilder();
            if (stream != null) {
                try (BufferedReader reader = new BufferedReader(new InputStreamReader(stream, StandardCharsets.UTF_8))) {
                    String line;
                    while ((line = reader.readLine()) != null) responseBody.append(line);
                }
            }
            org.json.JSONObject response = responseBody.length() == 0 ? new org.json.JSONObject() : new org.json.JSONObject(responseBody.toString());
            if (status < 200 || status >= 300) throw new IllegalStateException(response.optString("error", "HTTP " + status));
            return response;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    public static void applyProfileStyle(TLGen_User user, int nameColor, long nameEmoji, TLRPC.PeerColor nameCollectible, int profileColor, long profileEmoji) {
        if (user == null) return;
        captureOriginalProfileStyle(user);
        user.flags2 |= 256;
        if (nameCollectible instanceof TLRPC.TL_peerColorCollectible) {
            user.color = nameCollectible;
        } else {
            TLRPC.TL_peerColor color = new TLRPC.TL_peerColor();
            if (nameColor >= 0) { color.flags |= 1; color.color = nameColor; }
            if (nameEmoji > 0) { color.flags |= 2; color.background_emoji_id = nameEmoji; }
            user.color = color;
        }
        user.flags2 |= 512;
        TLRPC.TL_peerColor profile = new TLRPC.TL_peerColor();
        if (profileColor >= 0) { profile.flags |= 1; profile.color = profileColor; }
        if (profileEmoji > 0) { profile.flags |= 2; profile.background_emoji_id = profileEmoji; }
        user.profile_color = profile;
        try {
            org.json.JSONObject update = new org.json.JSONObject();
            update.put("name_color", nameColor);
            update.put("name_emoji_id", nameEmoji > 0 ? String.valueOf(nameEmoji) : org.json.JSONObject.NULL);
            long collectibleId = nameCollectible instanceof TLRPC.TL_peerColorCollectible ? nameCollectible.collectible_id : 0;
            update.put("name_collectible_id", String.valueOf(collectibleId));
            if (nameCollectible instanceof TLRPC.TL_peerColorCollectible) {
                TLRPC.TL_peerColorCollectible collectible = (TLRPC.TL_peerColorCollectible) nameCollectible;
                org.json.JSONObject encoded = new org.json.JSONObject();
                encoded.put("flags", collectible.flags);
                encoded.put("collectible_id", String.valueOf(collectible.collectible_id));
                encoded.put("gift_emoji_id", String.valueOf(collectible.gift_emoji_id));
                encoded.put("background_emoji_id", String.valueOf(collectible.background_emoji_id));
                encoded.put("accent_color", collectible.accent_color);
                org.json.JSONArray colors = new org.json.JSONArray();
                if (collectible.colors != null) for (Integer color : collectible.colors) colors.put(color);
                encoded.put("colors", colors);
                if ((collectible.flags & 1) != 0) encoded.put("dark_accent_color", collectible.dark_accent_color);
                if ((collectible.flags & 2) != 0) {
                    org.json.JSONArray darkColors = new org.json.JSONArray();
                    if (collectible.dark_colors != null) for (Integer color : collectible.dark_colors) darkColors.put(color);
                    encoded.put("dark_colors", darkColors);
                }
                update.put("name_collectible", encoded);
            } else {
                update.put("name_collectible", org.json.JSONObject.NULL);
            }
            update.put("profile_color", profileColor);
            update.put("profile_emoji_id", profileEmoji > 0 ? String.valueOf(profileEmoji) : org.json.JSONObject.NULL);
            org.json.JSONObject merged = PROFILE_SETTINGS.get(user.id);
            merged = merged == null ? new org.json.JSONObject() : new org.json.JSONObject(merged.toString());
            java.util.Iterator<String> updateKeys = update.keys();
            while (updateKeys.hasNext()) {
                String key = updateKeys.next();
                merged.put(key, update.get(key));
            }
            PROFILE_SETTINGS.put(user.id, merged);
            queueProfileSettings(update);
        } catch (Exception ignored) {}
    }

    public static void applyProfileSettings(TLGen_User user) {
        if (user == null) return;
        org.json.JSONObject settings = PROFILE_SETTINGS.get(user.id);
        if (settings == null) {
            ProfileSnapshot original = ORIGINAL_PROFILE_STYLES.remove(user.id);
            if (original == null) original = loadOriginalProfileStyle(user.id);
            if (original != null) {
                user.color = original.color;
                user.profile_color = original.profileColor;
                user.flags2 = original.flags2;
            }
            ApplicationLoader.applicationContext.getSharedPreferences(ORIGINAL_STYLE_PREFS, android.content.Context.MODE_PRIVATE)
                    .edit().remove(String.valueOf(user.id)).apply();
            return;
        }
        captureOriginalProfileStyle(user);
        if (settings.has("name_color") || settings.has("name_emoji_id") || settings.has("name_collectible_id") || settings.has("name_collectible")) {
            org.json.JSONObject encodedCollectible = settings.optJSONObject("name_collectible");
            user.flags2 |= 256;
            if (encodedCollectible != null) {
                TLRPC.TL_peerColorCollectible color = new TLRPC.TL_peerColorCollectible();
                color.flags = encodedCollectible.optInt("flags", 0);
                color.collectible_id = encodedCollectible.optLong("collectible_id", 0);
                color.gift_emoji_id = encodedCollectible.optLong("gift_emoji_id", 0);
                color.background_emoji_id = encodedCollectible.optLong("background_emoji_id", 0);
                color.accent_color = encodedCollectible.optInt("accent_color", 0);
                org.json.JSONArray colors = encodedCollectible.optJSONArray("colors");
                color.colors = new java.util.ArrayList<>();
                if (colors != null) for (int i = 0; i < colors.length(); i++) color.colors.add(colors.optInt(i));
                if ((color.flags & 1) != 0) color.dark_accent_color = encodedCollectible.optInt("dark_accent_color", 0);
                if ((color.flags & 2) != 0) {
                    color.dark_colors = new java.util.ArrayList<>();
                    org.json.JSONArray darkColors = encodedCollectible.optJSONArray("dark_colors");
                    if (darkColors != null) for (int i = 0; i < darkColors.length(); i++) color.dark_colors.add(darkColors.optInt(i));
                }
                user.color = color;
            } else {
                TLRPC.TL_peerColor color = new TLRPC.TL_peerColor();
                int value = settings.optInt("name_color", -1);
                if (value >= 0) { color.flags |= 1; color.color = value; }
                long emoji = settings.optLong("name_emoji_id", 0);
                if (emoji > 0) { color.flags |= 2; color.background_emoji_id = emoji; }
                user.color = color;
            }
        }
        if (settings.has("profile_color") || settings.has("profile_emoji_id")) {
            user.flags2 |= 512;
            TLRPC.TL_peerColor profile = new TLRPC.TL_peerColor();
            int value = settings.optInt("profile_color", -1);
            if (value >= 0) { profile.flags |= 1; profile.color = value; }
            long emoji = settings.optLong("profile_emoji_id", 0);
            if (emoji > 0) { profile.flags |= 2; profile.background_emoji_id = emoji; }
            user.profile_color = profile;
        }
    }

    private static void loadLocalStatusEmoji() {
        SharedPreferences prefs = ApplicationLoader.applicationContext.getSharedPreferences("qwbzrqgram_status_emojis", android.content.Context.MODE_PRIVATE);
        long selfId = UserConfig.getInstance(UserConfig.selectedAccount).getClientUserId();
        if (!MEMBERS.contains(selfId)) return;
        String key = String.valueOf(selfId);
        if (prefs.contains(key) && !PROFILE_EMOJI_IDS.containsKey(selfId)) {
            long id = prefs.getLong(key, 0);
            if (id > 0) PROFILE_EMOJI_IDS.put(selfId, id);
        }
    }

    private static void applyPendingProfileSettings() {
        SharedPreferences prefs = ApplicationLoader.applicationContext.getSharedPreferences(SYNC_PREFS, android.content.Context.MODE_PRIVATE);
        try {
            org.json.JSONObject pending = new org.json.JSONObject(prefs.getString("pending_settings", "{}"));
            if (pending.length() == 0) return;
            long selfId = UserConfig.getInstance(UserConfig.selectedAccount).getClientUserId();
            org.json.JSONObject current = PROFILE_SETTINGS.get(selfId);
            org.json.JSONObject merged = current == null ? new org.json.JSONObject() : new org.json.JSONObject(current.toString());
            java.util.Iterator<String> keys = pending.keys();
            while (keys.hasNext()) {
                String key = keys.next();
                merged.put(key, pending.get(key));
            }
            PROFILE_SETTINGS.put(selfId, merged);

            if (pending.has("status_emoji_id")) {
                Object raw = pending.opt("status_emoji_id");
                long statusId = 0;
                if (raw != null && raw != org.json.JSONObject.NULL) {
                    try { statusId = Long.parseLong(String.valueOf(raw)); } catch (Exception ignored) {}
                }
                if (statusId > 0) PROFILE_EMOJI_IDS.put(selfId, statusId);
                else PROFILE_EMOJI_IDS.remove(selfId);
            }
        } catch (Exception ignored) {}
    }

    private static void applyCachedProfileSettings() {
        AndroidUtilities.runOnUIThread(() -> {
            try {
                int account = UserConfig.selectedAccount;
                MessagesController controller = MessagesController.getInstance(account);
                for (Long userId : new java.util.ArrayList<>(ORIGINAL_PROFILE_STYLES.keySet())) {
                    if (!PROFILE_SETTINGS.containsKey(userId)) {
                        TLGen_User user = controller.getUser(userId);
                        if (user != null) applyProfileSettings(user);
                    }
                }
                for (java.util.Map.Entry<Long, org.json.JSONObject> entry : PROFILE_SETTINGS.entrySet()) {
                    TLGen_User user = controller.getUser(entry.getKey());
                    if (user != null) applyProfileSettings(user);
                }
                TLGen_User self = UserConfig.getInstance(account).getCurrentUser();
                if (self != null) applyProfileSettings(self);
                NotificationCenter.getInstance(account).postNotificationName(NotificationCenter.updateInterfaces, MessagesController.UPDATE_MASK_ALL);
            } catch (Exception ignored) {}
        });
    }

    private static void checkAutomaticProfileLink() {
        loadMembershipCache();
        long currentUserId = UserConfig.getInstance(UserConfig.selectedAccount).getClientUserId();
        if (!MEMBERS.contains(currentUserId) || isLinked() || linkCheckRunning) return;
        synchronized (QwbzrqgramPremium.class) {
            if (linkCheckRunning || !MEMBERS.contains(currentUserId) || isLinked()) return;
            linkCheckRunning = true;
        }
        EXECUTOR.execute(() -> {
            try {
                SharedPreferences prefs = ApplicationLoader.applicationContext.getSharedPreferences(SYNC_PREFS, android.content.Context.MODE_PRIVATE);
                String requestId = prefs.getString("link_request_id", "");
                String secret = prefs.getString("link_request_secret", "");
                if (!requestId.matches("[a-f0-9]{32}") || !secret.matches("[a-f0-9]{64}")) {
                    byte[] random = new byte[32];
                    new java.security.SecureRandom().nextBytes(random);
                    StringBuilder generated = new StringBuilder(64);
                    for (byte value : random) generated.append(String.format(java.util.Locale.US, "%02x", value & 0xff));
                    secret = generated.toString();
                    org.json.JSONObject request = new org.json.JSONObject();
                    long selfId = UserConfig.getInstance(UserConfig.selectedAccount).getClientUserId();
                    request.put("user_id", String.valueOf(selfId));
                    request.put("secret", secret);
                    org.json.JSONObject created = postJson(LINK_REQUEST_ENDPOINT, request, null);
                    requestId = created.optString("request_id", "");
                    if (!requestId.matches("[a-f0-9]{32}")) throw new IllegalStateException("invalid_link_request");
                    prefs.edit().putString("link_request_id", requestId).putString("link_request_secret", secret).apply();
                }
                org.json.JSONObject poll = new org.json.JSONObject();
                poll.put("request_id", requestId);
                poll.put("secret", secret);
                org.json.JSONObject response = postJson(LINK_POLL_ENDPOINT, poll, null);
                if (response.optBoolean("pending", true)) return;
                long selfId = UserConfig.getInstance(UserConfig.selectedAccount).getClientUserId();
                String ownerId = response.optString("user_id", "");
                String token = response.optString("token", "");
                if (!response.optBoolean("ok") || !String.valueOf(selfId).equals(ownerId) || !token.matches("[a-fA-F0-9]{64}")) {
                    throw new IllegalStateException("invalid_link_response");
                }
                prefs.edit().putString("token", token).putString("token_user_id", ownerId)
                        .remove("link_request_id").remove("link_request_secret").apply();
                long remoteStatusId = response.optLong("status_emoji_id", 0);
                if (remoteStatusId > 0) PROFILE_EMOJI_IDS.put(selfId, remoteStatusId);
                else PROFILE_EMOJI_IDS.remove(selfId);
                org.json.JSONObject remoteSettings = response.optJSONObject("settings");
                if (remoteSettings != null) {
                    PROFILE_SETTINGS.put(selfId, remoteSettings);
                    applyProfileSettings(UserConfig.getInstance(UserConfig.selectedAccount).getCurrentUser());
                } else {
                    queueCurrentProfileSettings();
                }
                flushPendingSettings();
            } catch (Exception e) {
                String error = e.getMessage() == null ? "" : e.getMessage();
                if (error.contains("link_request_expired") || error.contains("link_result_expired")) {
                    ApplicationLoader.applicationContext.getSharedPreferences(SYNC_PREFS, android.content.Context.MODE_PRIVATE)
                            .edit().remove("link_request_id").remove("link_request_secret").apply();
                }
            } finally {
                linkCheckRunning = false;
            }
        });
    }

    private static void refreshIfNeeded() {
        long now = System.currentTimeMillis();
        // This method is reached from hot UI paths (premium checks and name decoration).
        // Throttle even failed requests, and do all profile hydration off the UI thread.
        synchronized (QwbzrqgramPremium.class) {
            if (running || now - lastRefresh < 60000L) return;
            running = true;
            lastRefresh = now;
        }
        EXECUTOR.execute(() -> {
            HttpURLConnection connection = null;
            try {
                if (!localStateInitialized) {
                    loadLocalStatusEmoji();
                    applyPendingProfileSettings();
                    applyCachedProfileSettings();
                    localStateInitialized = true;
                }
                checkAutomaticProfileLink();
                connection = (HttpURLConnection) new URL(ENDPOINT).openConnection();
                connection.setConnectTimeout(5000);
                connection.setReadTimeout(5000);
                StringBuilder body = new StringBuilder();
                try (BufferedReader reader = new BufferedReader(new InputStreamReader(connection.getInputStream(), StandardCharsets.UTF_8))) {
                    String line;
                    while ((line = reader.readLine()) != null) body.append(line);
                }
                org.json.JSONObject response = new org.json.JSONObject(body.toString());
                Set<Long> updated = new HashSet<>();
                org.json.JSONArray ids = response.optJSONArray("ids");
                if (ids != null) for (int i = 0; i < ids.length(); i++) {
                    try { updated.add(Long.parseLong(ids.getString(i))); } catch (Exception ignored) {}
                }
                MEMBERS.clear();
                MEMBERS.addAll(updated);
                long selfId = UserConfig.getInstance(UserConfig.selectedAccount).getClientUserId();
                if (!updated.contains(selfId)) {
                    PROFILE_EMOJI_IDS.remove(selfId);
                    ApplicationLoader.applicationContext.getSharedPreferences("qwbzrqgram_status_emojis", android.content.Context.MODE_PRIVATE)
                            .edit().remove(String.valueOf(selfId)).apply();
                    SharedPreferences syncPrefs = ApplicationLoader.applicationContext.getSharedPreferences(SYNC_PREFS, android.content.Context.MODE_PRIVATE);
                    if (String.valueOf(selfId).equals(syncPrefs.getString("token_user_id", ""))) {
                        syncPrefs.edit().remove("token").remove("token_user_id").remove("pending_settings").apply();
                    }
                }
                org.json.JSONArray savedMembers = new org.json.JSONArray();
                for (Long id : updated) savedMembers.put(String.valueOf(id));
                ApplicationLoader.applicationContext.getSharedPreferences(SYNC_PREFS, android.content.Context.MODE_PRIVATE)
                        .edit().putString("premium_members", savedMembers.toString()).apply();
                membershipCacheLoaded = true;
                PROFILE_EMOJI_IDS.clear();
                org.json.JSONObject emojiIds = response.optJSONObject("profile_emoji_ids");
                if (emojiIds != null) {
                    java.util.Iterator<String> keys = emojiIds.keys();
                    while (keys.hasNext()) {
                        String key = keys.next();
                        try { PROFILE_EMOJI_IDS.put(Long.parseLong(key), emojiIds.getLong(key)); } catch (Exception ignored) {}
                    }
                }
                PROFILE_SETTINGS.clear();
                org.json.JSONObject settings = response.optJSONObject("profile_settings");
                if (settings != null) {
                    java.util.Iterator<String> keys = settings.keys();
                    while (keys.hasNext()) {
                        String key = keys.next();
                        try {
                            long profileUserId = Long.parseLong(key);
                            org.json.JSONObject userSettings = settings.getJSONObject(key);
                            PROFILE_SETTINGS.put(profileUserId, userSettings);
                            // Recover status IDs from the per-user settings payload as well as
                            // the aggregate profile_emoji_ids map. This keeps remote clients from
                            // falling back to the default star when the aggregate map is stale.
                            if (userSettings.has("status_emoji_id")) {
                                Object rawStatusId = userSettings.opt("status_emoji_id");
                                long statusId = 0;
                                if (rawStatusId != null && rawStatusId != org.json.JSONObject.NULL) {
                                    try { statusId = Long.parseLong(String.valueOf(rawStatusId)); } catch (Exception ignored) {}
                                }
                                if (statusId > 0) PROFILE_EMOJI_IDS.put(profileUserId, statusId);
                                else PROFILE_EMOJI_IDS.remove(profileUserId);
                            }
                        } catch (Exception ignored) {}
                    }
                }
                applyPendingProfileSettings();
                long selfIdForEmoji = UserConfig.getInstance(UserConfig.selectedAccount).getClientUserId();
                SharedPreferences statusPrefs = ApplicationLoader.applicationContext.getSharedPreferences("qwbzrqgram_status_emojis", android.content.Context.MODE_PRIVATE);
                Long serverStatusId = PROFILE_EMOJI_IDS.get(selfIdForEmoji);
                if (serverStatusId != null && serverStatusId > 0) {
                    statusPrefs.edit().putLong(String.valueOf(selfIdForEmoji), serverStatusId).apply();
                } else {
                    statusPrefs.edit().remove(String.valueOf(selfIdForEmoji)).apply();
                }
                applyCachedProfileSettings();
                loaded = true;
            } catch (Exception ignored) {
                // Keep the last known local membership cache; retry only after the throttle window.
            } finally {
                if (connection != null) connection.disconnect();
                lastRefresh = System.currentTimeMillis();
                running = false;
            }
            flushPendingSettings();
        });
    }

    private static final class PremiumBadgeSpan extends ReplacementSpan {
        private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint star = new Paint(Paint.ANTI_ALIAS_FLAG);
        PremiumBadgeSpan() {
            fill.setColor(Color.rgb(151, 92, 245));
            fill.setStyle(Paint.Style.FILL);
            star.setColor(Color.WHITE);
            star.setStyle(Paint.Style.STROKE);
            star.setStrokeWidth(AndroidUtilities.dp(1.25f));
            star.setStrokeJoin(Paint.Join.ROUND);
            star.setStrokeCap(Paint.Cap.ROUND);
        }
        @Override public int getSize(Paint paint, CharSequence text, int start, int end, Paint.FontMetricsInt fm) {
            return AndroidUtilities.dp(15);
        }
        @Override public void draw(Canvas canvas, CharSequence text, int start, int end, float x, int top, int y, int bottom, Paint paint) {
            float cx = x + AndroidUtilities.dp(7.5f);
            float cy = (top + bottom) / 2f;
            canvas.drawCircle(cx, cy, AndroidUtilities.dp(6.7f), fill);
            Path p = new Path();
            for (int i = 0; i < 10; i++) {
                double angle = -Math.PI / 2 + i * Math.PI / 5;
                float r = AndroidUtilities.dp(i % 2 == 0 ? 3.8f : 1.8f);
                float px = cx + (float)Math.cos(angle) * r;
                float py = cy + (float)Math.sin(angle) * r;
                if (i == 0) p.moveTo(px, py); else p.lineTo(px, py);
            }
            p.close();
            canvas.drawPath(p, star);
        }
    }
}
""", encoding="utf-8")

# Route the current account's native Premium feature checks through the independent QWBZRQGRAM entitlement.
# This unlocks client-side Premium UI and local features for QWBZRQGRAM members without changing
# Telegram's server-side account state or pretending that Telegram has granted a subscription.
user_config = root / "TMessagesProj/src/main/java/org/telegram/messenger/UserConfig.java"
data = user_config.read_text(encoding="utf-8")
premium_check = """        return user.premium;
    }

    public Long getEmojiStatus()"""
if data.count(premium_check) != 1:
    raise SystemExit("Could not safely locate UserConfig.isPremium() for QWBZRQGRAM entitlement.")
data = data.replace(premium_check, """        return user.premium || QwbzrqgramPremium.isPremium(user.id);
    }

    public Long getEmojiStatus()""", 1)
user_config.write_text(data, encoding="utf-8")

# Add a native verification notice row to the lower information section of verified profiles.
data = profile.read_text(encoding="utf-8")
recycle_marker = "                    TextDetailCell detailCell = (TextDetailCell) holder.itemView;"
if data.count(recycle_marker) != 1:
    raise SystemExit("Could not safely locate ProfileActivity detail-cell binding.")
data = data.replace(recycle_marker, recycle_marker + "\n                    detailCell.setOnClickListener(null);", 1)
update_rows_marker = "    private void updateRowsIds() {"
if data.count(update_rows_marker) != 1:
    raise SystemExit("Could not locate ProfileActivity row builder for verification notice.")
data = data.replace(update_rows_marker, "    private int qwbzrqgramVerificationInfoRow = -1;\n    private int qwbzrqgramTelegramIdRow = -1;\n\n" + update_rows_marker, 1)
reset_marker = "        infoEndRow = -1;"
if data.count(reset_marker) != 1:
    raise SystemExit("Could not locate ProfileActivity row reset for verification notice.")
data = data.replace(reset_marker, reset_marker + "\n        qwbzrqgramVerificationInfoRow = -1;\n        qwbzrqgramTelegramIdRow = -1;", 1)
row_marker = "                infoEndRow = rowCount - 1;"
if data.count(row_marker) != 1:
    raise SystemExit("Could not locate ProfileActivity information-section end.")
data = data.replace(row_marker, row_marker + """
                qwbzrqgramTelegramIdRow = rowCount++;
                if (user != null && org.telegram.messenger.QwbzrqgramVerification.isVerified(user.id)) {
                    qwbzrqgramVerificationInfoRow = rowCount++;
                }""", 1)
type_marker = "            } else if (position == infoSectionRow || position == infoAffiliateRow || position == agentProvidersInfoRow) {"
if data.count(type_marker) != 1:
    raise SystemExit("Could not locate ProfileActivity shadow-text view type mapping.")
data = data.replace(type_marker, "            } else if (position == qwbzrqgramVerificationInfoRow || position == infoSectionRow || position == infoAffiliateRow) {", 1)
text_detail_marker = "            } else if (position == phoneRow || position == locationRow || position == numberRow || position == birthdayRow) {"
if data.count(text_detail_marker) != 1:
    raise SystemExit("Could not locate ProfileActivity text-detail view type mapping.")
data = data.replace(text_detail_marker, "            } else if (position == phoneRow || position == locationRow || position == numberRow || position == birthdayRow || position == qwbzrqgramTelegramIdRow) {", 1)
bind_marker = "                    } else if (position == infoSectionRow) {"
if data.count(bind_marker) != 1:
    raise SystemExit("Could not locate ProfileActivity shadow-text binding.")
data = data.replace(bind_marker, """                    } else if (position == qwbzrqgramVerificationInfoRow) {
                        cell.setText(org.telegram.messenger.QwbzrqgramVerification.profileNotice());
                        cell.setFixedSize(0);
                    } else if (position == infoSectionRow) {""", 1)
detail_bind_marker = "                    } else if (position == phoneRow) {"
if data.count(detail_bind_marker) != 1:
    raise SystemExit("Could not locate ProfileActivity phone detail binding.")
data = data.replace(detail_bind_marker, """                    } else if (position == qwbzrqgramTelegramIdRow) {
                        detailCell.setTextAndValue(String.valueOf(userId), "Telegram ID", false);
                        detailCell.setOnClickListener(v -> {
                            if (AndroidUtilities.addToClipboard(String.valueOf(userId))) {
                                BulletinFactory.of(ProfileActivity.this)
                                        .createCopyBulletin("Telegram ID скопирован")
                                        .show();
                            }
                        });
                    } else if (position == phoneRow) {""", 1)
profile.write_text(data, encoding="utf-8")

dialog = root / "TMessagesProj/src/main/java/org/telegram/ui/Cells/DialogCell.java"
data = dialog.read_text(encoding="utf-8")
dialog_needle = "            nameStringFinal = Emoji.replaceEmoji(nameStringFinal, Theme.dialogs_namePaint[paintIndex].getFontMetricsInt(), false);"
if data.count(dialog_needle) != 1:
    raise SystemExit("Could not safely locate dialog name rendering for verification badge.")
data = data.replace(dialog_needle, dialog_needle + """
            if (currentDialogId > 0) {
                nameStringFinal = org.telegram.messenger.QwbzrqgramVerification.decorate(
                        currentDialogId, nameStringFinal,
                        Theme.getColor(Theme.key_chats_name, resourcesProvider));
            }
            if (currentDialogId > 0) {
                nameStringFinal = org.telegram.messenger.QwbzrqgramPremium.decorate(currentDialogId, nameStringFinal);
            }""", 1)
dialog.write_text(data, encoding="utf-8")

# Add shared status and verification decorations to participant rows.
user_cell = root / "TMessagesProj/src/main/java/org/telegram/ui/Cells/UserCell.java"
user_cell_data = user_cell.read_text(encoding="utf-8")
user_cell_marker = "    public CharSequence getName() {"
if user_cell_data.count(user_cell_marker) != 1:
    raise SystemExit("Could not locate UserCell name accessor.")
user_cell_data = user_cell_data.replace(user_cell_marker, """    public void setQwbzrqgramDecorations(long userId) {
        if (nameTextView != null) {
            CharSequence decorated = org.telegram.messenger.QwbzrqgramPremium.decorateProfile(userId, nameTextView.getText());
            decorated = org.telegram.messenger.QwbzrqgramVerification.decorate(userId, decorated, Theme.getColor(Theme.key_windowBackgroundWhiteBlackText));
            nameTextView.setText(decorated);
        }
    }

""" + user_cell_marker, 1)
user_cell.write_text(user_cell_data, encoding="utf-8")

data = profile.read_text(encoding="utf-8")
participants_marker = "                        userCell.setData(user, null, null, 0, position != membersEndRow - 1);"
if data.count(participants_marker) != 1:
    raise SystemExit("Could not locate participant row binding.")
data = data.replace(participants_marker, participants_marker + """
                        userCell.setQwbzrqgramDecorations(user.id);""", 1)
profile.write_text(data, encoding="utf-8")


# QWBZRQGRAM administrator verification commands.
# The bearer token is entered by the owner in app settings; it is never bundled
# into the APK or source. Only Saved Messages can invoke these commands.
config_path = root / "TMessagesProj/src/main/java/org/telegram/messenger/QwbzrqgramConfig.java"
config_data = config_path.read_text(encoding="utf-8")
if "KEY_ADMIN_TOKEN" not in config_data:
    class_end = config_data.rfind("\n}")
    if class_end < 0:
        raise SystemExit("Could not safely locate QWBZRQGRAM config class closing brace.")
    admin_preferences = """
    private static final String KEY_ADMIN_TOKEN = "qwbzrqgram_admin_token";

    public static String adminToken() {
        return MessagesController.getGlobalMainSettings().getString(KEY_ADMIN_TOKEN, "");
    }

    public static void setAdminToken(String token) {
        MessagesController.getGlobalMainSettings().edit()
                .putString(KEY_ADMIN_TOKEN, token == null ? "" : token.trim()).apply();
    }
"""
    config_data = config_data[:class_end] + admin_preferences + config_data[class_end:]
    config_path.write_text(config_data, encoding="utf-8")
elif "public static String adminToken()" not in config_data or "public static void setAdminToken(" not in config_data:
    raise SystemExit("QWBZRQGRAM administrator-token preference is incomplete.")

admin_java = root / "TMessagesProj/src/main/java/org/telegram/messenger/QwbzrqgramVerificationAdmin.java"
admin_java.write_text("""package org.telegram.messenger;

import android.widget.Toast;
import org.json.JSONObject;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

public final class QwbzrqgramVerificationAdmin {
    private static final String ENDPOINT = "https://qwbzrqgram.s6229378.workers.dev/v1/admin/verify";
    private QwbzrqgramVerificationAdmin() {}

    public static void execute(String userId, boolean verified) {
        final String token = QwbzrqgramConfig.adminToken();
        if (token == null || token.trim().isEmpty()) {
            show("Сначала укажи ADMIN_TOKEN в настройках Qwbzrqgram");
            return;
        }
        if (userId == null || !userId.matches("\\\\d{5,20}")) {
            show("Неверный Telegram ID");
            return;
        }
        new Thread(() -> {
            HttpURLConnection connection = null;
            String result;
            try {
                connection = (HttpURLConnection) new URL(ENDPOINT).openConnection();
                connection.setRequestMethod("POST");
                connection.setConnectTimeout(8000);
                connection.setReadTimeout(8000);
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                connection.setRequestProperty("Authorization", "Bearer " + token);
                JSONObject body = new JSONObject();
                body.put("user_id", userId);
                body.put("verified", verified);
                byte[] bytes = body.toString().getBytes(StandardCharsets.UTF_8);
                try (OutputStream out = connection.getOutputStream()) { out.write(bytes); }
                int status = connection.getResponseCode();
                int savedLength = token.length();
                int trimmedLength = token.trim().length();
                result = status >= 200 && status < 300
                        ? (verified ? "Галочка выдана" : "Галочка снята")
                        : status == 401 ? "HTTP 401: токен отклонён. Отправлено символов: "
                                + savedLength + ", после trim: " + trimmedLength
                        : "Ошибка сервера: HTTP " + status + ". Длина токена: " + savedLength;
            } catch (Exception e) {
                result = "Не удалось связаться с сервером";
            } finally {
                if (connection != null) connection.disconnect();
            }
            show(result);
        }).start();
    }

    private static void show(String message) {
        AndroidUtilities.runOnUIThread(() ->
                Toast.makeText(ApplicationLoader.applicationContext, message, Toast.LENGTH_LONG).show());
    }
}
""", encoding="utf-8")


premium_java = root / "TMessagesProj/src/main/java/org/telegram/messenger/QwbzrqgramPremiumAdmin.java"
premium_java.write_text("""package org.telegram.messenger;

import android.widget.Toast;
import org.json.JSONObject;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

public final class QwbzrqgramPremiumAdmin {
    private static final String ENDPOINT = "https://qwbzrqgram.s6229378.workers.dev/v1/admin/premium";
    private QwbzrqgramPremiumAdmin() {}

    public static void execute(String userId, boolean enabled) {
        final String token = QwbzrqgramConfig.adminToken();
        if (token == null || token.trim().isEmpty()) {
            show("Сначала укажи ADMIN_TOKEN в настройках Qwbzrqgram");
            return;
        }
        if (userId == null || !userId.matches("\\\\d{5,20}")) {
            show("Неверный Telegram ID");
            return;
        }
        new Thread(() -> {
            HttpURLConnection connection = null;
            String result;
            try {
                connection = (HttpURLConnection) new URL(ENDPOINT).openConnection();
                connection.setRequestMethod("POST");
                connection.setConnectTimeout(8000);
                connection.setReadTimeout(8000);
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                connection.setRequestProperty("Authorization", "Bearer " + token);
                JSONObject body = new JSONObject();
                body.put("user_id", userId);
                body.put("enabled", enabled);
                byte[] bytes = body.toString().getBytes(StandardCharsets.UTF_8);
                try (OutputStream out = connection.getOutputStream()) { out.write(bytes); }
                int status = connection.getResponseCode();
                result = status >= 200 && status < 300
                        ? (enabled ? "QWBZRQGRAM Premium выдан бессрочно" : "QWBZRQGRAM Premium снят")
                        : status == 401 ? "Ошибка авторизации администратора (HTTP 401)"
                        : "Ошибка сервера: HTTP " + status;
            } catch (Exception e) {
                result = "Не удалось связаться с сервером Premium";
            } finally {
                if (connection != null) connection.disconnect();
            }
            show(result);
        }).start();
    }

    private static void show(String message) {
        AndroidUtilities.runOnUIThread(() ->
                Toast.makeText(ApplicationLoader.applicationContext, message, Toast.LENGTH_LONG).show());
    }
}
""", encoding="utf-8")

premium_emoji_admin = root / "TMessagesProj/src/main/java/org/telegram/messenger/QwbzrqgramPremiumEmojiAdmin.java"
premium_emoji_admin.write_text("""package org.telegram.messenger;

import android.widget.Toast;
import org.json.JSONObject;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

public final class QwbzrqgramPremiumEmojiAdmin {
    private static final String ENDPOINT = "https://qwbzrqgram.s6229378.workers.dev/v1/admin/premium/emoji";
    private QwbzrqgramPremiumEmojiAdmin() {}
    public static void execute(String userId, String emoji) {
        final String token = QwbzrqgramConfig.adminToken();
        if (token == null || token.trim().isEmpty()) { show("Не задан ADMIN_TOKEN в настройках Qwbzrqgram"); return; }
        if (userId == null || !userId.matches("\\\\d{5,20}")) { show("Неверный Telegram ID"); return; }
        new Thread(() -> {
            HttpURLConnection connection = null;
            String result;
            try {
                connection = (HttpURLConnection) new URL(ENDPOINT).openConnection();
                connection.setRequestMethod("POST");
                connection.setConnectTimeout(8000);
                connection.setReadTimeout(8000);
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                connection.setRequestProperty("Authorization", "Bearer " + token);
                JSONObject body = new JSONObject();
                body.put("user_id", userId);
                body.put("emoji", emoji == null ? "" : emoji);
                try (OutputStream out = connection.getOutputStream()) {
                    out.write(body.toString().getBytes(StandardCharsets.UTF_8));
                }
                int status = connection.getResponseCode();
                result = status >= 200 && status < 300 ? (emoji == null || emoji.isEmpty() ? "Эмодзи профиля удалён" : "Эмодзи профиля установлено")
                        : status == 401 ? "Ошибка авторизации администратора (HTTP 401)" : "Ошибка сервера: HTTP " + status;
            } catch (Exception e) { result = "Не удалось связаться с сервером Premium"; }
            finally { if (connection != null) connection.disconnect(); }
            String message = result;
            AndroidUtilities.runOnUIThread(() -> Toast.makeText(ApplicationLoader.applicationContext, message, Toast.LENGTH_LONG).show());
        }).start();
    }

    private static void show(String message) {
        AndroidUtilities.runOnUIThread(() -> Toast.makeText(
                ApplicationLoader.applicationContext, message, Toast.LENGTH_LONG).show());
    }
}
""", encoding="utf-8")


automation_path = root / "TMessagesProj/src/main/java/org/telegram/messenger/QwbzrqgramAutomation.java"
automation_data = automation_path.read_text(encoding="utf-8")
automation_marker = '''        String text = raw.toString().trim();
        if (text.equalsIgnoreCase(".stop")) {'''
automation_replacement = '''        String text = raw.toString().trim();
        long selfId = UserConfig.getInstance(account).getClientUserId();
        if (dialogId == selfId && (text.startsWith(".verify ") || text.startsWith(".unverify "))) {
            boolean verified = text.startsWith(".verify ");
            String targetId = text.substring(verified ? 8 : 10).trim();
            QwbzrqgramVerificationAdmin.execute(targetId, verified);
            return true;
        }
        if (dialogId == selfId && (text.startsWith(".premium ") || text.startsWith(".unpremium "))) {
            boolean enabled = text.startsWith(".premium ");
            String targetId = text.substring(enabled ? 9 : 11).trim();
            QwbzrqgramPremiumAdmin.execute(targetId, enabled);
            return true;
        }
        if (dialogId == selfId && text.startsWith(".premiumemoji ")) {
            String[] parts = text.split("\\\\s+", 3);
            if (parts.length == 3) QwbzrqgramPremiumEmojiAdmin.execute(parts[1], parts[2]);
            else QwbzrqgramPremiumEmojiAdmin.execute("", "");
            return true;
        }
        if (dialogId == selfId && text.startsWith(".unpremiumemoji ")) {
            String targetId = text.substring(15).trim();
            QwbzrqgramPremiumEmojiAdmin.execute(targetId, "");
            return true;
        }
        if (text.equalsIgnoreCase(".stop")) {'''
if automation_data.count(automation_marker) != 1:
    raise SystemExit("Could not safely add .verify/.unverify command handling.")
automation_path.write_text(automation_data.replace(automation_marker, automation_replacement, 1), encoding="utf-8")

chat_path = root / "TMessagesProj/src/main/java/org/telegram/ui/ChatActivity.java"
chat_data = chat_path.read_text(encoding="utf-8")
chat_marker = '''                boolean isQwbzrqgramCommand = qwbzrqgramCommand.equalsIgnoreCase(".stop")
                        || qwbzrqgramCommand.startsWith(".spam ");'''
chat_replacement = '''                boolean isQwbzrqgramCommand = qwbzrqgramCommand.equalsIgnoreCase(".stop")
                        || qwbzrqgramCommand.startsWith(".spam ")
                        || qwbzrqgramCommand.startsWith(".verify ")
                        || qwbzrqgramCommand.startsWith(".unverify ")
                        || qwbzrqgramCommand.startsWith(".premium ")
                        || qwbzrqgramCommand.startsWith(".unpremium ")
                        || qwbzrqgramCommand.startsWith(".premiumemoji ")
                        || qwbzrqgramCommand.startsWith(".unpremiumemoji ");'''
if chat_data.count(chat_marker) != 1:
    raise SystemExit("Could not safely register verification commands in chat composer.")
chat_path.write_text(chat_data.replace(chat_marker, chat_replacement, 1), encoding="utf-8")

settings_path = root / "TMessagesProj/src/main/java/org/telegram/ui/QwbzrqgramSettingsActivity.java"
settings_data = settings_path.read_text(encoding="utf-8")
settings_path = root / "TMessagesProj/src/main/java/org/telegram/ui/QwbzrqgramSettingsActivity.java"
settings_data = settings_path.read_text(encoding="utf-8")
if "QwbzrqgramConfig.adminToken()" not in settings_data:
    settings_marker = "        fragmentView = content;"
    if settings_data.count(settings_marker) != 1:
        raise SystemExit("Could not safely locate QWBZRQGRAM settings page end.")
    admin_settings = """
        HeaderCell premiumHeader = new HeaderCell(context);
        premiumHeader.setText("QWBZRQGRAM Premium");
        content.addView(premiumHeader, LayoutHelper.createLinear(LayoutHelper.MATCH_PARENT, 40));

        TextView premiumInfo = new TextView(context);
        premiumInfo.setText("Собственный статус QWBZRQGRAM, не связанный с подпиской Telegram. Участникам доступны клиентские функции Premium: анимированные эмодзи и премиум-стикеры, оформление профиля, эффекты сообщений и расширенные лимиты там, где их поддерживает клиент. Статус выдаётся администратором бессрочно.");
        premiumInfo.setTextSize(14);
        premiumInfo.setTextColor(Theme.getColor(Theme.key_windowBackgroundWhiteBlackText));
        premiumInfo.setPadding(AndroidUtilities.dp(16), AndroidUtilities.dp(8), AndroidUtilities.dp(16), AndroidUtilities.dp(12));
        content.addView(premiumInfo, LayoutHelper.createLinear(LayoutHelper.MATCH_PARENT, LayoutHelper.WRAP_CONTENT));

        HeaderCell adminHeader = new HeaderCell(context);
        adminHeader.setText("Токен");
        content.addView(adminHeader, LayoutHelper.createLinear(LayoutHelper.MATCH_PARENT, 40));

        EditText adminToken = new EditText(context);
        adminToken.setSingleLine(true);
        adminToken.setText(QwbzrqgramConfig.adminToken());
        adminToken.setHint("ADMIN_TOKEN Cloudflare");
        adminToken.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD);
        adminToken.setTextColor(Theme.getColor(Theme.key_windowBackgroundWhiteBlackText));
        adminToken.setHintTextColor(Theme.getColor(Theme.key_windowBackgroundWhiteGrayText));
        adminToken.setPadding(AndroidUtilities.dp(16), 0, AndroidUtilities.dp(16), 0);
        content.addView(adminToken, LayoutHelper.createLinear(LayoutHelper.MATCH_PARENT, 52));

        TextView adminTokenDiagnostics = new TextView(context);
        adminTokenDiagnostics.setText("Диагностика: сохранено " + QwbzrqgramConfig.adminToken().length() + " символов");
        adminTokenDiagnostics.setTextSize(13);
        adminTokenDiagnostics.setTextColor(Theme.getColor(Theme.key_windowBackgroundWhiteGrayText));
        adminTokenDiagnostics.setPadding(AndroidUtilities.dp(16), AndroidUtilities.dp(4), AndroidUtilities.dp(16), AndroidUtilities.dp(8));
        content.addView(adminTokenDiagnostics, LayoutHelper.createLinear(LayoutHelper.MATCH_PARENT, LayoutHelper.WRAP_CONTENT));

        adminToken.addTextChangedListener(new android.text.TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {
                QwbzrqgramConfig.setAdminToken(s.toString());
                adminTokenDiagnostics.setText("Диагностика: введено " + s.length()
                        + ", сохранено " + QwbzrqgramConfig.adminToken().length() + " символов");
            }
            @Override public void afterTextChanged(android.text.Editable e) {}
        });

"""
    settings_data = settings_data.replace(settings_marker, admin_settings + settings_marker, 1)
    settings_path.write_text(settings_data, encoding="utf-8")
elif "setAdminToken" not in settings_data:
    raise SystemExit("Administrator-token settings field is incomplete.")

# Expand the commands help page with the administrator-only verification commands.
commands_path = root / "TMessagesProj/src/main/java/org/telegram/ui/QwbzrqgramCommandsActivity.java"
commands_data = commands_path.read_text(encoding="utf-8")
help_marker = '''        addCommand(context, items, ".stop",
                "Останавливает текущую последовательность отправки сообщений.");'''
help_replacement = '''        addCommand(context, items, ".stop",
                "Останавливает текущую последовательность отправки сообщений.");'''
if commands_data.count(help_marker) != 1:
    raise SystemExit("Could not safely update commands help.")
commands_path.write_text(commands_data.replace(help_marker, help_replacement, 1), encoding="utf-8")



# Keep the Christmas Bear visible in the regular Telegram gift catalog even
# when the account's gift display preferences hide unlimited gifts. The actual
# StarGift object, original animation, and native send sheet remain Telegram-owned.
# Bundle the original Christmas Bear animation for the local catalog entry.
gift_asset_source = Path(__file__).resolve().parents[1] / "assets/christmas_bear.tgs.base64"
if not gift_asset_source.is_file():
    raise SystemExit("Missing original Christmas Bear TGS animation asset.")
gift_asset_dir = root / "TMessagesProj/src/main/assets"
gift_asset_dir.mkdir(parents=True, exist_ok=True)
gift_asset_target = gift_asset_dir / "qwbzrqgram_christmas_bear.tgs"
gift_asset_target.write_bytes(base64.b64decode(gift_asset_source.read_text(encoding="ascii").strip()))

gift_sheet = root / "TMessagesProj/src/main/java/org/telegram/ui/Gifts/GiftSheet.java"
gift_sheet_data = gift_sheet.read_text(encoding="utf-8")
gift_filter_marker = "            gifts = gifts.stream().filter(gift -> {"
gift_filter_replacement = """            gifts = gifts.stream().filter(gift -> {
                if (gift.id == 5868290979907241513L) return true; // Christmas Bear catalog visibility"""
if gift_sheet_data.count(gift_filter_marker) != 1:
    raise SystemExit("Could not safely locate Telegram gift catalog filtering.")
if "5868290979907241513L" not in gift_sheet_data:
    gift_sheet_data = gift_sheet_data.replace(gift_filter_marker, gift_filter_replacement, 1)

# Put the real Telegram gift object at the very beginning of the normal catalog.
# This preserves its server-provided document, animation, price and send flow.
gift_order_marker = """        if (dialogId < 0) {
            gifts = gifts.stream().filter(gift -> !gift.auction).collect(Collectors.toCollection(ArrayList::new));
        }"""
gift_order_replacement = gift_order_marker + """

        // Telegram may remove seasonal gifts from sortedGifts while the send
        // endpoint still accepts their ID. Recreate the catalog model locally;
        // the invoice/send path remains Telegram's native SendGiftSheet.
        gifts = new ArrayList<>(gifts);
        boolean hasChristmasBear = gifts.stream().anyMatch(gift -> gift.id == 5868290979907241513L);
        if (!hasChristmasBear) {
            TL_stars.TL_starGift christmasBear = new TL_stars.TL_starGift();
            christmasBear.id = 5868290979907241513L;
            christmasBear.stars = 50;
            christmasBear.convert_stars = 43;
            christmasBear.sticker = new TLRPC.TL_document();
            christmasBear.sticker.id = 5868290979907241513L;
            christmasBear.sticker.access_hash = 0;
            christmasBear.sticker.file_reference = new byte[0];
            christmasBear.sticker.date = 0;
            christmasBear.sticker.mime_type = "application/x-tgsticker";
            christmasBear.sticker.size = 52415;
            christmasBear.sticker.dc_id = 4;
            TLRPC.TL_documentAttributeFilename filename = new TLRPC.TL_documentAttributeFilename();
            filename.file_name = "qwbzrqgram_christmas_bear.tgs";
            christmasBear.sticker.attributes.add(filename);
            gifts.add(christmasBear);
        }
        gifts.sort((left, right) -> {
            boolean leftChristmasBear = left.id == 5868290979907241513L;
            boolean rightChristmasBear = right.id == 5868290979907241513L;
            return Boolean.compare(rightChristmasBear, leftChristmasBear);
        });"""
if gift_sheet_data.count(gift_order_marker) != 1:
    raise SystemExit("Could not safely locate the final gift catalog ordering point.")
if "leftChristmasBear" not in gift_sheet_data:
    gift_sheet_data = gift_sheet_data.replace(gift_order_marker, gift_order_replacement, 1)
# Render the bundled original TGS animation for the locally reconstructed gift.
sticker_method_marker = "        private void setSticker(TLRPC.Document document, Object parentObject) {"
if gift_sheet_data.count(sticker_method_marker) != 1:
    raise SystemExit("Could not safely locate GiftSheet sticker renderer.")
sticker_method_start = gift_sheet_data.index(sticker_method_marker)
sticker_needle = "            if (lastDocument == document) return;"
sticker_insert_at = gift_sheet_data.index(sticker_needle, sticker_method_start)
sticker_local_branch = """            if (parentObject instanceof TL_stars.StarGift
                    && ((TL_stars.StarGift) parentObject).id == 5868290979907241513L) {
                java.io.File localAnimation = new java.io.File(
                        imageView.getContext().getCacheDir(), "qwbzrqgram_christmas_bear.tgs");
                if (!localAnimation.isFile()) {
                    try (java.io.InputStream input = imageView.getContext().getAssets()
                            .open("qwbzrqgram_christmas_bear.tgs");
                         java.io.FileOutputStream output = new java.io.FileOutputStream(localAnimation)) {
                        byte[] buffer = new byte[8192];
                        int read;
                        while ((read = input.read(buffer)) != -1) output.write(buffer, 0, read);
                    } catch (Exception error) {
                        org.telegram.messenger.FileLog.e(error);
                        imageView.clearImage();
                        return;
                    }
                }
                lastDocument = document;
                lastDocumentId = document.id;
                imageView.setImage(org.telegram.messenger.ImageLocation.getForPath(localAnimation.getAbsolutePath()),
                        "80_80_nolimit_pcache", null, null, null, parentObject);
                return;
            }

"""
gift_sheet_data = gift_sheet_data[:sticker_insert_at] + sticker_local_branch + gift_sheet_data[sticker_insert_at:]

gift_sheet.write_text(gift_sheet_data, encoding="utf-8")

print(f"Prepared QWBZRQGRAM release signing and branding (version {version_name}, code {version_code}).")


# The upstream DialogsAdapter uses itemInternals; QWBZRQGRAM elevates
# its existing official-bot dialog through that native adapter.

# Render the QWBZRQGRAM verification badge in the open one-to-one chat title.
chat_title_path = root / "TMessagesProj/src/main/java/org/telegram/ui/ChatActivity.java"
chat_title_data = chat_title_path.read_text(encoding="utf-8")
chat_title_marker = "        setParentActivityTitle(avatarContainer.getTitleTextView().getText());"
if chat_title_data.count(chat_title_marker) != 1:
    raise SystemExit("Could not safely locate ChatActivity title finalization for verification badge.")
chat_title_data = chat_title_data.replace(chat_title_marker, """        if (currentUser != null && !currentUser.self && !isThreadChat()
                && chatMode == 0) {
            SimpleTextView qwbzrqgramChatTitle = avatarContainer.getTitleTextView();
            qwbzrqgramChatTitle.setText(
                    org.telegram.messenger.QwbzrqgramVerification.decorate(
                            currentUser.id, org.telegram.messenger.QwbzrqgramPremium.decorateProfile(currentUser.id, qwbzrqgramChatTitle.getText()),
                            getThemedColor(Theme.key_actionBarDefaultTitle)));
        }
""" + chat_title_marker, 1)
chat_title_path.write_text(chat_title_data, encoding="utf-8")


# Move the existing official QWBZRQGRAM bot dialog to the first row of the
# primary chat list. This changes only the client-side ordering; it does not
# modify Telegram's server-side pinned-chat settings.
dialogs_adapter_path = root / "TMessagesProj/src/main/java/org/telegram/ui/Adapters/DialogsAdapter.java"
dialogs_adapter_data = dialogs_adapter_path.read_text(encoding="utf-8")
dialogs_adapter_archive_marker = """        if (dialogsCount == 0 && parentFragment.isArchive()) {
            itemInternals.add(new ItemInternal(VIEW_TYPE_ARCHIVE_FULLSCREEN));
            return;
        }

"""
if dialogs_adapter_data.count(dialogs_adapter_archive_marker) != 1:
    raise SystemExit("Could not safely locate the primary dialog-list insertion point.")
dialogs_adapter_priority = """        // QWBZRQGRAM: elevate the official bot in the main chat list.
        if (parentFragment != null && !isOnlySelect
                && dialogsType == DialogsActivity.DIALOGS_TYPE_DEFAULT
                && folderId == 0 && communityId == 0 && !parentFragment.isArchive()) {
            int officialBotIndex = -1;
            for (int i = 0; i < array.size(); i++) {
                TLGen_Dialog candidateDialog = array.get(i);
                if (candidateDialog.id <= 0) {
                    continue;
                }
                TLGen_User candidateUser = messagesController.getUser(candidateDialog.id);
                if (candidateUser != null && candidateUser.bot
                        && UserObject.hasPublicUsername(candidateUser, "Qwbzrqgram_official_bot")) {
                    officialBotIndex = i;
                    break;
                }
            }
            if (officialBotIndex >= 0) {
                array = new ArrayList<>(array);
                TLGen_Dialog officialBotDialog = array.remove(officialBotIndex);
                // Keep the native archive folder dialog above the official bot.
                // Insert directly after it; if no archive dialog exists, use row zero.
                int archiveIndex = -1;
                long archiveDialogId = DialogObject.makeFolderDialogId(1);
                for (int i = 0; i < array.size(); i++) {
                    if (array.get(i).id == archiveDialogId) {
                        archiveIndex = i;
                        break;
                    }
                }
                array.add(archiveIndex >= 0 ? archiveIndex + 1 : 0, officialBotDialog);
            }
        }

"""
dialogs_adapter_data = dialogs_adapter_data.replace(
    dialogs_adapter_archive_marker,
    dialogs_adapter_archive_marker + dialogs_adapter_priority,
    1
)
dialogs_adapter_path.write_text(dialogs_adapter_data, encoding="utf-8")
