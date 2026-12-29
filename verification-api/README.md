# Qwbzrqgram verification API

This Worker exposes a public read-only list of verified Telegram numeric user IDs and a protected admin endpoint.

## Cloudflare setup

1. In Cloudflare, open **Workers & Pages** and create a Worker named `qwbzrqgram-verification`.
2. Create a KV namespace, for example `QWBZRQGRAM_VERIFIED_USERS`.
3. Open the Worker **Settings → Bindings**, add a **KV namespace** binding:
   - Variable name: `VERIFIED_USERS`
   - KV namespace: `QWBZRQGRAM_VERIFIED_USERS`
4. In **Settings → Variables and Secrets**, add a secret named `ADMIN_TOKEN`. Generate a long random value and keep it private. Do not put it in the Android app or public repository.
5. Paste the contents of `worker.js` into the Worker editor and deploy.

## API

- `GET /v1/verified` — public list, response: `{"ids":["123456789"]}`.
- `POST /v1/admin/verify` — protected write endpoint. Send header `Authorization: Bearer YOUR_ADMIN_TOKEN` and JSON body:
  - Add: `{"user_id":"123456789","verified":true}`
  - Remove: `{"user_id":"123456789","verified":false}`

The admin token must only be used from a trusted admin environment. Never embed it in Qwbzrqgram APK: APK contents can be inspected. The read endpoint is public, so the verified numeric IDs can be retrieved by anyone who knows the URL.

## Important

This is the backend foundation only. The Android client still needs to fetch this endpoint and display the badge in chat rows and profiles. Admin Telegram commands should not be enabled until there is a secure way to authenticate the administrator without shipping the secret in the app.
