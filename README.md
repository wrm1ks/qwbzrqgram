# QWBZRQGRAM

Unofficial Android messaging client project based on the open-source Telegram Android codebase.

## Current build setup

- App label: QWBZRQGRAM
- Application ID: `app.qwbzrqgram.client.web`
- Version: `0.1.0`
- Build: GitHub Actions, Android debug APK
- Upstream: https://github.com/TelegramMessenger/Telegram-Android

The application ID is kept aligned with the package registered in the upstream Firebase configuration so the standalone build can complete. The workflow checks out upstream source (including its submodules), applies the project's branding and app credentials, builds the standalone debug variant, removes API credentials from the distributable source tree, and uploads the APK together with the sanitized corresponding source archive. GitHub Actions masks the secret values in logs. The API hash remains present in the APK because the Telegram client needs it at runtime; it cannot be guaranteed secret from APK recipients.

## Required GitHub Actions secrets

In **Settings → Secrets and variables → Actions**, add:

- `TG_API_ID`: your own Telegram API application ID (digits only).
- `TG_API_HASH`: the matching API hash.

Obtain your own credentials from https://my.telegram.org. Do not post them in issues, commits, chat messages, or source files. Never use another app's credentials.

Every push to `main` starts a build automatically. You can also use **Actions → Android APK → Run workflow**.

## Privacy scope

QWBZRQGRAM will expose supported Telegram privacy controls and add local protections where implemented. It will not claim to hide read receipts, voice-message listens, or video-circle views unless the Telegram protocol and server explicitly provide that capability. The client will not forge protocol events or silently bypass server-side controls.

## Licensing and branding

The upstream Telegram Android code is licensed under GPL-2.0. Any distributed derivative must preserve required notices and make the corresponding modified source available under the applicable license. The build artifact therefore includes a source archive. QWBZRQGRAM is an unofficial independent project and is not endorsed by Telegram. It uses its own app label and launcher icon.

See the upstream repository for the complete license and developer requirements:
https://github.com/TelegramMessenger/Telegram-Android
