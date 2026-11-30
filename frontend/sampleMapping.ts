// Match only shapes the HTTP connector can actually send. Samples stay in this tab.
type JsonObject = Record<string, unknown>;
type Protocol = "" | "messages" | "history" | "session";
export type Mapping = {
  protocol: Protocol;
  message_field: string;
  history_field: string;
  session_field: string;
  session_path: string;
  reply_path: string;
};
type Exchange = {
  request?: JsonObject;
  response?: JsonObject;
  next?: JsonObject;
  url?: string;
};

function object(value: unknown): value is JsonObject {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

const validKey = /^[\p{L}\p{N}_-]+$/u;
const normalize = (key: string) => key.toLowerCase().replace(/[-_]/g, "");
const replyNames = new Set([
  "reply",
  "answer",
  "text",
  "content",
  "output",
  "response",
  "outputtext",
  "message",
  "botreply",
  "回复",
  "回答",
]);
const questionNames = new Set([
  "message",
  "query",
  "question",
  "prompt",
  "input",
  "text",
  "userinput",
  "usermessage",
  "问题",
  "提问",
]);
const sessionNames = new Set([
  "sessionid",
  "conversationid",
  "threadid",
  "chatid",
  "dialogid",
  "session",
  "thread",
  "conversation",
  "会话编号",
]);
const listNames = new Set([
  "messages",
  "history",
  "conversation",
  "chathistory",
  "turns",
  "历史",
  "消息",
]);

function unique(keys: string[]) {
  return keys.length === 1 ? keys[0] : "";
}

function readSample(text: string): Exchange {
  if (text.length > 60000)
    throw Error("样例太长，请保留一次请求、一次回复和下一轮请求。");
  if (text.trimStart().startsWith("[") || /^\s*(data:|event:)/m.test(text)) {
    throw Error(
      "当前接入使用完整的 JSON 对象，请提供一次返回完整回复的接口样例。",
    );
  }
  // Read complete objects even inside a code block or a short developer handoff.
  const blocks: { value: JsonObject; prefix: string }[] = [];
  let last = 0;
  for (
    let start = text.indexOf("{");
    start >= 0;
    start = text.indexOf("{", last)
  ) {
    let depth = 0,
      quoted = false,
      escaped = false;
    let end = start;
    for (; end < text.length; end++) {
      const ch = text[end];
      if (quoted) {
        if (escaped) escaped = false;
        else if (ch === "\\") escaped = true;
        else if (ch === '"') quoted = false;
      } else if (ch === '"') quoted = true;
      else if (ch === "{") depth++;
      else if (ch === "}" && --depth === 0) break;
    }
    if (end === text.length)
      throw Error("这段 JSON 缺少结尾，请复制完整的请求或返回。");
    let value: unknown;
    try {
      value = JSON.parse(text.slice(start, end + 1));
    } catch {
      throw Error("JSON 格式有误，请保留双引号、逗号和完整的大括号。");
    }
    if (!object(value)) throw Error("请粘贴 JSON 对象。");
    blocks.push({ value, prefix: text.slice(last, start) });
    last = end + 1;
  }
  if (!blocks.length)
    throw Error(
      "普通聊天文字看不到字段名。请向开发者索取接口返回的 JSON 原文。",
    );
  const first = blocks[0].value;
  const result: Exchange = {};
  if (
    blocks.length === 1 &&
    (object(first.request) || object(first.response)) &&
    (Object.hasOwn(first, "request") ||
      Object.hasOwn(first, "url") ||
      Object.hasOwn(first, "next_request"))
  ) {
    if (object(first.request)) result.request = first.request;
    if (object(first.response)) result.response = first.response;
    if (object(first.next_request)) result.next = first.next_request;
    if (typeof first.url === "string") result.url = first.url;
  } else {
    if (blocks.length > 4) throw Error("请仅保留前两轮的请求和返回。");
    for (const [i, block] of blocks.entries()) {
      const label = block.prefix.replace(/[`\s:：]*(?:json)?[`\s:：]*$/i, "");
      if (/(?:下一轮|第二轮)(?:请求)?$|next[_ ]?request$/i.test(label))
        result.next = block.value;
      else if (/(?:请求|request|发送|发)$/i.test(label)) {
        if (result.request) result.next = block.value;
        else result.request = block.value;
      } else if (/(?:回复|返回|收到|response)$/i.test(label))
        result.response ??= block.value;
      else if (i === 0 && blocks.length > 1) result.request = block.value;
      else if (i === 2) result.next = block.value;
      else result.response ??= block.value;
    }
  }
  const urlLine = text.match(
    /^\s*(?:POST\s+|(?:接口地址|对话接口地址|URL)\s*[:：]\s*)(https?:\/\/[^\s`"'<>]+)\s*$/im,
  );
  result.url ??= urlLine?.[1];
  return result;
}

function responseLeaves(root: JsonObject) {
  const found: { path: string; name: string; value: string | number }[] = [];
  function visit(value: unknown, path: string, key: string, depth: number) {
    if (depth > 14 || path.length > 160) return;
    if (typeof value === "string" || typeof value === "number") {
      if (value !== "") found.push({ path, name: normalize(key), value });
    } else if (Array.isArray(value)) {
      if (value.length) visit(value[0], path + ".0", key, depth + 1);
    } else if (object(value)) {
      for (const [child, v] of Object.entries(value)) {
        if (validKey.test(child))
          visit(v, path ? path + "." + child : child, child, depth + 1);
      }
    }
  }
  visit(root, "", "", 0);
  return found;
}

export function analyzeSample(text: string) {
  const sample = readSample(text);
  const map: Mapping = {
    protocol: "",
    message_field: "",
    history_field: "",
    session_field: "",
    session_path: "",
    reply_path: "",
  };
  const notes: string[] = [];
  const leaves = responseLeaves(sample.response || {});
  const textLeaves = leaves.filter(
    (f) =>
      typeof f.value === "string" &&
      !/(?:token|secret|authorization|password|api[_-]?key|cookie)/i.test(
        f.path,
      ) &&
      !/(?:id|time|timestamp)$/.test(f.name) &&
      !["role", "model", "status", "object", "type"].includes(f.name),
  );
  const replyPaths = textLeaves
    .filter((f) => replyNames.has(f.name))
    .map((f) => f.path);
  const replyOptions = replyPaths.length
    ? replyPaths
    : textLeaves.slice(0, 12).map((f) => f.path);
  map.reply_path = unique(replyPaths);
  if (!map.reply_path)
    notes.push(
      replyPaths.length
        ? "有多个可能的回复字段，请在下方选填一个：" + replyPaths.join("、")
        : "请补充返回的 JSON，或填写用户实际看到的回复字段。",
    );

  const request = sample.request || {};
  const next = sample.next || {};
  const entries = Object.entries(request).filter(([k]) => validKey.test(k));
  const nextSessionIds = Object.entries(next)
    .filter(([key]) => sessionNames.has(normalize(key)))
    .map(([, value]) => value);
  const sessionValues = leaves.filter(
    (f) =>
      sessionNames.has(f.name) ||
      (f.name === "id" && nextSessionIds.includes(f.value)),
  );
  const returned = unique(sessionValues.map((f) => f.path));
  const sessionValue = sessionValues.find((f) => f.path === returned)?.value;
  map.session_path = returned;
  // If the next turn echoes an ID, a different outbound name is legitimate.
  const nextMatches = Object.entries(next).filter(
    ([key, value]) =>
      validKey.test(key) &&
      value === sessionValue &&
      sessionValue !== undefined &&
      !questionNames.has(normalize(key)),
  );
  map.session_field =
    unique(nextMatches.map(([key]) => key)) ||
    unique(
      [...new Set([...Object.keys(request), ...Object.keys(next)])].filter(
        (k) => validKey.test(k) && sessionNames.has(normalize(k)),
      ),
    );
  const question = unique(
    entries
      .filter(
        ([key, v]) =>
          questionNames.has(normalize(key)) && typeof v === "string",
      )
      .map(([key]) => key),
  );
  map.message_field = question;
  const messageLists = entries.filter(
    ([key, value]) =>
      Array.isArray(value) &&
      (value.length
        ? value.every(
            (m) =>
              object(m) &&
              ["user", "assistant", "system"].includes(String(m.role)) &&
              typeof m.content === "string",
          )
        : listNames.has(normalize(key))),
  );
  map.history_field = unique(messageLists.map(([key]) => key));
  if (map.history_field && (map.session_field || nextMatches.length)) {
    notes.push(
      "样例同时使用了消息列表和会话编号，请确认接口支持哪一种续聊方式。",
    );
  } else if (map.history_field)
    map.protocol = question ? "history" : "messages";
  else if (map.session_path || map.session_field) map.protocol = "session";
  if (!sample.request)
    notes.push(
      "这份样例仅能说明返回格式。再粘贴请求 JSON，或手动补全提问和续聊方式。",
    );
  else if (!map.protocol)
    notes.push(
      "请补充第二轮请求，或向开发者确认是发送历史消息还是传会话编号。",
    );
  if (map.protocol === "session" && !map.session_field)
    notes.push(
      "样例没有展示下一轮如何带回编号，请补充第二轮请求，或确认请求中的会话字段。",
    );
  if (map.protocol === "session" && !map.session_path)
    notes.push("请确认首次回复中哪一项是可供下一轮使用的会话编号。");
  if (sample.request && map.protocol !== "messages" && !question)
    notes.push("请在下方填写本轮提问字段。");
  if (Object.hasOwn(request, "model"))
    notes.push(
      "样例传入了 model。如果接口要求此项，请在「回答方式」中指定模型 ID。",
    );
  const mapped = new Set([
    map.message_field,
    map.history_field,
    map.session_field,
    "model",
  ]);
  const extra = Object.keys(request).filter((k) => !mapped.has(k));
  if (extra.length)
    notes.push(
      "请求还包含 " +
        extra.join("、") +
        "。请确认这些字段是否必填；当前表单只发送下方配置的字段。",
    );
  if (request.stream === true || request.response_mode === "streaming")
    notes.push(
      "样例使用流式回复，请向产品方索取一次返回完整 JSON 的调用方式。",
    );

  let endpoint = "";
  if (sample.url) {
    try {
      const u = new URL(sample.url);
      const local = ["localhost", "127.0.0.1", "[::1]"].includes(u.hostname);
      if (
        (u.protocol === "https:" || (u.protocol === "http:" && local)) &&
        !u.search &&
        !u.hash &&
        !u.username &&
        !u.password
      )
        endpoint = u.href;
    } catch {
      /* The user can still fill the address in the form. */
    }
    if (!endpoint)
      notes.push("请单独填写 HTTPS 或本机 HTTP 接口地址，密钥放在专用输入框。");
  }
  return { map, endpoint, notes, replyOptions };
}
