import { expect, test } from "@playwright/test";
import {createServer} from "node:http";
import type {AddressInfo} from "node:net";

test("批量剧本与历史问答都能直接进入项目汇总", async ({page, request}) => {
  const bodies:any[]=[];
  const server=createServer((req,res)=>{
    let raw="";req.on("data",chunk=>raw+=chunk);req.on("end",()=>{
      bodies.push(JSON.parse(raw));res.writeHead(200,{"Content-Type":"application/json"});res.end(JSON.stringify({answer:"收到"}));
    });
  });
  await new Promise<void>(resolve=>server.listen(0,"127.0.0.1",resolve));
  try {
    const project=(await (await request.post("/api/projects",{data:{name:"跨业务验收"}})).json()).id;
    await request.post("/api/products?project="+project,{data:{name:"样例助手",endpoint:"http://127.0.0.1:"+(server.address() as AddressInfo).port+"/chat",reply_path:"answer"}});
    await page.goto("/#workbench?project="+project);
    await page.getByRole("combobox",{name:/^场景范围/}).selectOption("batch");
    await page.getByText("从 JSON 文件批量带入新剧本").click();
    const scripts=[{title:"退换货",messages:[{user:"改为换货",expected:"接受换货意图"}]}, {title:"写作",messages:[{user:"改给家长",expected:"面向家长写作"}]}];
    await page.getByLabel("批量剧本文件").setInputFiles({name:"scripts.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(scripts))});
    await expect(page.getByRole("checkbox",{name:/^退换货 ·/})).toBeChecked();
    await expect(page.getByRole("checkbox",{name:/^写作 ·/})).toBeChecked();
    await page.getByRole("combobox",{name:/^谁来判分/}).selectOption("rule");
    await page.getByRole("button",{name:"开始测试"}).click();
    await expect(page.getByRole("heading",{name:"批量测试结论"})).toBeVisible();
    await expect(page.getByText(/2 段已测完/)).toBeVisible();
    expect(bodies.map(x=>x.messages.length)).toEqual([1,1]);
    await page.getByRole("button",{name:"查看对话"}).nth(1).click();
    await expect(page.locator(".request-quote")).toHaveText(bodies[1].messages[0].content);
    await page.getByRole("button",{name:"测试工作台",exact:true}).click();
    await page.getByText("批量复核已有问答记录").click();
    const transcripts=scripts.map(s=>({...s,messages:s.messages.map(t=>({...t,assistant:"原来记录的回答"}))}));
    await page.getByLabel("对话 JSON",{exact:true}).fill(JSON.stringify(transcripts));
    await page.getByRole("button",{name:"导入并诊断"}).click();
    await expect(page.getByText(/2 段已测完/)).toBeVisible();
    await expect(page.locator(".reply-section")).toContainText("原来记录的回答");
    expect(bodies.length).toBe(2);
  } finally {await new Promise<void>(resolve=>server.close(()=>resolve()));}
});

test("按话题整组选、展开微调、筛选全选与批量加入模板", async ({page,request})=>{
  const project = (await (await request.post("/api/projects",{data:{name:"会议测试组"}})).json()).id;
  await request.post("/api/products?project="+project,{data:{name:"会议样品",endpoint:"http://127.0.0.1:8766/chat",reply_path:"answer"}});
  const catalog = await (await request.get("/api/scenario-templates")).json();
  const meetings = catalog.filter((s:any)=>s.topic==="会议协作");
  const url = "/#workbench?project="+project;
  await page.goto(url);
  const scope = page.getByRole("combobox",{name:/^场景范围/});
  const library = page.getByRole("group",{name:"公共模板",exact:true});
  await expect(scope).toHaveValue("single");
  await page.getByRole("button",{name:"从公共模板库选对话（"+catalog.length+" 道）"}).click();
  await expect(library).toBeVisible();
  await scope.selectOption("single");
  await expect(library).toHaveCount(0);
  await page.goto(url+"&scope=batch");
  await expect(scope).toHaveValue("batch");
  await page.goto(url+"&scope=batch&library=open");
  await expect(library).toBeVisible();
  const allMeeting = library.getByRole("checkbox",{name:"选择整组 · 会议协作"});
  await allMeeting.check();
  const group = library.getByRole("button",{name:/会议协作/});
  await expect(group).toHaveAttribute("aria-expanded","false");
  await group.click();
  const first = library.getByRole("checkbox",{name:meetings[0].title+" · "+meetings[0].turns.length+" 轮"});
  await expect(first).toBeChecked();
  await first.uncheck();
  await expect(allMeeting).toHaveJSProperty("indeterminate",true);
  await library.getByLabel("搜索对话").fill("物流配送");
  await library.getByLabel("压力方式").selectOption("歧义澄清");
  await library.getByRole("button",{name:"全选筛选结果"}).click();
  const groupIds = meetings.slice(1).map((s:any)=>s.id);
  groupIds.push("parcel-pair");
  await page.getByRole("button",{name:/加入本次测试/}).click();
  const saved = page.getByRole("group",{name:"项目对话",exact:true});
  await expect(saved.getByText("已选 "+groupIds.length+" 段 / 共 "+groupIds.length+" 段")).toBeVisible();
  const cases = await (await request.get("/api/scenarios?project="+project)).json();
  expect(cases.map((s:any)=>s.id).sort()).toEqual(groupIds.map((id:string)=>"tpl-"+id).sort());
  await saved.getByRole("button",{name:"清空选择"}).click();
  await saved.getByRole("button",{name:"全选所有对话"}).click();
  await expect(saved.getByRole("checkbox",{name:"选择整组 · 会议协作"})).toBeChecked();
  await saved.getByRole("checkbox",{name:"选择整组 · 物流配送"}).uncheck();
  await expect(saved.getByText("已选 "+(groupIds.length-1)+" 段 / 共 "+groupIds.length+" 段")).toBeVisible();
  await saved.getByLabel("搜索对话").fill("无此对话");
  await expect(saved.getByText(/没有匹配的对话/)).toBeVisible();
  await saved.getByLabel("搜索对话").fill("");
  await expect(saved.getByRole("checkbox",{name:"选择整组 · 会议协作"})).toBeChecked();
});
