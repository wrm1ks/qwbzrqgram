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

    if (request.method === "GET" && url.pathname === "/v1/verified") {
      const ids = await env.VERIFIED_USERS.get(KEY, "json") || [];
      return json({ ids, updated_at: new Date().toISOString() });
    }

    if (request.method === "POST" && url.pathname === "/v1/admin/verify") {
      const auth = request.headers.get("authorization") || "";
      if (!env.ADMIN_TOKEN || auth !== `Bearer ${env.ADMIN_TOKEN}`) {
        return json({ error: "unauthorized" }, 401);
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
