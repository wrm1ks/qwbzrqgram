const KEY = "verified_users_v1";

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "access-control-allow-origin": "*",
      "access-control-allow-methods": "GET, POST, OPTIONS",
      "access-control-allow-headers": "content-type, authorization",
      "cache-control": "no-store"
    }
  });
}

function validId(value) {
  const id = String(value ?? "").trim();
  return /^\d{5,20}$/.test(id) ? id : null;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "POST" && url.pathname === "/telegram/webhook") {
      const expectedSecret = String(env.TELEGRAM_WEBHOOK_SECRET || "").trim();
      const suppliedSecret = request.headers.get("x-telegram-bot-api-secret-token") || "";
      if (!expectedSecret || suppliedSecret !== expectedSecret) {
        return json({ error: "unauthorized" }, 401);
      }
      let update;
      try { update = await request.json(); } catch { return json({ error: "invalid_json" }, 400); }
      try {
        await handleTelegramUpdate(update, env);
        return json({ ok: true });
      } catch {
        return json({ error: "telegram_processing_failed" }, 502);
      }
    }

    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          "access-control-allow-origin": "*",
          "access-control-allow-methods": "GET, POST, OPTIONS",
          "access-control-allow-headers": "content-type, authorization"
        }
      });
    }

    if (request.method === "GET" && url.pathname === "/v1/diagnostics") {
      let kvAvailable = false;
      try {
        await env.VERIFIED_USERS.get(KEY);
        kvAvailable = true;
      } catch {}
      const token = String(env.ADMIN_TOKEN || "").trim();
      return json({
        admin_token_visible: token.length > 0,
        admin_token_length: token.length,
        kv_available: kvAvailable
      });
    }

    if (request.method === "GET" && url.pathname === "/v1/verified") {
      const ids = await env.VERIFIED_USERS.get(KEY, "json") || [];
      return json({ ids, updated_at: new Date().toISOString() });
    }


    if (request.method === "GET" && url.pathname === "/v1/premium") {
      const ids = await env.VERIFIED_USERS.get("premium_users_v1", "json") || [];
      const profileEmojis = await env.VERIFIED_USERS.get("premium_profile_emojis_v1", "json") || {};
      return json({ ids, profile_emojis: profileEmojis, updated_at: new Date().toISOString() });
    }

    if (request.method === "POST" && url.pathname === "/v1/admin/premium/emoji") {
      const auth = request.headers.get("authorization") || "";
      const configuredToken = String(env.ADMIN_TOKEN || "").trim();
      const suppliedToken = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
      if (!configuredToken) return json({ error: "admin_token_not_configured" }, 500);
      if (!suppliedToken || suppliedToken !== configuredToken) return json({ error: "authorization_mismatch" }, 401);
      let body;
      try { body = await request.json(); } catch { return json({ error: "invalid_json" }, 400); }
      const id = validId(body.user_id);
      const emoji = typeof body.emoji === "string" ? body.emoji.trim() : "";
      if (!id || (emoji && (emoji.length > 16 || /[\\u0000-\\u001f]/u.test(emoji)))) {
        return json({ error: "expected user_id and a single short emoji (or empty to clear)" }, 400);
      }
      const premiumIds = await env.VERIFIED_USERS.get("premium_users_v1", "json") || [];
      if (emoji && !premiumIds.includes(id)) return json({ error: "user_is_not_qwbzrqgram_premium" }, 403);
      const key = "premium_profile_emojis_v1";
      const values = await env.VERIFIED_USERS.get(key, "json") || {};
      if (emoji) values[id] = emoji; else delete values[id];
      await env.VERIFIED_USERS.put(key, JSON.stringify(values));
      return json({ ok: true, user_id: id, emoji });
    }

    if (request.method === "POST" && url.pathname === "/v1/admin/premium") {
      const auth = request.headers.get("authorization") || "";
      const configuredToken = String(env.ADMIN_TOKEN || "").trim();
      const suppliedToken = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
      if (!configuredToken) return json({ error: "admin_token_not_configured" }, 500);
      if (!suppliedToken || suppliedToken !== configuredToken) {
        return json({ error: "authorization_mismatch" }, 401);
      }
      let body;
      try { body = await request.json(); } catch { return json({ error: "invalid_json" }, 400); }
      const id = validId(body.user_id);
      if (!id || typeof body.enabled !== "boolean") {
        return json({ error: "expected user_id and boolean enabled" }, 400);
      }
      const key = "premium_users_v1";
      const ids = new Set((await env.VERIFIED_USERS.get(key, "json")) || []);
      if (body.enabled) ids.add(id); else ids.delete(id);
      const sorted = [...ids].sort((a, b) => a.localeCompare(b));
      await env.VERIFIED_USERS.put(key, JSON.stringify(sorted));
      return json({ ok: true, premium: ids.has(id), count: sorted.length });
    }

    if (request.method === "POST" && url.pathname === "/v1/admin/verify") {
      const auth = request.headers.get("authorization") || "";
      const configuredToken = String(env.ADMIN_TOKEN || "").trim();
      const suppliedToken = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";

      if (!configuredToken) {
        return json({ error: "admin_token_not_configured" }, 500);
      }
      if (!suppliedToken || suppliedToken !== configuredToken) {
        return json({
          error: "authorization_mismatch",
          authorization_header_present: Boolean(auth),
          bearer_prefix_present: auth.startsWith("Bearer "),
          supplied_token_length: suppliedToken.length,
          configured_token_length: configuredToken.length
        }, 401);
      }

      let body;
      try {
        body = await request.json();
      } catch {
        return json({ error: "invalid_json" }, 400);
      }

      const id = validId(body.user_id);
      if (!id || typeof body.verified !== "boolean") {
        return json({ error: "expected user_id and boolean verified" }, 400);
      }

      const ids = new Set(await env.VERIFIED_USERS.get(KEY, "json") || []);
      if (body.verified) ids.add(id);
      else ids.delete(id);

      const sorted = [...ids].sort((a, b) => a.localeCompare(b));
      await env.VERIFIED_USERS.put(KEY, JSON.stringify(sorted));
      return json({ ok: true, verified: ids.has(id), count: sorted.length });
    }

    return json({ error: "not_found" }, 404);
  }
};
