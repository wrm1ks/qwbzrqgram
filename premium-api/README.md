# QWBZRQGRAM Premium API

Dedicated Cloudflare Worker for QWBZRQGRAM Premium membership and profile emoji data.

## Deploy

1. In Cloudflare Workers & Pages, create a Worker named `qwbzrqgram-premium-api`.
2. Deploy `worker.js` from this folder, or use Wrangler with `wrangler.toml`.
3. Configure the Worker secret `ADMIN_TOKEN` in the Worker's production secrets. Use the same administrator token currently used by QWBZRQGRAM's admin commands.
4. Confirm the KV binding named `PREMIUM_DATA` points to namespace `a92516d340f54db5aa3c94565d9b7e6b`.
5. Open `/v1/diagnostics`. It should report `admin_token_configured: true` and `kv_available: true`.

The Worker URL is assigned by Cloudflare after deployment. Update the Android API endpoint to that exact URL before making a release that depends on this Worker.

## Routes

- `GET /v1/premium` — public Premium IDs and profile emoji map.
- `POST /v1/admin/premium` — admin-only grant/revoke. Body: `{"user_id":"123456789","enabled":true}`.
- `POST /v1/admin/premium/emoji` — admin-only profile emoji set/clear. Body: `{"user_id":"123456789","emoji":"🌟"}`; send an empty emoji to clear.
- `GET /v1/diagnostics` — reports configuration state without exposing secret values.

Revoking Premium also clears the user's profile emoji. The Worker never returns the admin token.
