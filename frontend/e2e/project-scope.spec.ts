import { test, expect } from "@playwright/test";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";

test("客户从空项目接入产品、选择会议模板、运行并切换项目", async ({page}) => {
  const server = createServer((req,res)=>{
    req.resume();
    req.on("end",()=>{res.writeHead(200,{"Content-Type":"application/json"});res.end(JSON.stringify({choices:[{message:{content:"会议已更新"}}]}));});
  });
  await new Promise<void>(resolve=>server.listen(0,"127.0.0.1",resolve));
  try {
    const pageErrors:string[]=[];
    page.on("pageerror",err=>pageErrors.push(err.message));
    await page.goto("/");
    await page.getByRole("link",{name:"进入工作台",exact:true}).click();
    await expect(page.getByLabel("当前项目")).toHaveValue("example");
    await page.getByRole("button",{name:"跳过指引"}).click();
    const nav = (s:string)=>page.getByRole("button",{name:s,exact:true}).click();
    await page.getByRole("button",{name:"创建项目"}).click();
    await page.getByLabel("项目名称").fill("客户甲");
    await nav("创建");
    await expect(page.getByText("还没有测试记录",{exact:true})).toBeVisible();
    await expect(page.getByText("本地 Mock",{exact:true})).toHaveCount(0);
    await expect(page.locator(".audit-count")).toHaveCount(0);
    const project=await page.getByLabel("当前项目").inputValue();
    await nav("产品接入");
    await expect(page.getByText("选择测试对象")).toHaveCount(0);
    await nav("＋ 新增产品");
    await expect(page.getByText("运行 AIChat，连接我自己的模型服务")).toHaveCount(0);
    await page.getByLabel("产品名称",{exact:true}).fill("1");
    await page.getByLabel("对话接口地址",{exact:true}).fill("http://127.0.0.1:"+(server.address() as AddressInfo).port+"/chat");
    await nav("保存连接");
    await expect(page.getByText("去工作台测试")).toBeVisible();
    await nav("测试工作台");
    const product=page.getByRole("combobox",{name:"被测产品"});
    await expect(product.locator("option:checked")).toHaveText("1");
    await expect(page.getByRole("button",{name:"开始测试"})).toBeDisabled();
    await nav("场景编辑器");
    await expect(page.getByLabel("场景名称")).toHaveCount(0);
    await nav("从模板开始");
    const firstTemplate = page.locator(".template-list > button").first();
    await expect(firstTemplate).toBeVisible();
    const rowHeight = () => firstTemplate.evaluate(el => el.getBoundingClientRect().height);
    expect(await rowHeight()).toBeGreaterThanOrEqual(60);
    const firstHeight = await rowHeight();
    await page.getByLabel("模板话题").selectOption("会议协作");
    await page.getByLabel("模板话题").selectOption("");
    expect(await rowHeight()).toBe(firstHeight);
    await page.getByRole("button",{name:/会议通知 · 改时间再改地点/}).click();
    await page.getByLabel("场景名称").fill("客户会议改期");
    await nav("保存版本");
    await nav("用这个场景测试");
    await expect(product.locator("option:checked")).toHaveText("1");
    await expect(page.getByRole("combobox",{name:"测试场景"}).locator("option:checked")).toContainText("客户会议改期");
    const judge = page.getByRole("combobox", {name:"谁来判分"});
    await expect(judge).toHaveValue("rule");
    await nav("开始测试");
    await expect(page.getByRole("row").filter({hasText:"已完成"}).first()).toBeVisible();
    await nav("可信度审计");
    await expect(page.getByText("本项目的判定复核")).toBeVisible();
    await nav("版本回归");
    await expect(page.getByText(/已有 1 次已完成记录/)).toBeVisible();
    await page.reload();
    await expect(page.getByLabel("当前项目")).toHaveValue(project);
    await nav("项目总览");
    await expect(page.getByText("最近测试",{exact:true})).toBeVisible();
    await page.getByRole("button",{name:"创建项目"}).click();
    await page.getByLabel("项目名称").fill("客户乙");
    await nav("创建");
    await nav("测试工作台");
    await expect(page.getByText("当前项目还没有产品连接。")).toBeVisible();
    await nav("产品接入");
    await page.getByText("已有历史对话？导入并复核").click();
    await expect(page.getByRole("combobox",{name:/参考场景/})).toHaveValue("");
    await page.getByLabel("对话 JSON",{exact:true}).fill('[{"user":"改时间可以吗？","assistant":"可以的。"}]');
    await nav("导入并诊断");
    await expect(page.locator(".evidence-sheet")).toContainText("可以的。");
    await page.getByLabel("当前项目").selectOption(project);
    await nav("测试工作台");
    await expect(product.locator("option:checked")).toHaveText("1");
    expect(pageErrors).toEqual([]);
  } finally {
    await new Promise<void>((resolve,reject)=>server.close(e=>e?reject(e):resolve()));
  }
});

test("按题目和轮次复核、选择可比运行并恢复已删除项目", async ({page,request}) => {
  const project=(await (await request.post("/api/projects",{data:{name:"多轮审核样本"}})).json()).id;
  const scripts=[
    {title:"两栋楼报修",messages:[{user:"报修门铃。"},{user:"门铃修好了。"},{user:"顺便写句感谢语。"}]},
    {title:"安排值班",messages:[{user:"周三谁值班？"}]},
  ];
  const {ids}=await (await request.post("/api/scenario-batch?project="+project,{data:{scripts}})).json();
  const runs:string[]=[];
  for(const i of [0,0,1]){
    const response=await request.post("/api/import",{data:{project,scenario:ids[i],messages:scripts[i].messages.map(m=>({...m,assistant:"已记录。"}))}});
    expect(response.ok()).toBeTruthy();
    runs.push((await response.json()).id);
  }
  await page.goto("/#audit?project="+project);
  await page.getByLabel("搜索题目或用户原话").fill("报修");
  await expect(page.getByRole("navigation",{name:"审计题目目录"}).getByRole("button")).toHaveCount(1);
  await page.getByLabel("这道题的测试记录").selectOption(runs[0]+":0");
  await page.getByRole("button",{name:"第 3 轮",exact:true}).click();
  await expect(page.locator(".audit-reading blockquote")).toHaveText("顺便写句感谢语。");
  await page.getByLabel("审核人署名").fill("QA");
  await page.getByLabel("审核依据").fill("核对第三轮感谢语");
  await page.getByRole("button",{name:"保存人工审核"}).click();
  await page.getByRole("combobox",{name:"人工复核",exact:true}).selectOption("done");
  await expect(page.getByRole("group",{name:"选择复核轮次"}).getByRole("button")).toHaveCount(1);
  await page.getByRole("link",{name:"查看本轮诊断证据"}).click();
  await expect(page.getByRole("article",{name:"第 3 轮证据"})).toContainText("顺便写句感谢语。");

  await page.getByRole("button",{name:"版本回归",exact:true}).click();
  await expect(page.getByRole("heading",{name:"共同题 1 道"})).toBeVisible();
  await page.getByLabel("第一次测试（基线）").selectOption(runs[0]);
  await page.getByLabel("第二次测试（与基线比较）").selectOption(runs[2]);
  await expect(page.getByRole("heading",{name:"这两次测试没有可配对的题目"})).toBeVisible();
  await page.getByRole("button",{name:"改选有共同题的测试"}).click();
  await page.getByRole("link",{name:"第二次测试第 3 轮证据"}).click();
  await expect(page).toHaveURL(new RegExp("run="+runs[1]+".*turn=3"));

  await page.getByRole("button",{name:"删除项目",exact:true}).click();
  await expect(page.getByRole("dialog")).toContainText("多轮审核样本");
  await page.getByRole("button",{name:"取消",exact:true}).click();
  await expect(page.getByLabel("当前项目")).toHaveValue(project);
  await page.getByRole("button",{name:"删除项目",exact:true}).click();
  await page.getByRole("button",{name:"确认删除"}).click();
  await expect(page.getByLabel("当前项目").locator('option[value="'+project+'"]')).toHaveCount(0);
  await page.reload();
  await page.getByRole("button",{name:"创建项目",exact:true}).click();
  await page.getByText(/项目回收站/).click();
  await page.getByRole("button",{name:"恢复项目 多轮审核样本"}).click();
  await expect(page.getByLabel("当前项目")).toHaveValue(project);
  await page.getByRole("button",{name:"可信度审计",exact:true}).click();
  await page.getByRole("combobox",{name:"人工复核",exact:true}).selectOption("done");
  await expect(page.locator(".audit-reading")).toContainText("核对第三轮感谢语");
});
