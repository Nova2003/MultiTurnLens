import { expect, test } from "@playwright/test";

test("首次欢迎页可用键盘进入，刷新与诊断深链接可直达工作台", async ({ page, request }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "MultiTurnLens", exact: true })).toBeVisible();
  await expect(page.getByText("产品多轮对话压力测试", { exact: true })).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "进入工作台" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "试跑示例" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "测试工作台", exact: true })).toBeFocused();
  await expect(page.getByRole("button", { name: "开始测试", exact: true })).toBeEnabled();
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "项目总览", exact: true })).toBeVisible();

  const run = await request.post("/api/runs", { data: { project: "travel", scenarios: ["revision-01"] } });
  await expect(run).toBeOK();
  const { id } = await run.json();
  await expect.poll(async () => {
    const result = await request.get(`/api/runs/${id}`);
    return (await result.json()).status;
  }).toBe("done");
  await page.evaluate(() => localStorage.clear());
  await page.goto(`/#diagnosis?project=travel&run=${id}&case=0&turn=3`);
  await expect(page.getByRole("article", { name: "第 3 轮证据" })).toBeVisible();
  await expect(page.locator("canvas.welcome-field")).toHaveCount(0);

  await page.goto("/#welcome");
  await page.setViewportSize({ width: 320, height: 640 });
  await expect(page.getByRole("heading", { name: "MultiTurnLens", exact: true })).toBeInViewport({ ratio: 1 });
  const enter = page.getByRole("link", { name: "进入工作台" });
  await expect(enter).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole("link", { name: "试跑示例" })).toBeInViewport({ ratio: 1 });
  await enter.click();
  await expect(page.getByRole("heading", { name: "项目总览", exact: true })).toBeFocused();
});

test("悬停后颗粒持续漂移，减少动态时保持静止", async ({ page }) => {
  await page.clock.install();
  await page.goto("/#welcome");
  const canvas = page.locator("canvas.welcome-field");
  await expect(canvas).toBeVisible();
  const snapshot = () => canvas.evaluate((surface) => {
    const crop = document.createElement("canvas");
    crop.width = crop.height = 200;
    crop.getContext("2d")!.drawImage(surface as HTMLCanvasElement, 210, 170, 200, 200, 0, 0, 200, 200);
    return crop.toDataURL();
  });

  await page.mouse.move(310, 270);
  await page.clock.runFor(2700);
  const hovering = await snapshot();
  await page.clock.runFor(450);
  expect(await snapshot()).not.toEqual(hovering);

  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.clock.runFor(100);
  const stationary = await snapshot();
  await page.mouse.move(375, 250);
  await page.clock.runFor(450);
  expect(await snapshot()).toEqual(stationary);
});

test("光圈慢转，悬停时反复张合，移开后复位", async ({ page }) => {
  await page.goto("/#welcome");
  const mark = page.locator(".welcome-mark");
  const rotor = mark.locator(".welcome-mark-rotor");
  const blade = mark.locator(".welcome-mark-blade").first();
  const bladeOffset = () => blade.evaluate((element) => {
    return new DOMMatrixReadOnly(getComputedStyle(element).transform).m42;
  });
  const angle = () => rotor.evaluate((element) => getComputedStyle(element).transform);

  const initialAngle = await angle();
  await expect.poll(angle).not.toBe(initialAngle);
  expect(await bladeOffset()).toBe(0);

  await mark.hover();
  await expect.poll(bladeOffset).toBeLessThan(-2.4);
  await expect.poll(bladeOffset).toBeGreaterThan(-0.65);
  await expect.poll(bladeOffset).toBeLessThan(-2.4);
  await page.mouse.move(30, 30);
  await expect.poll(bladeOffset).toBe(0);

  await page.emulateMedia({ reducedMotion: "reduce" });
  await mark.hover();
  await expect(rotor).toHaveCSS("animation-name", "none");
  expect(await bladeOffset()).toBe(0);
});
