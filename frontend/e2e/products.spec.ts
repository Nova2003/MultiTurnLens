import { expect, test } from "@playwright/test";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";

test("新接入的产品共用工作台，缺少订单证据时进入复核", async ({ page }) => {
  const requests: Array<Record<string, unknown>> = [];
  const server = createServer((req, res) => {
    let body = "";
    req.on("data", chunk => { body += chunk; });
    req.on("end", () => {
      requests.push(JSON.parse(body));
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({ answer: "已保留订单。", session_id: "qa-case" }),
      );
    });
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    await page.goto("/#agents?project=travel");
    await page.getByRole("button", { name: "新增产品" }).click();
    const kind = page.getByRole("combobox", {name:"接入方式"});
    await kind.selectOption("aichat");
    await expect(page.getByLabel("模型服务地址（Base URL）")).toBeEmpty();
    await expect(page.getByLabel("模型 ID",{exact:true})).toBeEmpty();
    await expect(page.getByRole("button", {name:"保存连接"})).toBeDisabled();
    await kind.selectOption("http");
    const replyMode = page.getByRole("combobox", {name: /回答方式/});
    await expect(replyMode.locator("option:checked")).toHaveText("由被测产品自行回答");
    await page.getByLabel("产品名称", { exact: true }).fill("验收客服");
    await page
      .getByLabel("对话接口地址")
      .fill(
        "http://127.0.0.1:" + (server.address() as AddressInfo).port + "/chat",
      );
    await page
      .getByRole("combobox", { name: "如何延续对话" })
      .selectOption("session");
    await page.getByRole("button", { name: "保存连接" }).click();
    await expect(
      page.getByRole("link", { name: "去工作台测试" }),
    ).toBeVisible();
    await page.getByRole("button", { name: "场景编辑器", exact: true }).click();
    await page.getByRole("button", { name: "新建通用对话" }).click();
    await page.getByLabel("场景名称").fill("取消前等待确认");
    await page.getByLabel("本轮用户会说什么").fill("先不要取消订单。");
    await page.getByLabel("这轮怎样回答算对？").fill("核对原订单是否保留");
    await page.getByText("本轮自动核对规则").click();
    await page.getByLabel("严格匹配回复全文").fill("已保留订单。");
    await page.getByLabel("业务状态字段").fill("order.status");
    await page.getByLabel("预期状态值").fill("kept");
    await page.getByRole("button", { name: "保存版本" }).click();
    await expect(page.getByRole("status")).toContainText("保存");
    await page.getByRole("button", { name: "测试工作台", exact: true }).click();
    await page
      .getByRole("combobox", { name: "被测产品" })
      .selectOption({ label: "验收客服" });
    const speaker = page.getByRole("combobox", {name: "谁来扮演用户"});
    await expect(speaker.locator("option:checked")).toHaveText("固定剧本（无模型）");
    await speaker.selectOption("api");
    await expect(page.getByLabel("用户提问方式")).toHaveValue("S2");
    await page.getByLabel("模拟用户模型 ID（可选）").fill("test-speaker");
    await expect(page.locator(".estimate").locator("..")).toContainText("test-speaker");
    await speaker.selectOption("local");
    await expect(page.getByLabel("模拟用户模型 ID（可选）")).toBeEmpty();
    await speaker.selectOption("script");
    const cases = page.getByRole("combobox", { name: "测试场景" });
    const id = await cases
      .locator("option")
      .filter({ hasText: "取消前等待确认" })
      .getAttribute("value");
    await cases.selectOption(id!);
    await expect(page.getByLabel("对话记忆方式")).toHaveCount(0);
    const posted = page.waitForResponse(
      (r) => r.url().endsWith("/api/runs") && r.request().method() === "POST",
    );
    await page.getByRole("button", { name: "开始测试" }).click();
    const run = (await (await posted).json()).id;
    const row = page.getByRole("row").filter({ hasText: run });
    await expect(row).toContainText("已完成");
    expect(requests).toHaveLength(1);
    expect(requests[0]).not.toHaveProperty("model");
    const chooser = page.getByRole("combobox", {name:"回答方式"});
    await expect(chooser.locator("option:checked")).toHaveText("由被测产品自行回答");
    await chooser.selectOption("override");
    await expect(page.getByRole("button", {name:"开始测试"})).toBeDisabled();
    await page.getByLabel("本次模型 ID").fill("owner-model");
    const second = page.waitForResponse(r=>r.url().endsWith("/api/runs") && r.request().method()==="POST");
    await page.getByRole("button", {name:"开始测试"}).click();
    const secondID=(await (await second).json()).id;
    await expect(page.getByRole("row").filter({hasText:secondID})).toContainText("已完成");
    expect(requests[1].model).toBe("owner-model");
    await row.getByRole("button", { name: "诊断" }).click();
    await expect(page.locator(".evidence-sheet")).toContainText(
      "业务状态待核实",
    );
    await expect(page.locator(".speaker-label").first()).toContainText("固定剧本（无模型）");
    await expect(page.locator(".evidence-meta")).toContainText("待审核");
  } finally {
    await new Promise<void>((resolve, reject) =>
      server.close((e) => (e ? reject(e) : resolve())),
    );
  }
});
