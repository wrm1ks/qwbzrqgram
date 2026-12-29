# Qwbzrqgram verification API

Cloudflare Worker for the shared Qwbzrqgram verification list.

## Deploy from GitHub

The Worker source is in this directory. Connect the Cloudflare Worker to this repository so pushes to the selected branch deploy automatically.

1. In Cloudflare, create a KV namespace named `QWBZRQGRAM_VERIFIED_USERS`.
2. Open the namespace details and copy its **Namespace ID**.
3. Edit `verification-api/wrangler.toml` in this repository. Replace `REPLACE_WITH_KV_NAMESPACE_ID` with the real Namespace ID, then commit the change.
4. In Cloudflare, open **Workers & Pages → Create application → Workers → Import a repository**.
5. Connect GitHub and select `wrm1ks/qwbzrqgram`.
6. Set the Worker name to `qwbzrqgram-verification`, production branch to `main`, and the root directory to `verification-api`.
7. Set the deploy command to `npx wrangler deploy`. No build command is required.
8. Complete the setup and deploy.
9. In the Worker settings, add a secret named `ADMIN_TOKEN` with a long random value. Keep it private; never commit it or put it in the Android app.

If Cloudflare asks to install its GitHub app, grant access only to the `qwbzrqgram` repository.

## API

- `GET /v1/verified` — public list, response: `{"ids":["123456789"]}`.
- `POST /v1/admin/verify` — protected write endpoint. Send header `Authorization: Bearer YOUR_ADMIN_TOKEN` and JSON body:
  - Add: `{"user_id":"123456789","verified":true}`
  - Remove: `{"user_id":"123456789","verified":false}`

The admin token must only be used from a trusted admin environment. Never embed it in Qwbzrqgram APK: APK contents can be inspected. The read endpoint is public, so the verified numeric IDs can be retrieved by anyone who knows the URL.

## Current scope

This is the backend foundation only. The Android client still needs to fetch this endpoint and display the badge in chat rows and profiles. Admin Telegram commands should not be enabled until there is a secure way to authenticate the administrator without shipping the secret in the app.
