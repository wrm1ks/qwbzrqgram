# QWBZRQGRAM

Unofficial Android messaging client project based on the open-source Telegram for Android codebase.

## Project goals

- A distinct app name, icon, and visual identity.
- Privacy settings surfaced clearly in one place.
- Local app lock and notification-content privacy.
- Transparent controls that explain which privacy protections are enforced by Telegram servers and which are local to the device.

## Ghost Mode scope

Ghost Mode will provide a clear dashboard for supported privacy settings, including last-seen/online visibility where available, plus local protections such as hiding message previews in notifications and app locking.

The client will not claim to hide read, voice-message, or video-message view events unless the Telegram protocol and server explicitly support that behavior. It will not falsify protocol events or bypass server-side access controls.

## Upstream and licensing

The upstream Telegram Android source is published under GPL-2.0. Any derivative distribution must comply with the applicable license, including publishing the corresponding source code and preserving required notices. This project is unofficial and is not endorsed by Telegram. It will use its own app identity and must not imply official affiliation.

Upstream: https://github.com/TelegramMessenger/Telegram-Android

## Development status

- [x] Repository initialized
- [ ] Review upstream build requirements and license notices
- [ ] Configure a unique Telegram API ID and app credentials
- [ ] Add QWBZRQGRAM branding
- [ ] Implement the privacy dashboard and local privacy controls
- [ ] Add reproducible CI builds
