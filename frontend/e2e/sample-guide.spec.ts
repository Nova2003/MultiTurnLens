import { expect, test } from "@playwright/test";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { analyzeSample } from "../sampleMapping";

test("识别三种续聊方式，并保留缺失或有歧义的字段", () => {
  const req = { messages: [{ role: "user", content: "你好" }] };
  const res = {
    choices: [{ message: { role: "assistant", content: "欢迎！" } }],
  };
  const full = analyzeSample(JSON.stringify({ request: req, response: res }));
  expect(full.map).toMatchObject({
    protocol: "messages",
    history_field: "messages",
    reply_path: "choices.0.message.content",
  });
  const separate = analyzeSample(
    '请求 {"query":"你好","prior": [{"role":"user","content":"有空吗？"}]}\n回复 {"data":{"answer":"有空"}}',
  );
  expect(separate.map).toMatchObject({
    protocol: "history",
    history_field: "prior",
    message_field: "query",
    reply_path: "data.answer",
  });
  const partial = analyzeSample('{"text":"你好","thread_id":"123"}');
  expect(partial.map).toMatchObject({
    reply_path: "text",
    message_field: "",
    session_field: "",
    session_path: "thread_id",
  });
  const distinct = analyzeSample(
    JSON.stringify({
      request: { question: "你好" },
      response: { data: { text: "好", id: 99 } },
      next_request: { question: "然后呢", thread_id: 99 },
    }),
  );
  expect(distinct.map).toMatchObject({
    protocol: "session",
    session_field: "thread_id",
    session_path: "data.id",
  });
  const unclear = analyzeSample(
    '{"answer":"A","reply":"B","access_token":"example-only"}',
  );
  expect(unclear.map.reply_path).toBe("");
  expect(unclear.replyOptions).toEqual(["answer", "reply"]);
  expect(
    analyzeSample('{"text":"说明 https://example.org/chat"}').endpoint,
  ).toBe("");
  expect(() => analyzeSample("你好，有什么可以帮你？")).toThrow(/JSON/);
  expect(() => analyzeSample('请求 {"question": }')).toThrow(/格式/);
  expect(() => analyzeSample('data: {"answer":"hello"}')).toThrow(/完整/);
});

test("粘贴样例接入客服，连续两轮使用接口新返回的编号", async ({ page }) => {
  const bodies: Record<string, string>[] = [];
  let code = "";
  const server = createServer((req, res) => {
    let body = "";
    req.on("data", (chunk) => (body += chunk));
    req.on("end", () => {
      const data = JSON.parse(body);
      bodies.push(data);
      code ||= data.question?.match(/AL-[A-Z0-9]+/)?.[0] || "";
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          data: {
            text: data.thread === "live-456" ? code : "记住了",
            thread_id: "live-456",
          },
        }),
      );
    });
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    await page.goto("/#agents?project=travel");
    await page.getByRole("button", { name: "新增产品" }).click();
    await page.getByLabel("产品名称", { exact: true }).fill("样例识别客服");
    const paste = page.getByLabel("调用样例", { exact: true });
    const identify = page.getByRole("button", { name: "识别并填入" });
    const endpoint =
      "http://127.0.0.1:" + (server.address() as AddressInfo).port + "/chat";
    await paste.fill('{"reply":"对外回复","answer":"草稿","thread_id":"abc"}');
    await identify.click();
    await page
      .getByRole("combobox", { name: "哪一项是用户看到的回复" })
      .selectOption("reply");
    await expect(page.getByLabel("回复所在字段", { exact: true })).toHaveValue(
      "reply",
    );
    await expect(page.getByLabel("本轮提问字段")).toBeEmpty();
    await expect(page.getByLabel("请求中的会话字段")).toBeEmpty();
    await expect(page.getByRole("button", { name: "保存连接" })).toBeDisabled();
    await paste.fill(
      "POST " +
        endpoint +
        '\n首轮请求 {"question":"你好"}\n首轮返回 {"data":{"text":"您好","thread_id":"sample-123"}}\n第二轮请求 {"question":"还记得吗","thread":"sample-123"}',
    );
    await identify.click();
    await expect(page.getByLabel("对话接口地址", { exact: true })).toHaveValue(
      endpoint,
    );
    await expect(page.getByLabel("回复所在字段", { exact: true })).toHaveValue(
      "data.text",
    );
    await expect(page.getByLabel("请求中的会话字段")).toHaveValue("thread");
    await expect(page.getByLabel("返回的会话编号字段")).toHaveValue(
      "data.thread_id",
    );
    await page.getByRole("button", { name: "保存连接" }).click();
    await expect(page.getByRole("button", { name: "连接测试" })).toBeVisible();
    expect(bodies).toHaveLength(0);
    await page.getByRole("button", { name: "连接测试" }).click();
    await expect(
      page.getByRole("heading", { name: "第二轮正确复述了第一轮的编号" }),
    ).toBeVisible();
    expect(bodies).toHaveLength(2);
    expect(bodies[0]).not.toHaveProperty("thread");
    expect(bodies[1].thread).toBe("live-456");
    await expect(
      page.getByRole("link", { name: "去工作台测试" }),
    ).toBeVisible();
  } finally {
    await new Promise<void>((resolve, reject) =>
      server.close((e) => (e ? reject(e) : resolve())),
    );
  }
});
