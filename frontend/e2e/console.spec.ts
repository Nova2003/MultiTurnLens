import { expect, test } from "@playwright/test";
test("完整测试、诊断、对照和导出", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/#overview?project=travel");
  await expect(page.getByText(/\d+ 条已记录轨迹/)).toBeVisible();
  await page.screenshot({
    path: "../portfolio/工作台总览.png",
    fullPage: true,
  });
  await page.getByRole("button", { name: "新建测试", exact: true }).click();
  await expect(page.getByLabel("测试场景")).toHaveValue("revision-01");
  const createdResponse = page.waitForResponse(
    (r) => r.url().endsWith("/api/runs") && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "开始测试" }).click();
  const job1 = await (await createdResponse).json();
  await expect(page.locator("tbody tr").first()).toContainText(job1.id);
  await expect(page.locator("tbody tr").first()).toContainText("1 / 1");
  await page
    .locator("tbody tr")
    .first()
    .getByRole("button", { name: "诊断" })
    .click();
  await expect(
    page.locator('.timeline[aria-current="step"]'),
  ).toHaveAccessibleName(/^第 3 轮/);
  await expect(page.locator(".violation")).toContainText("目的地");
  await page.screenshot({ path: "../portfolio/逐轮诊断.png", fullPage: true });
  await page.getByRole("button", { name: "生成对照", exact: true }).click();
  await page.getByRole("button", { name: "生成对照与复现" }).click();
  await expect(page.getByText("5 轮 → 5 轮")).toBeVisible();
  await page.getByRole("button", { name: "完整单轮 · 1 轮" }).click();
  await expect(page.getByLabel("测试场景")).toHaveValue(/^branch-/);
  const replayResponse = page.waitForResponse(
    (r) => r.url().endsWith("/api/runs") && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "开始测试" }).click();
  const job2 = await (await replayResponse).json();
  await expect(page.locator("tbody tr").first()).toContainText(job2.id);
  await expect(page.locator("tbody tr").first()).toContainText("1 / 1");
  await page
    .locator("tbody tr")
    .first()
    .getByRole("button", { name: "诊断" })
    .click();
  await expect(page.locator(".band")).toContainText("通过");
  const dl = page.waitForEvent("download");
  await page.getByRole("link", { name: "导出记录" }).click();
  expect((await dl).suggestedFilename()).toMatch(/multiturnlens.*json/);
  expect(errors).toEqual([]);
});
test("场景版本、连接、盲审与移动视图", async ({ page, request }) => {
  await page.goto("/#scenarios?project=travel");
  await page.getByRole("button", { name: "新建场景", exact: true }).click();
  await page.getByLabel("场景名称").fill("QA 行程");
  await page.getByRole("button", { name: "预览状态" }).click();
  await expect(page.locator("pre:visible")).toContainText("大阪");
  await page.getByRole("button", { name: "保存版本" }).click();
  await expect(page.getByRole("status")).toContainText("保存");
  await page.getByRole("button", { name: "产品接入", exact: true }).click();
  await page.getByRole("button", { name: "执行连接验证" }).click();
  await expect(page.locator("pre:visible")).toContainText("大阪");
  await page.getByRole("button", { name: "可信度审计", exact: true }).click();
  const [blind, studies] = await Promise.all([
    request.get("/api/blind/e3"),
    request.get("/api/studies?project=travel"),
  ]);
  await expect(blind).toBeOK();
  await expect(studies).toBeOK();
  const { items } = await blind.json();
  const { meta } = await studies.json();
  if (meta && items.length) {
    await expect(page.getByText(`盲审条目 1 / ${items.length}`)).toBeVisible();
    await page.getByLabel("审核人署名").fill("QA fixture");
    await page.getByLabel("原话引文").fill(items[0].packet.user_text);
    await page.getByLabel("审核依据").fill("仅隔离数据库的自动化测试");
    await page.getByRole("button", { name: "保存人工审核" }).click();
    await expect(page.getByText(/已有审核 · QA fixture/)).toBeVisible();
  } else {
    await expect(page.getByText(meta ? "当前项目暂无可审核案例。" : "请先运行元评测实验。")).toBeVisible();
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(
    page.getByRole("button", { name: "菜单", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(() => document.body.scrollWidth <= window.innerWidth),
  ).toBeTruthy();
  await page.getByRole("button", { name: "菜单", exact: true }).click();
  await page.getByRole("button", { name: "测试工作台", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "测试工作台", exact: true }),
  ).toBeVisible();
});

test("适用范围显示中文，并保留原始和自定义取值", async ({ page }) => {
  await page.goto("/#scenarios?project=travel");
  const scope = page
    .getByRole("combobox", { name: "适用范围", exact: true })
    .first();
  await expect(scope.locator("option:checked")).toHaveText("整趟旅行");
  await scope.selectOption("meal");
  const preview = async () => {
    const request = page.waitForRequest((r) =>
      r.url().endsWith("/api/preview"),
    );
    await page.getByRole("button", { name: "预览状态" }).click();
    return (await request).postDataJSON().turns[0].events[0].scope;
  };
  expect(await preview()).toBe("meal");
  await scope.selectOption("");
  const name = page.getByRole("textbox", { name: "范围名称" });
  await name.fill("trip");
  await name.press("End");
  await name.pressSequentially("-friends");
  expect(await preview()).toBe("trip-friends");
});
