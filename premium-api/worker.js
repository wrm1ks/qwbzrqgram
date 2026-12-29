const PREMIUM_KEY = "premium_users_v1";
const PROFILE_EMOJI_KEY = "premium_profile_emojis_v1";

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
  return /^\\d{5,20}$/.test(id) ? id : null;
}

function authorized(request, env) {
  const expected = String(env.ADMIN_TOKEN || "").trim();
  const header = request.headers.get("authorization") || "";
  const supplied = header.startsWith("Bearer ") ? header.slice(7).trim() : "";
  return expected.length > 0 && supplied.length > 0 && supplied === expected;
}

async function readIds(env) {
  const value = await env.PREMIUM_DATA.get(PREMIUM_KEY, "json");
  return Array.isArray(value) ? value : [];
}

async function readProfileEmojis(env) {
  const value = await env.PREMIUM_DATA.get(PROFILE_EMOJI_KEY, "json");
  return value && typeof value === "object" && !Array.isArray(value) ? value : {};
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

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

    if (request.method === "GET" && url.pathname === "/v1/premium") {
      try {
        const [ids, profile_emojis] = await Promise.all([
          readIds(env),
          readProfileEmojis(env)
        ]);
        return json({ ids, profile_emojis, updated_at: new Date().toISOString() });
      } catch {
        return json({ error: "storage_unavailable" }, 503);
      }
    }

    if (request.method === "GET" && url.pathname === "/v1/diagnostics") {
      let kvAvailable = false;
      try {
        await env.PREMIUM_DATA.get(PREMIUM_KEY);
        kvAvailable = true;
      } catch {}
      return json({
        admin_token_configured: Boolean(String(env.ADMIN_TOKEN || "").trim()),
        kv_available: kvAvailable
      });
    }

    if (request.method === "POST" && url.pathname === "/v1/admin/premium") {
      if (!String(env.ADMIN_TOKEN || "").trim()) return json({ error: "admin_token_not_configured" }, 500);
      if (!authorized(request, env)) return json({ error: "authorization_mismatch" }, 401);

      let body;
      try { body = await request.json(); } catch { return json({ error: "invalid_json" }, 400); }
      const id = validId(body.user_id);
      if (!id || typeof body.enabled !== "boolean") {
        return json({ error: "expected_user_id_and_boolean_enabled" }, 400);
      }

      try {
        const ids = new Set(await readIds(env));
        if (body.enabled) ids.add(id); else ids.delete(id);
        const sorted = [...ids].sort((a, b) => a.localeCompare(b));
        await env.PREMIUM_DATA.put(PREMIUM_KEY, JSON.stringify(sorted));

        if (!body.enabled) {
          const emojis = await readProfileEmojis(env);
          if (Object.prototype.hasOwnProperty.call(emojis, id)) {
            delete emojis[id];
            await env.PREMIUM_DATA.put(PROFILE_EMOJI_KEY, JSON.stringify(emojis));
          }
        }
        return json({ ok: true, premium: ids.has(id), count: sorted.length });
      } catch {
        return json({ error: "storage_unavailable" }, 503);
      }
    }

    if (request.method === "POST" && url.pathname === "/v1/admin/premium/emoji") {
      if (!String(env.ADMIN_TOKEN || "").trim()) return json({ error: "admin_token_not_configured" }, 500);
      if (!authorized(request, env)) return json({ error: "authorization_mismatch" }, 401);

      let body;
      try { body = await request.json(); } catch { return json({ error: "invalid_json" }, 400); }
      const id = validId(body.user_id);
      const emoji = typeof body.emoji === "string" ? body.emoji.trim() : "";
      if (!id || emoji.length > 16 || /[\\u0000-\\u001f]/u.test(emoji)) {
        return json({ error: "expected_user_id_and_single_emoji_or_empty" }, 400);
      }

      try {
        const ids = await readIds(env);
        if (emoji && !ids.includes(id)) return json({ error: "user_is_not_qwbzrqgram_premium" }, 403);
        const values = await readProfileEmojis(env);
        if (emoji) values[id] = emoji; else delete values[id];
        await env.PREMIUM_DATA.put(PROFILE_EMOJI_KEY, JSON.stringify(values));
        return json({ ok: true, user_id: id, emoji });
      } catch {
        return json({ error: "storage_unavailable" }, 503);
      }
    }

    return json({ error: "not_found" }, 404);
  }
};
