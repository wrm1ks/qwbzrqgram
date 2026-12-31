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

function decimalId(value, allowZero = false) {
  if (typeof value !== "string" && !Number.isSafeInteger(value)) return null;
  const raw = String(value).trim();
  if (!/^\d{1,19}$/.test(raw)) return null;
  const normalized = raw.replace(/^0+(?=\d)/, "");
  if (!allowZero && normalized === "0") return null;
  return normalized;
}

function isPositiveDecimalId(value) {
  return decimalId(value, false) !== null;
}



async function telegramApi(env, method, payload) {
  const token = String(env.BOT_TOKEN || "").trim();
  if (!token) throw new Error("bot_token_not_configured");
  const response = await fetch("https://api.telegram.org/bot" + token + "/" + method, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload)
  });
  const result = await response.json();
  if (!response.ok || !result.ok) throw new Error("telegram_api_error");
  return result.result;
}

async function notifyTelegramUser(env, userId, message) {
  const chatId = await env.VERIFIED_USERS.get("bot_chat_" + userId);
  if (!chatId) return false;
  try {
    await telegramApi(env, "sendMessage", { chat_id: chatId, text: message });
    return true;
  } catch {
    return false;
  }
}


function randomHex(bytes) {
  const values = new Uint8Array(bytes);
  crypto.getRandomValues(values);
  return Array.from(values, value => value.toString(16).padStart(2, "0")).join("");
}

async function sha256Hex(value) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(String(value)));
  return Array.from(new Uint8Array(digest), value => value.toString(16).padStart(2, "0")).join("");
}

async function handleLinkCallback(callback, env) {
  const data = String(callback.data || "");
  const match = /^link:([a-f0-9]{32})$/.exec(data);
  const fromId = validId(callback.from && callback.from.id);
  if (!match || !fromId) {
    await telegramApi(env, "answerCallbackQuery", { callback_query_id: callback.id, text: "Некорректный запрос.", show_alert: true });
    return;
  }
  const requestId = match[1];
  const key = "profile_link_request_" + requestId;
  const raw = await env.VERIFIED_USERS.get(key);
  if (!raw) {
    await telegramApi(env, "answerCallbackQuery", { callback_query_id: callback.id, text: "Запрос истёк. Откройте приложение и отправьте /link ещё раз.", show_alert: true });
    return;
  }
  let request;
  try { request = JSON.parse(raw); } catch { request = null; }
  if (!request || request.user_id !== fromId) {
    await telegramApi(env, "answerCallbackQuery", { callback_query_id: callback.id, text: "Этот запрос создан другим Telegram-аккаунтом.", show_alert: true });
    return;
  }
  if (request.status !== "pending") {
    await telegramApi(env, "answerCallbackQuery", { callback_query_id: callback.id, text: "Запрос уже обработан.", show_alert: true });
    return;
  }
  const premiumIds = await env.VERIFIED_USERS.get("premium_users_v1", "json") || [];
  if (!premiumIds.includes(fromId)) {
    await telegramApi(env, "answerCallbackQuery", { callback_query_id: callback.id, text: "Для синхронизации нужен Qwbzrqgram Premium.", show_alert: true });
    return;
  }
  const token = randomHex(32);
  await env.VERIFIED_USERS.put("profile_token_" + token, fromId);
  request.status = "approved";
  await env.VERIFIED_USERS.put(key, JSON.stringify(request), { expirationTtl: 600 });
  const settings = await loadProfileSettings(env, fromId);
  await env.VERIFIED_USERS.put("profile_link_result_" + requestId, JSON.stringify({
    token, user_id: fromId, settings: Object.keys(settings).length ? settings : null,
    status_emoji_id: settings.status_emoji_id || null
  }), { expirationTtl: 600 });
  await telegramApi(env, "answerCallbackQuery", { callback_query_id: callback.id, text: "Привязка подтверждена!" });
  if (callback.message) {
    await telegramApi(env, "editMessageText", {
      chat_id: callback.message.chat.id, message_id: callback.message.message_id,
      text: "✅ Привязка Qwbzrqgram подтверждена. Приложение подключится автоматически."
    });
  }
}

async function loadProfileSettings(env, userId) {
  const legacy = await env.VERIFIED_USERS.get("premium_profile_settings_v1", "json") || {};
  const settings = await env.VERIFIED_USERS.get("premium_profile_settings_user_" + userId, "json") || legacy[userId] || {};
  const fields = ["status_emoji_id", "name_color", "name_emoji_id", "name_collectible_id", "name_collectible", "profile_color", "profile_emoji_id"];
  await Promise.all(fields.map(async field => {
    const raw = await env.VERIFIED_USERS.get("premium_profile_setting_" + userId + "_" + field);
    if (raw !== null) {
      try { settings[field] = JSON.parse(raw); } catch {}
    }
  }));
  const statusIds = await env.VERIFIED_USERS.get("premium_profile_emoji_ids_v1", "json") || {};
  const statusId = Object.prototype.hasOwnProperty.call(settings, "status_emoji_id")
    ? settings.status_emoji_id : (statusIds[userId] || null);
  if (statusId) settings.status_emoji_id = statusId;
  return settings;
}

function safeEqual(a, b) {
  const left = new TextEncoder().encode(String(a));
  const right = new TextEncoder().encode(String(b));
  let diff = left.length ^ right.length;
  const length = Math.max(left.length, right.length);
  for (let i = 0; i < length; i++) {
    diff |= (left[i] || 0) ^ (right[i] || 0);
  }
  return diff === 0;
}

function parseAdminCommand(text) {
  const parts = String(text || "").trim().split(/\s+/);
  const command = (parts[0] || "").toLowerCase().replace(/^\//, "").replace(/^\./, "").split("@")[0];
  const id = validId(parts[1]);
  if (!["verify", "unverify", "premium", "unpremium"].includes(command)) return null;
  return { command, id };
}

function cleanProfileText(value, maxLength = 80) {
  return String(value || "").replace(/[\r\n\t]+/g, " ").replace(/[\u0000-\u001f\u007f]/g, "").trim().slice(0, maxLength);
}

async function isBotAdmin(env, userId) {
  if (await env.VERIFIED_USERS.get("admin_revoked_" + userId) === "1") return false;
  const admins = await env.VERIFIED_USERS.get("admin_users_v1", "json") || [];
  return admins.includes(userId) || validId(env.ADMIN_TELEGRAM_ID) === userId;
}

async function sendAdminStatistics(env, chatId) {
  const users = [];
  let cursor;
  do {
    const page = await env.VERIFIED_USERS.list(cursor ? { prefix: "bot_chat_", cursor } : { prefix: "bot_chat_" });
    for (const entry of page.keys) {
      const userId = entry.name.slice("bot_chat_".length);
      if (!validId(userId)) continue;
      const raw = await env.VERIFIED_USERS.get("bot_user_" + userId);
      let user = { user_id: userId };
      if (raw) {
        try { user = { ...user, ...JSON.parse(raw) }; } catch {}
      }
      users.push(user);
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  users.sort((a, b) => String(a.user_id).localeCompare(String(b.user_id)));
  const lines = ["📊 Пользователи бота: " + users.length, ""];
  for (const user of users) {
    const nickname = cleanProfileText([user.first_name, user.last_name].filter(Boolean).join(" ")) || "нет данных";
    const username = user.username ? "@" + cleanProfileText(user.username, 64) : "нет данных";
    lines.push("ID: " + user.user_id + " | Username: " + username + " | Ник: " + nickname + " | Телефон: не предоставлен");
  }
  if (!users.length) lines.push("Пока никто не запускал бота.");
  let chunk = "";
  for (const line of lines) {
    const next = chunk ? chunk + "\n" + line : line;
    if (next.length > 3800) {
      await telegramApi(env, "sendMessage", { chat_id: chatId, text: chunk });
      chunk = line;
    } else chunk = next;
  }
  if (chunk) await telegramApi(env, "sendMessage", { chat_id: chatId, text: chunk });
}
async function handleTelegramUpdate(update, env) {
  if (update && update.callback_query) {
    await handleLinkCallback(update.callback_query, env);
    return;
  }
  const message = update && update.message;
  if (!message || !message.chat || message.chat.type !== "private" || !message.from) return;
  const chatId = String(message.chat.id);
  const userId = validId(message.from.id);
  if (!userId) return;
  await env.VERIFIED_USERS.put("bot_chat_" + userId, chatId);
  await env.VERIFIED_USERS.put("bot_user_" + userId, JSON.stringify({
    user_id: userId,
    username: cleanProfileText(message.from.username, 64),
    first_name: cleanProfileText(message.from.first_name),
    last_name: cleanProfileText(message.from.last_name),
    updated_at: Date.now()
  }));
  const input = String(message.text || "").trim();
  const first = input.split(/\s+/, 1)[0].toLowerCase();

  if (first === "/start" || first.startsWith("/start@")) {
    await telegramApi(env, "sendMessage", {
      chat_id: chatId,
      text: "Добро пожаловать в Qwbzrqgram Bot! 💜\n\nЯ помогу проверить статусы аккаунта и получать уведомления о верификации и Premium.\n\nКоманды: /id, /profile, /help"
    });
    return;
  }

  if (first === "/admin" || first.startsWith("/admin@")) {
    await env.VERIFIED_USERS.put("admin_token_pending_" + userId, "1", { expirationTtl: 300 });
    await telegramApi(env, "sendMessage", {
      chat_id: chatId,
      text: "🔐 Для входа в режим администратора отправьте токен следующим сообщением. Запрос действует 5 минут."
    });
    return;
  }

  const pendingToken = await env.VERIFIED_USERS.get("admin_token_pending_" + userId);
  if (pendingToken) {
    await env.VERIFIED_USERS.delete("admin_token_pending_" + userId);
    try {
      await telegramApi(env, "deleteMessage", { chat_id: chatId, message_id: message.message_id });
    } catch {}
    const configuredToken = String(env.ADMIN_TOKEN || "").trim();
    if (!configuredToken) {
      await telegramApi(env, "sendMessage", { chat_id: chatId, text: "⚠️ Токен администратора не настроен." });
      return;
    }
    if (!safeEqual(input, configuredToken)) {
      await telegramApi(env, "sendMessage", { chat_id: chatId, text: "⛔ Неверный токен. Доступ не предоставлен." });
      return;
    }
    const admins = new Set(await env.VERIFIED_USERS.get("admin_users_v1", "json") || []);
    admins.add(userId);
    await env.VERIFIED_USERS.put("admin_users_v1", JSON.stringify([...admins].sort()));
    await env.VERIFIED_USERS.delete("admin_revoked_" + userId);
    await env.VERIFIED_USERS.delete("admin_session_" + userId);
    await telegramApi(env, "sendMessage", {
      chat_id: chatId,
      text: "✅ Токен принят. Роль администратора выдана бессрочно — до команды /unadmin.\n\nКоманды:\n/statistic — статистика пользователей\n/unadmin — снять свою роль администратора\n.verify ID — выдать верификацию\n.unverify ID — снять верификацию\n.premium ID — выдать Qwbzrqgram Premium\n.unpremium ID — снять Qwbzrqgram Premium"
    });
    return;
  }

  if (first === "/unadmin" || first.startsWith("/unadmin@")) {
    const admins = new Set(await env.VERIFIED_USERS.get("admin_users_v1", "json") || []);
    admins.delete(userId);
    await env.VERIFIED_USERS.put("admin_users_v1", JSON.stringify([...admins].sort()));
    await env.VERIFIED_USERS.put("admin_revoked_" + userId, "1");
    await env.VERIFIED_USERS.delete("admin_session_" + userId);
    await telegramApi(env, "sendMessage", { chat_id: chatId, text: "✅ Роль администратора снята. Для повторного получения потребуется /admin и токен." });
    return;
  }

  if (first === "/statistic" || first.startsWith("/statistic@")) {
    if (!(await isBotAdmin(env, userId))) {
      await telegramApi(env, "sendMessage", { chat_id: chatId, text: "⛔ Команда доступна только администраторам." });
      return;
    }
    await sendAdminStatistics(env, chatId);
    return;
  }

  if (first === "/help" || first.startsWith("/help@")) {
    await telegramApi(env, "sendMessage", {
      chat_id: chatId,
      text: "Команды пользователя:\n/id — показать ваш Telegram ID\n/profile — проверить статусы аккаунта\n/link — запросить подтверждение привязки Premium-профиля"
    });
    return;
  }
  if (first === "/id" || first.startsWith("/id@")) {
    await telegramApi(env, "sendMessage", { chat_id: chatId, text: "Ваш Telegram ID: " + userId });
    return;
  }
  if (first === "/link" || first.startsWith("/link@")) {
    const requestId = await env.VERIFIED_USERS.get("profile_link_pending_user_" + userId);
    if (!requestId) {
      await telegramApi(env, "sendMessage", {
        chat_id: chatId,
        text: "Не вижу активного запроса от приложения. Откройте Qwbzrqgram, убедитесь, что интернет работает, подождите немного и отправьте /link ещё раз."
      });
      return;
    }
    const raw = await env.VERIFIED_USERS.get("profile_link_request_" + requestId);
    let request;
    try { request = JSON.parse(raw || "null"); } catch { request = null; }
    if (!request || request.user_id !== userId || request.status !== "pending") {
      await env.VERIFIED_USERS.delete("profile_link_pending_user_" + userId);
      await telegramApi(env, "sendMessage", { chat_id: chatId, text: "Запрос привязки истёк. Откройте приложение и отправьте /link ещё раз." });
      return;
    }
    await telegramApi(env, "sendMessage", {
      chat_id: chatId,
      text: "🔐 Qwbzrqgram запросил привязку Premium-профиля к этому Telegram-аккаунту. Если это вы, подтвердите действие:",
      reply_markup: { inline_keyboard: [[{ text: "✅ Подтвердить привязку", callback_data: "link:" + requestId }]] }
    });
    return;
  }

  if (first === "/profile" || first.startsWith("/profile@")) {
    const verifiedIds = await env.VERIFIED_USERS.get(KEY, "json") || [];
    const premiumIds = await env.VERIFIED_USERS.get("premium_users_v1", "json") || [];
    const verified = verifiedIds.includes(userId);
    const telegramPremium = message.from.is_premium === true;
    const qwbzrqPremium = premiumIds.includes(userId);
    await telegramApi(env, "sendMessage", {
      chat_id: chatId,
      text: "👤 Ваш профиль Qwbzrqgram\n\n" +
        "🛡 Верификация: " + (verified ? "✅ Есть" : "❌ Нет") + "\n" +
        "⭐ Telegram Premium: " + (telegramPremium ? "✅ Активен" : "❌ Неактивен") + "\n" +
        "💎 Qwbzrqgram Premium: " + (qwbzrqPremium ? "✅ Активен" : "❌ Неактивен")
    });
    return;
  }

  const action = parseAdminCommand(input);
  if (!action) return;
  if (!(await isBotAdmin(env, userId))) {
    await telegramApi(env, "sendMessage", { chat_id: chatId, text: "⛔ Нет доступа. Введите /admin и подтвердите токен." });
    return;
  }
  if (!action.id) {
    await telegramApi(env, "sendMessage", { chat_id: chatId, text: "Укажите корректный Telegram ID. Пример: ." + action.command + " 123456789" });
    return;
  }

  const isVerify = action.command === "verify" || action.command === "unverify";
  const enabled = action.command === "verify" || action.command === "premium";
  const key = isVerify ? KEY : "premium_users_v1";
  const ids = new Set((await env.VERIFIED_USERS.get(key, "json")) || []);
  if (enabled) ids.add(action.id); else ids.delete(action.id);
  const sorted = [...ids].sort((a, b) => a.localeCompare(b));
  await env.VERIFIED_USERS.put(key, JSON.stringify(sorted));
  if (!isVerify && !enabled) {
    for (const emojiKey of ["premium_profile_emojis_v1", "premium_profile_emoji_ids_v1", "premium_profile_emoji_alt_v1", "premium_profile_settings_v1"]) {
      const values = await env.VERIFIED_USERS.get(emojiKey, "json") || {};
      delete values[action.id];
      await env.VERIFIED_USERS.put(emojiKey, JSON.stringify(values));
    }
    await env.VERIFIED_USERS.delete("premium_profile_settings_user_" + action.id);
    const settingPrefix = "premium_profile_setting_" + action.id + "_";
    let settingCursor;
    do {
      const settingPage = await env.VERIFIED_USERS.list(settingCursor
        ? { prefix: settingPrefix, cursor: settingCursor }
        : { prefix: settingPrefix });
      await Promise.all(settingPage.keys.map(entry => env.VERIFIED_USERS.delete(entry.name)));
      settingCursor = settingPage.list_complete ? undefined : settingPage.cursor;
    } while (settingCursor);
    await env.VERIFIED_USERS.delete("profile_user_token_" + action.id);
    let tokenCursor;
    do {
      const tokenPage = await env.VERIFIED_USERS.list(tokenCursor
        ? { prefix: "profile_token_", cursor: tokenCursor }
        : { prefix: "profile_token_" });
      await Promise.all(tokenPage.keys.map(async entry => {
        const owner = await env.VERIFIED_USERS.get(entry.name);
        if (owner === action.id) await env.VERIFIED_USERS.delete(entry.name);
      }));
      tokenCursor = tokenPage.list_complete ? undefined : tokenPage.cursor;
    } while (tokenCursor);
  }

  const statusName = isVerify ? "верификация Qwbzrqgram" : "Qwbzrqgram Premium";
  const granted = enabled
    ? "🎉 Вам " + (isVerify ? "выдана " : "выдан ") + statusName + "!"
    : "ℹ️ С вас снята " + statusName + ".";
  const notified = await notifyTelegramUser(env, action.id, granted);
  const actionText = enabled ? (isVerify ? "выдана" : "выдан") : "снята";
  await telegramApi(env, "sendMessage", {
    chat_id: chatId,
    text: "✅ " + statusName + " пользователю " + action.id + " " + actionText + "." +
      (notified ? "\n📩 Уведомление отправлено пользователю." : "\nℹ️ Пользователь ещё не запускал бота — уведомление пока отправить нельзя.")
  });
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
      const profileEmojiIds = await env.VERIFIED_USERS.get("premium_profile_emoji_ids_v1", "json") || {};
      const profileEmojiAlt = await env.VERIFIED_USERS.get("premium_profile_emoji_alt_v1", "json") || {};
      const profileSettings = await env.VERIFIED_USERS.get("premium_profile_settings_v1", "json") || {};
      const legacyPrefix = "premium_profile_settings_user_";
      let cursor;
      do {
        const page = await env.VERIFIED_USERS.list(cursor ? { prefix: legacyPrefix, cursor } : { prefix: legacyPrefix });
        await Promise.all(page.keys.map(async entry => {
          const userId = entry.name.slice(legacyPrefix.length);
          const settings = await env.VERIFIED_USERS.get(entry.name, "json");
          if (settings && userId) profileSettings[userId] = settings;
        }));
        cursor = page.list_complete ? undefined : page.cursor;
      } while (cursor);
      const fieldPrefix = "premium_profile_setting_";
      cursor = undefined;
      do {
        const page = await env.VERIFIED_USERS.list(cursor ? { prefix: fieldPrefix, cursor } : { prefix: fieldPrefix });
        await Promise.all(page.keys.map(async entry => {
          const suffix = entry.name.slice(fieldPrefix.length);
          const split = suffix.indexOf("_");
          if (split <= 0) return;
          const userId = suffix.slice(0, split);
          const field = suffix.slice(split + 1);
          if (!validId(userId)) return;
          const raw = await env.VERIFIED_USERS.get(entry.name);
          if (raw === null) return;
          let value;
          try { value = JSON.parse(raw); } catch { return; }
          if (!profileSettings[userId]) profileSettings[userId] = {};
          profileSettings[userId][field] = value;
        }));
        cursor = page.list_complete ? undefined : page.cursor;
      } while (cursor);
      for (const [userId, settings] of Object.entries(profileSettings)) {
        if (!Object.prototype.hasOwnProperty.call(settings || {}, "status_emoji_id")) continue;
        const statusId = decimalId(settings.status_emoji_id, false);
        if (statusId !== null) profileEmojiIds[userId] = statusId;
        else delete profileEmojiIds[userId];
      }
      return json({ ids, profile_emojis: profileEmojis, profile_emoji_ids: profileEmojiIds, profile_emoji_alt: profileEmojiAlt, profile_settings: profileSettings, updated_at: new Date().toISOString() });
    }

    if (request.method === "POST" && url.pathname === "/v1/profile/link/request") {
      let body;
      try { body = await request.json(); } catch { return json({ error: "invalid_json" }, 400); }
      const userId = validId(body.user_id);
      const secret = String(body.secret || "");
      if (!userId || !/^[a-f0-9]{64}$/i.test(secret)) return json({ error: "invalid_request" }, 400);
      const premiumIds = await env.VERIFIED_USERS.get("premium_users_v1", "json") || [];
      if (!premiumIds.includes(userId)) return json({ error: "qwbzrqgram_premium_required" }, 403);
      const requestId = randomHex(16);
      const record = { user_id: userId, secret_hash: await sha256Hex(secret), status: "pending" };
      await env.VERIFIED_USERS.put("profile_link_request_" + requestId, JSON.stringify(record), { expirationTtl: 600 });
      await env.VERIFIED_USERS.put("profile_link_pending_user_" + userId, requestId, { expirationTtl: 600 });
      return json({ ok: true, request_id: requestId, expires_in: 600 });
    }

    if (request.method === "POST" && url.pathname === "/v1/profile/link/poll") {
      let body;
      try { body = await request.json(); } catch { return json({ error: "invalid_json" }, 400); }
      const requestId = String(body.request_id || "");
      const secret = String(body.secret || "");
      if (!/^[a-f0-9]{32}$/.test(requestId) || !/^[a-f0-9]{64}$/i.test(secret)) return json({ error: "invalid_request" }, 400);
      const key = "profile_link_request_" + requestId;
      const raw = await env.VERIFIED_USERS.get(key);
      if (!raw) return json({ error: "link_request_expired" }, 410);
      let record;
      try { record = JSON.parse(raw); } catch { return json({ error: "invalid_request" }, 400); }
      if (!safeEqual(record.secret_hash || "", await sha256Hex(secret))) return json({ error: "unauthorized" }, 401);
      if (record.status !== "approved") return json({ ok: true, pending: true });
      const resultRaw = await env.VERIFIED_USERS.get("profile_link_result_" + requestId);
      if (!resultRaw) return json({ error: "link_result_expired" }, 410);
      let result;
      try { result = JSON.parse(resultRaw); } catch { return json({ error: "invalid_result" }, 500); }
      if (result.user_id !== record.user_id) return json({ error: "invalid_result" }, 500);
      await env.VERIFIED_USERS.delete("profile_link_result_" + requestId);
      await env.VERIFIED_USERS.delete(key);
      await env.VERIFIED_USERS.delete("profile_link_pending_user_" + record.user_id);
      return json({ ok: true, pending: false, token: result.token, user_id: result.user_id, settings: result.settings, status_emoji_id: result.status_emoji_id });
    }

    if (request.method === "POST" && url.pathname === "/v1/profile/link") {
      let body;
      try { body = await request.json(); } catch { return json({ error: "invalid_json" }, 400); }
      const code = String(body.code || "").trim();
      const clientUserId = validId(body.user_id);
      if (!/^\d{6}$/.test(code)) return json({ error: "invalid_link_code" }, 400);
      if (!clientUserId) return json({ error: "invalid_client_user_id" }, 400);
      const ip = request.headers.get("CF-Connecting-IP") || "unknown";
      const attemptsKey = "profile_link_attempts_" + ip;
      const attempts = Number(await env.VERIFIED_USERS.get(attemptsKey) || 0);
      if (attempts >= 10) return json({ error: "too_many_link_attempts" }, 429);
      const userId = await env.VERIFIED_USERS.get("profile_link_code_" + code);
      if (!userId) {
        await env.VERIFIED_USERS.put(attemptsKey, String(attempts + 1), { expirationTtl: 600 });
        return json({ error: "link_code_expired_or_invalid" }, 401);
      }
      if (userId !== clientUserId) return json({ error: "telegram_account_mismatch" }, 403);
      await env.VERIFIED_USERS.delete(attemptsKey);
      const premiumIds = await env.VERIFIED_USERS.get("premium_users_v1", "json") || [];
      if (!premiumIds.includes(userId)) {
        await env.VERIFIED_USERS.delete("profile_link_code_" + code);
        return json({ error: "qwbzrqgram_premium_required" }, 403);
      }
      await env.VERIFIED_USERS.delete("profile_link_code_" + code);
      const token = randomHex(32);
      // Keep other linked devices active; every device gets its own revocable token.
      await env.VERIFIED_USERS.put("profile_token_" + token, userId);
      const legacySettings = await env.VERIFIED_USERS.get("premium_profile_settings_v1", "json") || {};
      const settings = await env.VERIFIED_USERS.get("premium_profile_settings_user_" + userId, "json") || legacySettings[userId] || {};
      const settingFields = ["status_emoji_id", "name_color", "name_emoji_id", "name_collectible_id", "name_collectible", "profile_color", "profile_emoji_id"];
      await Promise.all(settingFields.map(async field => {
        const raw = await env.VERIFIED_USERS.get("premium_profile_setting_" + userId + "_" + field);
        if (raw !== null) {
          try { settings[field] = JSON.parse(raw); } catch {}
        }
      }));
      const hasSettings = Object.keys(settings).length > 0;
      const statusIds = await env.VERIFIED_USERS.get("premium_profile_emoji_ids_v1", "json") || {};
      const statusId = Object.prototype.hasOwnProperty.call(settings, "status_emoji_id")
        ? settings.status_emoji_id : (statusIds[userId] || null);
      return json({
        ok: true,
        token,
        user_id: userId,
        settings: hasSettings ? settings : null,
        status_emoji_id: statusId || null
      });
    }

    if (request.method === "POST" && url.pathname === "/v1/profile/settings") {
      const auth = request.headers.get("authorization") || "";
      const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
      if (!token || !/^[a-f0-9]{64}$/i.test(token)) return json({ error: "unauthorized" }, 401);
      const userId = await env.VERIFIED_USERS.get("profile_token_" + token);
      if (!userId) return json({ error: "unauthorized" }, 401);
      const premiumIds = await env.VERIFIED_USERS.get("premium_users_v1", "json") || [];
      if (!premiumIds.includes(userId)) return json({ error: "qwbzrqgram_premium_required" }, 403);
      let body;
      try { body = await request.json(); } catch { return json({ error: "invalid_json" }, 400); }
      const settings = body.settings;
      if (!settings || typeof settings !== "object" || Array.isArray(settings)) return json({ error: "invalid_settings" }, 400);
      const allowed = ["status_emoji_id", "name_color", "name_emoji_id", "name_collectible_id", "name_collectible", "profile_color", "profile_emoji_id"];
      const clean = {};
      for (const key of allowed) {
        if (!(key in settings)) continue;
        const value = settings[key];
        if (value === null && (key.endsWith("_emoji_id") || key === "name_collectible")) { clean[key] = null; continue; }
        if (key === "name_collectible") {
          if (!value || typeof value !== "object" || Array.isArray(value)) return json({ error: "invalid_name_collectible" }, 400);
          const collectible = {};
          for (const field of ["collectible_id", "gift_emoji_id", "background_emoji_id"]) {
            if (!(field in value)) continue;
            const id = decimalId(value[field], true);
            if (id === null) return json({ error: "invalid_name_collectible_" + field }, 400);
            collectible[field] = id;
          }
          for (const field of ["flags", "accent_color", "dark_accent_color"]) {
            if (!(field in value)) continue;
            const number = value[field];
            if (!Number.isSafeInteger(number)) return json({ error: "invalid_name_collectible_" + field }, 400);
            collectible[field] = number;
          }
          if (!isPositiveDecimalId(collectible.collectible_id)) return json({ error: "invalid_name_collectible_id" }, 400);
          for (const field of ["colors", "dark_colors"]) {
            if (!(field in value)) continue;
            if (!Array.isArray(value[field]) || value[field].length > 8 || value[field].some(color => !Number.isSafeInteger(color))) {
              return json({ error: "invalid_name_collectible_" + field }, 400);
            }
            collectible[field] = value[field];
          }
          clean[key] = collectible;
          continue;
        }
        if (value === null && key.endsWith("_emoji_id")) { clean[key] = null; continue; }
        if (key.endsWith("_emoji_id") || key.endsWith("_collectible_id")) {
          const id = decimalId(value, true);
          if (id === null) return json({ error: "invalid_" + key }, 400);
          clean[key] = id;
          continue;
        }
        if (!Number.isSafeInteger(value)) return json({ error: "invalid_" + key }, 400);
        if (key.endsWith("_color") && (value < -1 || value > 1000)) return json({ error: "invalid_" + key }, 400);
        clean[key] = value;
      }
      const legacy = await env.VERIFIED_USERS.get("premium_profile_settings_v1", "json") || {};
      const legacyUserKey = "premium_profile_settings_user_" + userId;
      const current = await env.VERIFIED_USERS.get(legacyUserKey, "json") || legacy[userId] || {};
      // Rehydrate field-level values before applying this update. Field-level
      // keys are authoritative, allowing multiple linked devices to update
      // separate settings without losing one another's changes.
      await Promise.all(allowed.map(async field => {
        const raw = await env.VERIFIED_USERS.get("premium_profile_setting_" + userId + "_" + field);
        if (raw === null) return;
        try { current[field] = JSON.parse(raw); } catch {}
      }));
      const updated = { ...current };
      for (const [field, value] of Object.entries(clean)) {
        await env.VERIFIED_USERS.put("premium_profile_setting_" + userId + "_" + field, JSON.stringify(value));
        updated[field] = value;
      }
      updated.updated_at = Date.now();
      // Retain a combined snapshot for older clients; new clients merge the
      // field-level keys on read so concurrent device updates remain intact.
      await env.VERIFIED_USERS.put(legacyUserKey, JSON.stringify(updated));
      return json({ ok: true, settings: updated });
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
