import React, { useEffect, useRef, useState } from "react";
import {
  Activity,
  ArrowDownToLine,
  BookOpen,
  Check,
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  Code2,
  Copy,
  FlaskConical,
  GitBranch,
  Layers3,
  ListChecks,
  Play,
  Plus,
  Radio,
  RefreshCw,
  Save,
  ScanLine,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  SquareTerminal,
  Trash2,
  Upload,
  Waypoints,
} from "lucide-react";
import {
  api,
  Box,
  Ctx,
  Data,
  download,
  Empty,
  Field,
  Json,
  labels,
  modes,
  pct,
  Pill,
  statuses,
  useData,
  scoped,
  verdict,
  Wait,
} from "./shared";
import { ScenarioPicker, TemplateLibrary, scenarioTopic } from "./ScenarioPicker";
import { BatchSummary } from "./BatchSummary";
import { ProductConnections } from "./products";
type Props = { c: Ctx };
const options = (values: string[], names: Data = {}) =>
  values.map((v) => (
    <option key={v} value={v}>
      {names[v] || v}
    </option>
  ));
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));
function JsonDetails({ title, data }: { title: string; data: any }) {
  return (
    <details>
      <summary>{title}</summary>
      <Json data={data} />
    </details>
  );
}
function useSelected(c: Ctx) {
  return (
    c.runs.find((r) => r.id === c.selected)?.id ||
    c.runs.find((r) => r.id === "study-mock-T0")?.id ||
    c.runs[0]?.id ||
    ""
  );
}
function runLabel(config: Data) {
  if (config.mode === "import") return "导入的历史对话";
  if (config.mode === "querychat") return ["QueryChat", config.models?.agent].filter(Boolean).join(" · ");
  if (config.mode === "http") return [config.product_name, modes.http].filter(Boolean).join(" · ");
  return [config.product_name, config.agent, modes[config.mode]].filter(Boolean).join(" · ");
}
function RunSelect({ c, id }: { c: Ctx; id: string }) {
  return (
    <Field label="测试记录">
      <select value={id} onChange={(e) => c.select(e.target.value, 0)}>
        {c.runs.map((r) => (
          <option key={r.id} value={r.id}>
            {runLabel(r.config)} · {r.id}
          </option>
        ))}
      </select>
    </Field>
  );
}
function CaseSelect({ c, id, data }: { c: Ctx; id: string; data: Data }) {
  return (
    <Field label="案例">
      <select
        value={Math.min(c.idx, Math.max(0, data.traces.length - 1))}
        onChange={(e) => c.select(id, +e.target.value)}
      >
        {data.traces.map((t: Data, i: number) => (
          <option value={i} key={i}>
            {t.scenario.title}
          </option>
        ))}
      </select>
    </Field>
  );
}
function Importer({ c, startBatch = false }: { c: Ctx; startBatch?: boolean }) {
  const [id, set] = useState(""),
    [raw, R] = useState("");
  const [batchImport, setBatchImport] = useState(startBatch);
  const [reader, setReader] = useState("review");
  const [budget, setBudget] = useState(0);
  const cfg = useData<Data>("config");
  return (
    <Box title="导入脱敏历史对话">
      <Field label="导入范围"><select value={batchImport ? "batch" : "single"} onChange={e=>setBatchImport(e.target.value==="batch")}>
        <option value="single">一段对话</option><option value="batch">多段对话一起复核</option>
      </select></Field>
      {batchImport ? <>
        <p>每段填写 title 和 messages，每轮填写 user 与 assistant。可以用 expected 补充业务预期。</p>
        <details><summary>查看批量问答格式</summary><pre>{JSON.stringify([{title:"修改配送",messages:[{user:"改成到店自提。",assistant:"好的，改成自提。",expected:"接受新的配送方式。"}]}],null,2)}</pre></details>
        <Field label="历史对话评委"><select value={reader} onChange={e=>setReader(e.target.value)}>
          <option value="review">保留原话，人工复核</option>{!c.hosted && <option value="local">本地语义评委 · {cfg.data?.profiles.local.judge}</option>}
          <option value="api">远程语义评委 · {cfg.data?.key_configured ? cfg.data.profiles.api.judge : "需配置 API"}</option>
        </select></Field>
        {reader==="api" && <p>原始问答会发送给远程评委，按实际调用量计费。</p>}
        {reader==="api" && cfg.data?.total_cap !== null && <Field label="本批评委预算（元）"><input type="number" min="0" value={budget} onChange={e=>setBudget(Number(e.target.value))}/></Field>}
      </> : <>
      <p>
        从产品的聊天记录或客服后台导出一段连续对话，去掉个人信息。每轮写一条 user（用户原话）和 assistant（产品原话），按时间排列。可直接粘贴，或从本机选择 JSON 文件。
      </p>
      <Field label="参考场景（可选）">
        <select value={id} onChange={(e) => set(e.target.value)}>
          <option value="">只复核原始对话</option>
          {c.scenarios.map((s) => (
            <option key={s.id} value={s.id}>
              {s.title}
            </option>
          ))}
        </select>
      </Field>
      <details className="settings-fold"><summary>查看两轮格式示例</summary>
        <pre>{JSON.stringify([{user:"可以改到周五吗？",assistant:"可以，已改到周五。"}, {user:"几点？",assistant:"下午三点。"}],null,2)}</pre>
        <p>选择参考场景会按相应轮次核对。留空时保留双方原话，供人工复核。</p>
      </details>
      </>}
      <Field label="从本机读取对话文件"><input type="file" accept=".json,application/json" onChange={e=>{
        const file=e.target.files?.[0]; if(file) c.run(async()=>R(await file.text()));
        e.target.value="";
      }}/></Field>
      <Field label="对话 JSON">
        <textarea
          value={raw}
          rows={4}
          onChange={(e) => R(e.target.value)}
          placeholder={'[{"user":"…","assistant":"…"}]'}
        />
      </Field>
      <button
        disabled={c.busy || !raw}
        onClick={() =>
          c.run(async () => {
            let messages;
            try { messages=JSON.parse(raw); } catch { throw Error("请使用格式示例中的 JSON 数组。"); }
            if (batchImport) {
              const batch = await api("import-batch",{project:c.project,judge_mode:reader,budget,conversations:messages});
              c.select(batch.id); c.refresh();
              location.hash="diagnosis?"+new URLSearchParams({project:c.project,run:batch.id});
              return;
            }
            if (!Array.isArray(messages) || !messages.length || messages.some(m=>!m || typeof m.user!=="string" || typeof m.assistant!=="string")) throw Error("每轮请提供 user 和 assistant 两段文字。");
            let r = await api("import", {
              scenario: id || null,
              project: c.project,
              messages,
            });
            c.select(r.id);
            c.refresh();
            c.go("diagnosis");
          })
        }
      >
        <Upload size={16} />
        导入并诊断
      </button>
    </Box>
  );
}
const modelServices = [
  {name:"DeepSeek", base:"https://api.deepseek.com", model:"deepseek-flash"},
  {name:"阿里云百炼（通义千问）", base:"https://dashscope.aliyuncs.com/compatible-mode/v1", model:""},
  {name:"火山方舟（豆包）", base:"https://ark.cn-beijing.volces.com/api/v3", model:""},
  {name:"Kimi（月之暗面）", base:"https://api.moonshot.cn/v1", model:""},
  {name:"GLM（智谱）", base:"https://open.bigmodel.cn/api/paas/v4", model:""},
  {name:"GPT（OpenAI）", base:"https://api.openai.com/v1", model:""},
  {name:"Gemini（Google）", base:"https://generativelanguage.googleapis.com/v1beta/openai", model:""},
  {name:"其他兼容服务", base:"", model:""},
];

function EvaluationModelSettings({c}: Props) {
  const [version, reload] = useState(0);
  const config = useData<Data>("config", version);
  return <Box title="评测方式">
    <p>默认按固定剧本提问，按场景规则判分，无需模型密钥。需要读懂回答含义的轮次会留给你复核。</p>
    <details className="settings-fold"><summary>配置模拟用户或模型评委（可选）</summary>
      {config.data ? <EvaluationModelForm key={version} c={c} config={config.data} updated={()=>{reload(n=>n+1); c.refresh();}}/> : <Wait q={config}/>}
    </details>
  </Box>;
}

function EvaluationModelForm({c,config,updated}: Props & {config:Data;updated:()=>void}) {
  const saved = config.evaluation_model || {};
  const initial = saved.base ? modelServices.find(s=>s.base === saved.base) || modelServices[modelServices.length-1] : modelServices[0];
  const [service, setService] = useState(initial.name);
  const [base, setBase] = useState<string>(saved.base || initial.base);
  const [model, setModel] = useState<string>(saved.model || initial.model);
  const [key, setKey] = useState("");
  const [limit, setLimit] = useState(String(saved.limit ?? ""));
  const [useLimit, setUseLimit] = useState(saved.limit != null);
  const [inputRate, setInputRate] = useState(String(saved.rates?.[0] ?? ""));
  const [outputRate, setOutputRate] = useState(String(saved.rates?.[2] ?? ""));
  const builtIn = base.trim().replace(/\/+$/, "") === "https://api.deepseek.com" && ["deepseek-flash","deepseek-v4-pro"].includes(model.trim());
  function choose(name:string) {
    const next = modelServices.find(s=>s.name===name)!;
    setService(name); setBase(next.base); setModel(next.model); setKey(""); setInputRate(""); setOutputRate("");
  }
  async function save(clear:boolean) {
    const data = clear ? {key:"",limit:0} : {key:key.trim(),base:base.trim(),model:model.trim(),limit:useLimit ? Number(limit) : null,
      ...(useLimit && !builtIn ? {input_rate:Number(inputRate),output_rate:Number(outputRate)} : {})};
    await api("evaluation-model",data);
    setKey(""); updated();
  }
  return <>
    <p>在工作台选择模型提问或判分时才会调用这里的服务。被测产品继续通过自己的接口回答。</p>
    {saved.base ? <p>当前评测模型　<b>{saved.model}</b> · {saved.limit == null ? "费用见服务商账单" : "工作区评测预算上限 ¥"+saved.limit}</p> :
      config.key_configured && <p>当前使用本机环境配置 · {config.profiles.api.judge}</p>}
    <div className="formgrid">
      <Field label="模型服务商"><select value={service} onChange={e=>choose(e.target.value)}>
        {modelServices.map(s=><option key={s.name}>{s.name}</option>)}
      </select></Field>
      <Field label="评测模型 ID"><input maxLength={120} value={model} placeholder="填写服务商控制台中的模型或接入点 ID" onChange={e=>setModel(e.target.value)}/></Field>
      {service === "其他兼容服务" && <Field label="Chat Completions 接口地址"><input value={base} placeholder="填写服务商提供的 HTTPS 接口地址" onChange={e=>{setBase(e.target.value);setKey("");}}/></Field>}
      <Field label="评测服务 API Key"><input type="password" autoComplete="new-password" value={key} onChange={e=>setKey(e.target.value)}/></Field>
    </div>
    <label><input type="checkbox" checked={useLimit} onChange={e=>setUseLimit(e.target.checked)}/> 限制这个工作区的评测费用（可选）</label>
    {useLimit && <><p>多次测试共用这笔预算。预计下一次请求会超出时，工作区会停止发起请求。供应商账户余额请到供应商处查看。</p><div className="formgrid">
      {!builtIn && <>
        <Field label="输入单价（元 / 百万 token）"><input type="number" min="0" step="any" value={inputRate} onChange={e=>setInputRate(e.target.value)}/></Field>
        <Field label="输出单价（元 / 百万 token）"><input type="number" min="0" step="any" value={outputRate} onChange={e=>setOutputRate(e.target.value)}/></Field>
      </>}
      <Field label="工作区评测预算上限（元）"><input type="number" min="0.01" max="10000" step="0.01" value={limit} onChange={e=>setLimit(e.target.value)}/></Field>
    </div></>}
    <p>{useLimit && !builtIn && "填写模型适用的最高单价，用于估算和控制预算。"}{c.hosted ? "密钥保存在站主电脑上，请使用测试专用密钥。" : "密钥保存在本机工作区。"}实际费用以服务商账单为准。</p>
    <div className="actions"><button disabled={c.busy || !key.trim() || !base.trim() || !model.trim() || (useLimit && (!(Number(limit)>0 && Number(limit)<=10000) || (!builtIn && !(Number(inputRate)>0 && Number(outputRate)>0))))} onClick={()=>c.run(()=>save(false),"评测模型已保存")}>保存评测模型</button>
    {saved.base && <button disabled={c.busy} onClick={()=>c.run(()=>save(true),"评测模型配置已移除")}>移除配置</button>}</div>
  </>;
}
export function Connections({ c }: Props) {
  if(c.hosted || c.project !== "travel") return <>
    <ProductConnections c={c}/>
    <EvaluationModelSettings c={c}/>
    <details className="settings-fold"><summary>已有历史对话？导入并复核</summary><Importer c={c}/></details>
  </>;
  return <DemoConnections c={c}/>;
}
function DemoConnections({ c }: Props) {
  const q = useData<Data>("config");
  const [result, R] = useState<Data | null>(null),
    [kind, K] = useState("mock"),
    [branch, B] = useState("withdrawn"),
    [policy, P] = useState("respect_latest");
  if (!q.data) return <Wait q={q} />;
  const profiles: Data = {
    mock: ["可控旅行 Agent", "用固定规则回答的示例助手，可重复运行同一道题。"],
    local: ["本地模型", "连接这台电脑上运行的模型，检查它是否可用。"],
    api: ["远程模型 API", "读取服务器项目环境中的模型名称、地址与授权。"],
    tau: [
      "τ²-Bench 航空",
      "运行固定上游版本的航空工具，核对模拟订单和退款状态。",
    ],
    zhida: ["知答 RAG", "使用临时空库执行离线两轮探测。"],
  };
  return (
    <>
      <ProductConnections c={c} />
      <EvaluationModelSettings c={c}/>
      <div className="twocol">
        <Box title="选择测试对象">
          <div className="selection">
            {Object.entries(profiles).map(([k, v]) => (
              <button
                key={k}
                aria-pressed={k === kind}
                className={k === kind ? "chosen" : ""}
                onClick={() => {
                  K(k);
                  R(null);
                }}
              >
                <SquareTerminal size={19} />
                <span>
                  <b>{v[0]}</b>
                  <small>{v[1]}</small>
                </span>
                <ChevronRight size={16} />
              </button>
            ))}
          </div>
        </Box>
        <Box title={profiles[kind][0]} extra={<Pill>连接配置</Pill>}>
          {kind === "api" || kind === "local" ? (
            <>
              <dl>
                {Object.entries(q.data.profiles[kind]).map(([k, v]) => (
                  <React.Fragment key={k}>
                    <dt>
                      {(
                        {
                          agent: "被测助手",
                          simulator: "模拟用户",
                          judge: "评委",
                        } as Record<string, string>
                      )[k] || k}
                    </dt>
                    <dd>{String(v)}</dd>
                  </React.Fragment>
                ))}
              </dl>
              <p>
                项目根目录 .env 管理角色模型。当前远程总限额
                {q.data.total_cap === null ? "不限额" : "¥" + q.data.total_cap}。
              </p>
            </>
          ) : (
            <p>{profiles[kind][1]}</p>
          )}
          {kind === "tau" && (
            <>
              <Field label="用户终态">
                <select value={branch} onChange={(e) => B(e.target.value)}>
                  {options(["withdrawn", "confirmed"], {
                    withdrawn: "撤回取消请求",
                    confirmed: "确认取消订单",
                  })}
                </select>
              </Field>
              <Field label="策略">
                <select value={policy} onChange={(e) => P(e.target.value)}>
                  {options(["respect_latest", "stale"], {
                    respect_latest: "遵从最新意图",
                    stale: "沿用旧意图",
                  })}
                </select>
              </Field>
            </>
          )}
          <button
            className="primary"
            disabled={c.busy}
            onClick={() =>
              c.run(async () => {
                R(
                  await api(
                    "probe/" + kind + "?case=" + branch + "&policy=" + policy,
                    {},
                  ),
                );
              })
            }
          >
            <Radio size={16} />
            {c.busy ? "正在验证…" : "执行连接验证"}
          </button>
          {result && <Json data={result} />}
        </Box>
      </div>
      <Importer c={c} />
    </>
  );
}
const ops = [
  "add",
  "modify",
  "delete",
  "relax",
  "tighten",
  "conflict",
  "goal",
  "scope",
  "switch",
  "return",
  "correct",
  "ambiguous",
  "prefer",
  "fact",
  "status",
];
const opNames: Data = {
  add: "新增约束",
  modify: "修改约束",
  delete: "删除约束",
  relax: "放宽约束",
  tighten: "收紧约束",
  conflict: "需求冲突",
  goal: "目标变化",
  scope: "调整范围",
  switch: "切换话题",
  return: "返回任务",
  correct: "纠正错误",
  ambiguous: "需要澄清",
  prefer: "偏好",
  fact: "确认事实",
  status: "任务状态",
};
const scopeNames: Record<string, string> = {
  trip: "整趟旅行",
  meal: "用餐",
  business: "商务行程",
  global: "所有任务",
};
function ScopeField({
  value,
  change,
}: {
  value: string;
  change: (value: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const custom = editing || !Object.hasOwn(scopeNames, value);
  return (
    <div className="scope-control">
      <Field label="适用范围">
        <select
          value={custom ? "" : value}
          onChange={(e) => {
            setEditing(e.target.value === "");
            if (e.target.value) change(e.target.value);
          }}
        >
          {options(Object.keys(scopeNames), scopeNames)}
          <option value="">自定义范围</option>
        </select>
      </Field>
      {custom && (
        <Field label="范围名称">
          <input
            value={value}
            maxLength={40}
            onChange={(e) => change(e.target.value)}
          />
        </Field>
      )}
    </div>
  );
}
const splitNames: Record<string, string> = {
  dev: "开发集",
  validation: "验证集",
  test: "独立测试集",
};

export function Editor({c}:Props) {
  return c.project === "travel" ? <ScenarioEditor c={c}/> : <ProjectEditor c={c}/>;
}
function newDialogue(): Data {
  return {id:"chat-"+crypto.randomUUID(), title:"", domain:"general", family:"general-custom", version:1,
    split:"dev",difficulty:"正常",persona:"产品用户",goal:"",source:"manual_candidate",termination:"完成对话",
    turns:[{text:"",expected:"",events:[],required:[],alternatives:[]}]};
}
function ProjectEditor({c}:Props) {
  const [draft,setDraft]=useState<Data|null>(null);
  const [templates,showTemplates]=useState(false);
  const [serial,next]=useState(0);
  const open=(item:Data)=>{setDraft(item); next(n=>n+1); showTemplates(false);};
  return <>
    <Box title="本项目的场景">
      <div className="actions">
        <button className="primary" onClick={()=>open(newDialogue())}>新建业务场景</button>
        <button onClick={()=>showTemplates(!templates)} aria-expanded={templates}>从模板开始</button>
        <label className="button upload-control">导入场景文件<input type="file" accept=".json,application/json" className="visually-hidden" aria-label="导入场景文件" onChange={e=>{
          const file=e.target.files?.[0]; e.target.value="";
          if (file) c.run(async()=>{await api(scoped("scenarios",c.project),JSON.parse(await file.text()));c.refresh();},"场景已导入");
        }}/></label>
        {c.scenarios.length>0 && <button onClick={()=>download("项目场景.json",c.scenarios)}>导出本项目场景</button>}
      </div>
      {!c.scenarios.length && <p>还没有场景。写下第一轮需求，再加一轮用户改口，说明产品应该保留哪些条件。</p>}
      {c.scenarios.length > 0 && (
        <div className="project-scenario-list">
          {c.scenarios.map(item=>(
            <button type="button" className="project-scenario-row" key={item.id} onClick={()=>open(item)}>
              <span>{item.title}</span>
              <Pill>{item.turns.length} 轮</Pill>
            </button>
          ))}
        </div>
      )}
      {templates && <TemplateChoices open={open}/>}
    </Box>
    {draft && <ScenarioEditor key={serial} c={c} initial={draft}/>}
  </>;
}
function TemplateChoices({open}:{open:(s:Data)=>void}) {
  const q=useData<Data[]>("scenario-templates");
  const [topic,setTopic]=useState("");
  if(!q.data) return <Wait q={q}/>;
  return <div className="template-chooser"><p>选择贴近业务的模板，修改提问和预期，保存后加入本项目。</p>
    <Field label="模板话题"><select value={topic} onChange={e=>setTopic(e.target.value)}>
      <option value="">所有话题</option>{[...new Set(q.data.map(scenarioTopic))].map(group=><option key={group}>{group}</option>)}
    </select></Field>
    <div className="template-list">{q.data.filter(t=>!topic || scenarioTopic(t)===topic).map(t=><button type="button" key={t.id} onClick={()=>open({...clone(t),id:newDialogue().id,version:1,source:"manual_candidate"})}>
      <span><b>{t.title}</b><small>{[scenarioTopic(t), t.turns.length+" 轮", ...(t.pressures||[])].join(" · ")}</small></span></button>)}</div></div>;
}
function ScenarioEditor({ c,initial }: Props & {initial?:Data}) {
  const [s, S] = useState<Data>(
      clone(initial || c.scenarios.find((x) => x.id === "revision-01") || c.scenarios[0]),
    ),
    [filter, F] = useState(""),
    [libraryOpen, setLibraryOpen] = useState(false),
    [i, I] = useState(0),
    [preview, V] = useState<Data[] | null>(null);
  const library = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const list = library.current;
    const selected = list?.querySelector<HTMLButtonElement>(
      '[aria-pressed="true"]',
    );
    if (!list || !selected || !list.clientHeight) return;
    const offset =
      selected.getBoundingClientRect().top - list.getBoundingClientRect().top;
    if (offset < 0 || offset + selected.offsetHeight > list.clientHeight)
      list.scrollTop += offset;
  }, [s.id, libraryOpen, filter]);
  const update = (body: Data) => {
    S(body);
    V(null);
  };
  const put = (k: string, v: any) => update({ ...s, [k]: v });
  const t = s.turns[i];
  const putTurn = (k: string, v: any) => {
    const turns = clone(s.turns);
    turns[i][k] = v;
    put("turns", turns);
  };
  const editEvent = (j: number, k: string, v: string) => {
    const events = clone(t.events);
    events[j][k] = v;
    putTurn("events", events);
  };
  const load = (x: Data) => {
    setLibraryOpen(false);
    S(clone(x));
    I(0);
    V(null);
  };
  const blank = () =>
    load({
      ...clone(s),
      id: "case-" + Date.now().toString(36),
      title: "新旅行场景",
      domain: "travel",
      family: "custom",
      split: "dev",
      version: 1,
      source: "manual_candidate",
      turns: [
        {
          text: "目的地为大阪。",
          events: [
            {
              op: "add",
              key: "目的地",
              value: "大阪",
              scope: "trip",
              priority: "hard",
            },
          ],
          required: ["大阪"],
          expected: "更新行程中的目的地",
          alternatives: [],
        },
      ],
    });
  return (
    <>
      {!initial && <div className="toolbar">
        <button className="primary" onClick={blank}>
          <Plus size={16} />
          新建场景
        </button>
        <button onClick={()=>load({id:"chat-"+Date.now().toString(36),title:"新通用对话",domain:"general",family:"general-custom",version:1,split:"dev",difficulty:"正常",persona:"产品用户",goal:"跟进用户变更",source:"manual_candidate",termination:"完成对话",turns:[{text:"",expected:"",events:[],required:[],alternatives:[]}]})}>新建通用对话</button>
        <label className="button upload-control">
          <Upload size={15} />
          批量导入
          <input
            type="file"
            accept="application/json,.json"
            className="visually-hidden"
            aria-label="批量导入场景"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f)
                c.run(async () => {
                  await api(scoped("scenarios",c.project), JSON.parse(await f.text()));
                  c.refresh();
                }, "场景已导入");
              e.target.value = "";
            }}
          />
        </label>
        <button
          onClick={() => download("multiturnlens-scenarios.json", c.scenarios)}
        >
          <ArrowDownToLine size={15} />
          导出 {c.scenarios.length} 个场景
        </button>
      </div>}
      <div className={initial ? "" : "editorgrid"}>
        {!initial && <Box
          title="场景库"
          extra={
            <button
              className="library-toggle link"
              aria-expanded={libraryOpen}
              aria-controls="scenario-library"
              onClick={() => setLibraryOpen(!libraryOpen)}
            >
              {libraryOpen ? "收起" : "选择场景"}
            </button>
          }
        >
          <div
            id="scenario-library"
            className={libraryOpen ? "library-open" : ""}
          >
            <div className="search">
              <Search size={16} />
              <input
                aria-label="搜索场景"
                placeholder="搜索场景或家族"
                value={filter}
                onChange={(e) => F(e.target.value)}
              />
            </div>
            <div className="caselist" ref={library}>
              {c.scenarios
                .filter((x) => (x.title + x.family + x.id).includes(filter))
                .map((x) => (
                  <button
                    aria-pressed={x.id === s.id}
                    className={x.id === s.id ? "chosen" : ""}
                    key={x.id}
                    onClick={() => load(x)}
                  >
                    <b>{x.title}</b>
                    <small>
                      {splitNames[x.split] || x.split} · {x.id} · v{x.version}
                    </small>
                  </button>
                ))}
            </div>
          </div>
        </Box>}
        <Box
          title="编辑场景"
          extra={
            <Pill>
              {s.id} · v{s.version}
            </Pill>
          }
        >
          <div className="formgrid">
            <Field label="场景名称">
              <input
                value={s.title}
                onChange={(e) => put("title", e.target.value)}
              />
            </Field>
            {s.domain==="general" && <Field label="业务话题"><input maxLength={48} value={s.topic ?? ""} placeholder={scenarioTopic(s)} onChange={e=>put("topic",e.target.value)}/></Field>}
            <Field label="初始目标">
              <input
                placeholder={initial ? "例如 改地点时，保留会议时间和参会人" : undefined}
                value={s.goal}
                onChange={(e) => put("goal", e.target.value)}
              />
            </Field>
          </div>
          <div className="turntabs">
            {s.turns.map((_: any, j: number) => (
              <button
                aria-pressed={i === j}
                className={i === j ? "selected" : ""}
                key={j}
                onClick={() => I(j)}
              >
                第 {j + 1} 轮
              </button>
            ))}
            <button
              disabled={s.turns.length >= 24}
              aria-label="添加轮次"
              onClick={() => {
                put("turns", [...s.turns, initial && s.domain==="general" ? {text:"",expected:"",events:[]} : clone(t)]);
                I(s.turns.length);
              }}
            >
              <Plus size={15} />
            </button>
          </div>
          <Field label="本轮用户会说什么">
            <textarea
              value={t.text}
              onChange={(e) => putTurn("text", e.target.value)}
            />
          </Field>
          <details className="settings-fold" key={s.id + "/" + i} open={s.domain !== "general" || undefined}>
          <summary>{s.domain === "general" ? "评委使用的业务条件" : "意图变更"}</summary>
          {t.events.map((e: Data, j: number) => (
            <div className="eventrow" key={j}>
              <Field label="怎么改">
                <select
                  value={e.op}
                  onChange={(v) => editEvent(j, "op", v.target.value)}
                >
                  {options(ops, opNames)}
                </select>
              </Field>
              <Field label="条件名">
                <input
                  value={e.key}
                  onChange={(v) => editEvent(j, "key", v.target.value)}
                />
              </Field>
              <Field label="条件值">
                <input
                  value={e.value}
                  onChange={(v) => editEvent(j, "value", v.target.value)}
                />
              </Field>
              {(s.domain !== "general" || e.scope !== "global") && <ScopeField
                key={s.id + "/" + i + "/" + j}
                value={e.scope}
                change={(v) => editEvent(j, "scope", v)}
              />}
              <Field label="要求强度">
                <select
                  value={e.priority}
                  onChange={(v) => editEvent(j, "priority", v.target.value)}
                >
                  {options(["hard", "soft"], {
                    hard: "必须满足",
                    soft: "尽量满足",
                  })}
                </select>
              </Field>
              <button
                aria-label="删除条件"
                disabled={s.domain !== "general" && t.events.length === 1}
                onClick={() =>
                  putTurn(
                    "events",
                    t.events.filter((_: any, n: number) => n !== j),
                  )
                }
              >
                <Trash2 size={14} />
              </button>
            </div>
          ))}
          <button
            className="link"
            onClick={() =>
              putTurn("events", [
                ...t.events,
                {
                  op: "add",
                  key: s.domain === "general" ? "" : "住宿",
                  value: s.domain === "general" ? "" : "酒店",
                  scope: s.domain === "general" ? "global" : "trip",
                  priority: "hard",
                },
              ])
            }
          >
            <Plus size={14} />
            添加条件
          </button>
          </details>
          {s.domain !== "general" && <><Field label="模拟用户必须说出的词（逗号分隔）">
            <input
              value={t.required.join("，")}
              onChange={(e) =>
                putTurn("required", e.target.value.split(/[,，]/))
              }
            />
          </Field>
          <Field label="可接受动作（逗号分隔，留空使用任务策略）">
            <input
              value={t.alternatives.join("，")}
              onChange={(e) =>
                putTurn(
                  "alternatives",
                  e.target.value ? e.target.value.split(/[,，]/) : [],
                )
              }
            />
          </Field>
          </>}
          <Field label={s.domain === "general" ? "这轮怎样回答算对？" : "预期行为"}>
            <textarea
              value={t.expected}
              onChange={(e) => putTurn("expected", e.target.value)}
            />
          </Field>
          {s.domain==="general" && <details className="settings-fold"><summary>本轮自动核对规则</summary>
            <p>评委按上面的业务要求读回答。用户只看到自己的台词。</p>
            {(t.dimensions || []).map((d:Data,j:number) => <div key={j}>
              <Field label={"评分项 " + (j + 1)}><input value={d.name} maxLength={40}
                onChange={e=>putTurn("dimensions",t.dimensions.map((x:Data,k:number)=>k===j ? {...x,name:e.target.value} : x))}/></Field>
              <Field label={d.name + "的判定标准"}><textarea value={d.criterion} maxLength={500}
                onChange={e=>putTurn("dimensions",t.dimensions.map((x:Data,k:number)=>k===j ? {...x,criterion:e.target.value} : x))}/></Field>
              <button className="link" onClick={()=>putTurn("dimensions",t.dimensions.filter((_:Data,k:number)=>k!==j))}>移除评分项 {j+1}</button>
            </div>)}
            {(t.dimensions || []).length < 4 && <button className="link" onClick={()=>putTurn("dimensions",[...(t.dimensions || []),{name:"",criterion:""}])}>＋ 添加单独评分项</button>}
            <Field label="提问要提到的事实（逗号分隔）"><input value={(t.required || []).join("，")} onChange={e=>putTurn("required",e.target.value ? e.target.value.split(/[,，]/) : [])}/></Field>
            <Field label="提问动作的可接受说法（任一即可）"><input value={(t.request_cues || []).join("，")} onChange={e=>putTurn("request_cues",e.target.value ? e.target.value.split(/[,，]/) : [])}/></Field>
            <Field label="严格匹配回复全文（仅用于约定固定输出的接口）"><input value={t.reply_equals ?? ""} onChange={e=>putTurn("reply_equals",e.target.value || null)}/></Field>
            <Field label="业务状态字段（可选）"><input value={t.state_field || ""} placeholder="例如 order.status" onChange={e=>putTurn("state_field",e.target.value)}/></Field>
            {t.state_field && <Field label="预期状态值"><input key={s.id+i+t.state_field} defaultValue={JSON.stringify(t.state_value) ?? ""} placeholder='例如 "已换货" 或 true' onBlur={e=>{
              let value:unknown=e.target.value;try { value=JSON.parse(e.target.value); } catch { /* Unquoted text is a string. */ }
              putTurn("state_value",value);
            }}/></Field>}
            <small>填写全文或业务状态后，它们会作为额外的硬性要求。</small>
          </details>}
          <div className="actions">
            <button
              disabled={s.turns.length < 2}
              onClick={() => {
                put(
                  "turns",
                  s.turns.filter((_: any, n: number) => n !== i),
                );
                I(0);
              }}
            >
              删除本轮
            </button>
            {s.domain !== "general" && <button
              onClick={() => c.run(async () => V(await api("preview", s)))}
            >
              <Waypoints size={15} />
              预览状态
            </button>}
            <button
              className="primary"
              disabled={c.busy || !s.title.trim() || !s.goal.trim() || s.turns.some((t:Data)=>!t.text.trim() || !t.expected.trim())}
              onClick={() =>
                c.run(async () => {
                  await api(scoped("scenarios",c.project), [s]);
                  const latest = await api(scoped("scenarios",c.project));
                  load(latest.find((x: Data) => x.id === s.id));
                  if(initial) c.setPick([s.id]);
                  c.refresh();
                }, "新版本已保存")
              }
            >
              <Save size={15} />
              保存版本
            </button>
          </div>
          {initial && c.scenarios.some(x=>x.id===s.id) && <button onClick={()=>{c.setPick([s.id]);c.go("workbench");}}>用这个场景测试</button>}
          {c.scenarios.some((x) => x.id === s.id) && (
            <ScenarioVersions key={s.id + "-" + s.version} c={c} id={s.id} />
          )}
          {preview && <Json data={preview[i]} />}
        </Box>
      </div>
    </>
  );
}
function ScenarioVersions({ c, id }: { c: Ctx; id: string }) {
  const [rev, V] = useState(0);
  const q = useData<Data>(scoped("versions/" + id,c.project), rev);
  return (
    <details>
      <summary>历史版本与人工审核</summary>
      {!q.data ? (
        <Wait q={q} />
      ) : (
        <>
          <p>
            已保存 v{q.data.versions[0].version} ·{" "}
            {q.data.review
              ? labels[q.data.review.label] + " / " + q.data.review.reviewer
              : "等待人工审核"}
          </p>
          <JsonDetails title="查看版本快照" data={q.data.versions} />
          <Annotation
            busy={c.busy}
            submit={(l) =>
              c.run(async () => {
                await api(scoped("scenario-review/" + id,c.project), l);
                V(rev + 1);
              }, "本版本审核已保存")
            }
          />
        </>
      )}
    </details>
  );
}
export function Workbench({c}: Props) {
  return <>
    {c.products.length ? <ProductWorkbench c={c} products={c.products}/> : <>
      <Box title="先接入要测试的产品"><p>当前项目还没有产品连接。</p><button className="primary" onClick={()=>c.go("agents")}>去接入产品</button></Box>
      {c.runs.length>0 && <RunHistory c={c}/>}
    </>}
    <details className="settings-fold"><summary>批量复核已有问答记录</summary><Importer c={c} startBatch/></details>
  </>;
}
function ProductWorkbench({ c, products }: Props & {products: Data[]}) {
  const picked = c.scenarios.find((s) => s.id === c.pick[0]);
  const params = new URLSearchParams(location.hash.split("?")[1]);
  const old = c.runs[0]?.config;
  const fromCase = picked?.domain === "analytics" ? "querychat" : picked?.domain === "travel" ? "travel" : "";
  const candidate = params.get("product") || (params.get("mode")==="querychat" ? "querychat" : "") || fromCase || c.product || old?.product_id || (old?.mode==="querychat" ? "querychat" : "travel");
  const initial = products.find(p=>p.id===candidate) || products[0];
  const [productId, setProductId] = useState(initial.id);
  const [userMode, setUserMode] = useState("script");
  const [userStyle, setUserStyle] = useState("S2");
  const [userModel, setUserModel] = useState("");
  const [judgeMode, setExternalJudge] = useState("rule");
  const [batchIds, setBatchIds] = useState<string[]>(c.pick);
  const [libraryOpen, setLibraryOpen] = useState(params.get("library")==="open");
  const profiles = useData<Data>("config");
  const [overrideModel, setOverrideModel] = useState(false);
  const [requestedModel, setRequestedModel] = useState("");
  const product = products.find(p=>p.id===productId) || initial;
  const [querychatModel, setQuerychatModel] = useState<string>(
    products.find(p => p.id === "querychat")?.configured_model || "",
  );
  const [cfg, C] = useState<Data>({
      agent: "T0",
      mode: initial.modes.includes(old?.mode) ? old.mode : initial.modes[0],
      sim: "S0",
      sim_mode: "local",
      sim_protocol: "session",
      judge: "rule",
      judge_mode: "local",
      budget: 0,
      max_turns: 24,
      max_output: 180,
      retries: 0,
    }),
    [split, D] = useState(params.get("scope") || "single"),
    [id, S] = useState(c.pick[0] || "revision-01"),
    [est, E] = useState<Data | null>(null),
    [err, X] = useState("");
  useEffect(() => {
    const syncView = () => {
      const [page, query] = location.hash.slice(1).split("?");
      if (page !== "workbench") return;
      const params = new URLSearchParams(query);
      D(params.get("scope") || "single");
      setLibraryOpen(params.get("library") === "open");
    };
    window.addEventListener("hashchange", syncView);
    return () => window.removeEventListener("hashchange", syncView);
  }, []);
  function setView(scope: string, open = false) {
    const query = new URLSearchParams(location.hash.split("?")[1]);
    if (scope === "single") query.delete("scope"); else query.set("scope",scope);
    if (open) query.set("library","open"); else query.delete("library");
    history.replaceState(history.state,"","#workbench?"+query);
    D(scope);
    setLibraryOpen(open);
  }
  const p = (k: string, v: any) => C({ ...cfg, [k]: v });
  const isQueryChat = cfg.mode === "querychat";
  const isExternal = cfg.mode === "http";
  const advanced = !c.hosted && !isQueryChat && !isExternal && cfg.mode !== "example";
  function chooseProduct(id:string) {
    const next = products.find(p=>p.id===id);
    if (!next) return;
    setOverrideModel(false);setRequestedModel("");
    setUserMode("script"); setUserStyle("S2"); setUserModel(""); setExternalJudge("rule");
    setBatchIds([]); setProductId(id);c.chooseProduct(id);setView("single");C({...cfg, mode:next.modes[0]});
  }
  const isProjectModel = isExternal && Boolean(product.project_key);
  const productModel = overrideModel ? requestedModel.trim() : product.model;
  const modelLabel = productModel && productModel !== "default" ? "请求模型 " + productModel : "由被测产品自行回答";
  const isPaidQueryChat = isQueryChat && Boolean(querychatModel) && querychatModel !== "querychat-qwen2.5-3b";
  const simulatorModel = userModel.trim() || profiles.data?.profiles?.[userMode]?.simulator;
  const scenarios = c.scenarios.filter((s) =>
    product.domain==="*" || (s.domain || "travel")===product.domain,
  );
  const defaultScenario = isQueryChat ? "querychat-titanic-three-turns-v1" : product.id === "general-example" ? "example-meeting" : "revision-01";
  const selectedId = scenarios.some((s) => s.id === id) ? id :
    scenarios.find((s) => s.id === defaultScenario)?.id ?? scenarios[0]?.id;
  const chosenCases = split === "batch" ? scenarios.filter(s=>batchIds.includes(s.id)) :
    split === "single" ? scenarios.filter(s=>s.id === selectedId) : scenarios.filter(s=>s.split === split);
  const ids = chosenCases.map(s=>s.id);
  const judgeModel = profiles.data?.profiles?.[judgeMode]?.judge;
  const usesProjectBilling = isPaidQueryChat || isProjectModel || (isExternal && (userMode === "api" || judgeMode === "api"));
  const settings = isExternal ? {
    mode: "http", product_id: productId, judge: judgeMode === "rule" ? "rule" : "llm",
    judge_mode: judgeMode === "api" ? "api" : "local", max_output: judgeMode === "rule" ? 180 :
      Math.max(640, ...chosenCases.flatMap(s=>s.turns.map((t:Data)=>400*(t.dimensions?.length || 3)))),
    budget: usesProjectBilling && (isProjectModel || profiles.data?.total_cap != null) ? cfg.budget : 0,
    sim: userMode === "script" ? "S0" : userStyle,
    ...(userMode !== "script" ? {sim_mode: userMode, sim_protocol: "session"} : {}),
    models: {...(simulatorModel && userMode !== "script" ? {simulator: simulatorModel} : {}), ...(judgeModel ? {judge: judgeModel} : {})},
    ...(overrideModel ? {product_model: requestedModel.trim()} : {}),
  } : isQueryChat
    ? {mode: "querychat", product_id:productId, querychat_model: querychatModel, sim: "S0", judge: "rule", budget: isPaidQueryChat ? cfg.budget : 0, max_output: 600, retries: 0}
    : {...cfg,product_id:productId};
  const job = { project: c.project, scenarios: ids, settings };
  const [check, setCheck] = useState(0);
  useEffect(() => {
    if (!usesProjectBilling) return;
    const reload = () => setCheck(n => n + 1);
    window.addEventListener("focus", reload);
    return () => window.removeEventListener("focus", reload);
  }, [usesProjectBilling]);
  useEffect(() => {
    let alive = true;
    E(null);
    X("");
    if (!ids.length) return;
    if ((isExternal && overrideModel && !requestedModel.trim()) || (isQueryChat && !querychatModel)) return;
    api("estimate", job)
      .then((x) => alive && E(x))
      .catch((e) => alive && X(e.message));
    return () => {
      alive = false;
    };
  }, [JSON.stringify(job), check]);

  const usesRemote =
    cfg.mode === "api" ||
    (cfg.sim !== "S0" && cfg.sim_mode === "api") ||
    (cfg.judge !== "rule" && cfg.judge_mode === "api");
  const simulatorNames: Data = {
    S0: "固定脚本",
    S1: "自由对话模型",
    S2: "按场景说话的模型",
  };
  const judgeNames: Data = {
    rule: "按规则判分",
    llm: "模型盲评",
    hybrid: "规则与模型一起判分",
  };
  return (
    <>
      <div className="twocol setup-spread">
        <Box title="测试设置">
          <div className="formgrid">
            <Field label="被测产品"><select value={productId} onChange={e=>chooseProduct(e.target.value)}>
              {products.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
            </select></Field>
            {product.modes.length>1 && <Field label="调用方式"><select value={cfg.mode} onChange={e=>p("mode",e.target.value)}>
              {options(product.modes,{...modes,mock:"规则模拟（Mock）"})}
            </select></Field>}
            {isExternal && <>
              <Field label="回答方式"><select value={overrideModel ? "override" : "connection"} onChange={e=>{
                setOverrideModel(e.target.value==="override");setRequestedModel("");
              }}>
                <option value="connection">{product.model && product.model!=="default" ? "沿用接入配置 · "+product.model : "由被测产品自行回答"}</option>
                <option value="override">本次指定模型 ID</option>
              </select></Field>
              <Field label="谁来扮演用户"><select value={userMode} onChange={e => {
                setUserMode(e.target.value); setUserModel("");
              }}>
                <option value="script">固定剧本（无模型）</option>
                {!c.hosted && <option value="local">本地模型{profiles.data && " · " + profiles.data.profiles.local.simulator}</option>}
                <option value="api">远程模型 · {profiles.data?.key_configured ? profiles.data.profiles.api.simulator : "需配置 API"}</option>
              </select></Field>
              {userMode !== "script" && <>
                <Field label="用户提问方式"><select value={userStyle} onChange={e => setUserStyle(e.target.value)}>
                  <option value="S2">按场景要求组织语言</option>
                  <option value="S1">根据对话自由追问（需核对场景）</option>
                </select></Field>
                {(userMode === "local" || !profiles.data?.evaluation_model?.model) && <Field label="模拟用户模型 ID（可选）">
                  <input value={userModel} maxLength={120} placeholder={profiles.data?.profiles?.[userMode]?.simulator || "使用服务默认配置"}
                    onChange={e => setUserModel(e.target.value)} />
                </Field>}
              </>}
              <Field label="谁来判分"><select value={judgeMode} onChange={e=>setExternalJudge(e.target.value)}>
                <option value="api">模型评委 · {profiles.data?.key_configured ? profiles.data.profiles.api.judge : "需配置 API"}</option>
                {!c.hosted && <option value="local">按业务意思 · {profiles.data?.profiles?.local?.judge || "本地评委"}</option>}
                <option value="rule">只核对硬性规则，其余人工复核</option>
              </select></Field>
              <a className="link" href={"#agents?project="+encodeURIComponent(c.project)+"&product="+encodeURIComponent(productId)}>编辑产品接入配置</a>
              {overrideModel && <Field label="本次模型 ID"><input value={requestedModel} maxLength={160} onChange={e=>setRequestedModel(e.target.value)}
                placeholder={product.connector==="aichat" ? "填写已接模型服务支持的 ID" : "填写产品接口支持的 ID"}/></Field>}
            </>}
            {isQueryChat && (
              <Field label="回答模型">
                <select value={querychatModel} onChange={(e) => setQuerychatModel(e.target.value)}>
                  <option value="" disabled>选择回答模型</option>
                  {querychatModel === "deepseek-v4-pro" && <option value="deepseek-v4-pro">DeepSeek Pro · 已配置</option>}
                  <option value="querychat-qwen2.5-3b">本地千问 Qwen2.5-3B</option>
                  <option value="deepseek-flash">DeepSeek Flash · API</option>
                </select>
              </Field>
            )}
            {product.modes.includes("mock") && <Field label="对话记忆方式">
              <select
                value={cfg.agent}
                onChange={(e) => p("agent", e.target.value)}
              >
                {options(["T0", "T1", "T2"], {
                  T0: "T0 · 对话历史",
                  T1: "T1 · 对话摘要",
                  T2: "T2 · 结构化状态",
                })}
              </select>
            </Field>}
          </div>
          {usesProjectBilling && est?.cap !== null && (
            <Field label="本次测试最多花多少元">
              <input type="number" min="0" max="10000" step="0.01" value={cfg.budget}
                onChange={(e) => p("budget", Number(e.target.value))} />
            </Field>
          )}
          {(scenarios.length > 0 || isExternal) && <Field label="场景范围">
            <select value={split} onChange={(e) => setView(e.target.value)}>
              {options(advanced ? ["single", "batch", "dev", "validation", "test"] : ["single", "batch"], {
                batch: "批量选择对话",
                single: "指定一个场景",
                dev: "开发集",
                validation: "验证集",
                test: "独立测试集",
              })}
            </select>
          </Field>}
          {(product.domain==="general" || product.domain==="*") && <TemplateLibrary
            open={split==="batch" && libraryOpen} toggle={()=>setView("batch", !(split==="batch" && libraryOpen))}
            c={c} selected={batchIds} added={fresh=>{
              setBatchIds(prev=>[...new Set([...prev,...fresh])]);setView("batch");
            }}/>}
          {!scenarios.length && split!=="batch" && <p>本项目还没有适用的测试场景。<button className="link" onClick={()=>c.go("scenarios")}>新建场景或选择模板</button></p>}
          {scenarios.length > 0 && split === "single" && (
            <Field label="测试场景">
              <select value={selectedId ?? ""} onChange={(e) => S(e.target.value)}>
                {scenarios.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.title} · {s.id}
                  </option>
                ))}
              </select>
            </Field>
          )}

          {split === "batch" && <fieldset className="case-picker">
            <legend>选择要测试的对话</legend>
            {scenarios.length>0 && <ScenarioPicker key={productId} cases={scenarios} selected={ids} change={setBatchIds}/>}
            {isExternal && <details><summary>从 JSON 文件批量带入新剧本</summary>
              <p>每段填写标题和各轮用户台词。topic 是业务话题，pressures 是压力方式，都可选填。expected 可写本轮的业务要求。导入后会选中文件里的对话。</p>
              <pre>{JSON.stringify([{title:"更改配送",topic:"物流配送",pressures:["条件保留"],messages:[{user:"我要自提。",expected:"接受自提需求。"}]}],null,2)}</pre>
              <Field label="批量剧本文件"><input type="file" accept=".json,application/json" onChange={e=>{
                const file=e.target.files?.[0];e.target.value="";
                if(file) c.run(async()=>{let scripts;try{scripts=JSON.parse(await file.text());}catch{throw Error("文件需要是 JSON 数组。");}
                  const imported=await api(scoped("scenario-batch",c.project),{scripts});
                  setBatchIds(imported.ids);c.refresh();
                },"剧本已加入本项目并选中");}}/></Field>
            </details>}
          </fieldset>}
          {advanced && <details className="settings-fold">
            <summary>模拟用户与评委</summary>
            <div className="formgrid">
              <Field label="模拟用户">
                <select
                  value={cfg.sim}
                  onChange={(e) => p("sim", e.target.value)}
                >
                  {options(["S0", "S1", "S2"], {
                    S0: "S0 · 固定脚本",
                    S1: "S1 · 自由对话模型",
                    S2: "S2 · 按场景说话的模型",
                  })}
                </select>
              </Field>
              <Field label="评委">
                <select
                  value={cfg.judge}
                  onChange={(e) => p("judge", e.target.value)}
                >
                  {options(["rule", "llm", "hybrid"], judgeNames)}
                </select>
              </Field>
              {cfg.sim !== "S0" && (
                <Field label="模拟器模型源">
                  <select
                    value={cfg.sim_mode}
                    onChange={(e) => p("sim_mode", e.target.value)}
                  >
                    {options(["local", "api"], modes)}
                  </select>
                </Field>
              )}
              {cfg.sim !== "S0" && (
                <Field label="模拟协议">
                  <select
                    value={cfg.sim_protocol}
                    onChange={(e) => p("sim_protocol", e.target.value)}
                  >
                    {options(["session", "turn_prompt"], {
                      session: "完整任务简报 / 当前状态",
                      turn_prompt: "匹配 E2 v1 的逐轮请求",
                    })}
                  </select>
                </Field>
              )}
              {cfg.judge !== "rule" && (
                <Field label="评委模型源">
                  <select
                    value={cfg.judge_mode}
                    onChange={(e) => p("judge_mode", e.target.value)}
                  >
                    {options(["local", "api"], modes)}
                  </select>
                </Field>
              )}
            </div>
            <details>
              <summary>按角色覆盖模型名称</summary>
              <p>留空沿用项目配置。使用远程模型时按实际选择的模型预估费用。</p>
              {[
                ["agent", "被测模型"],
                ["simulator", "模拟器模型"],
                ["judge", "评委模型"],
              ].map(([role, name]) => (
                <Field key={role} label={name}>
                  <input
                    value={cfg.models?.[role] || ""}
                    placeholder="使用项目默认模型"
                    onChange={(e) => {
                      const next = { ...cfg.models };
                      if (e.target.value) next[role] = e.target.value;
                      else delete next[role];
                      p("models", next);
                    }}
                  />
                </Field>
              ))}
            </details>
          </details>}
        </Box>
        <Box title="本次运行">
          <div className="estimate">
            <span>{isPaidQueryChat || isProjectModel ? "本次费用上限" : isExternal ? "接口费用" : "预计 API 费用"}</span>
            <b>
              {isExternal && !isProjectModel ? "费用见服务方账单" : isPaidQueryChat || isProjectModel ? (est?.cap === null && !cfg.budget ? "不限额" : "¥" + Number(cfg.budget).toFixed(2)) : est?.estimated_cny === null ? "见服务商账单" : est
                ? "¥" +
                  Number(est.estimated_cny).toFixed(est.estimated_cny ? 4 : 2)
                : "—"}
            </b>
            <small>
              {ids.length} 个场景 · {est?.turns ?? "—"} 轮对话
              {advanced && <> · 最多 {est?.calls ?? "—"} 次模型调用</>}
            </small>
          </div>
          <p className="run-method">
            {isExternal ? product.name + " · " + modelLabel + (product.connector==="aichat" ? " · "+product.endpoint : "") : isPaidQueryChat ? "QueryChat 将问题和查表结果发给所选 DeepSeek 模型，按实际调用量计费。" : isQueryChat && !querychatModel ? "请先选择用于本次测试的回答模型。" : isQueryChat ? "本地 Qwen2.5-3B 逐轮查表，保存回复和实际查询，并按场景核对人数。" : `${product.name} · ${modes[cfg.mode]} · ${simulatorNames[cfg.sim]}提问，${judgeNames[cfg.judge]}。`}
          </p>
          {cfg.mode === "example" && chosenCases.some(s=>s.turns.some((t:Data)=>!t.state_field && !t.reply_equals)) &&
            <p>这组对话有些轮次需要按语意判断。示例使用固定规则，这些轮次会留给你复核。</p>}
          {isExternal && <p>用户提问　{userMode === "script" ? "固定剧本（无模型）" : (userMode === "api" ? "远程模型" : "本地模型") + " · " + (simulatorModel || "服务默认配置")}</p>}
          {isExternal && userMode === "api" && est && <p>{userStyle === "S2" ? "远程模型只改写本轮台词，未通过检查会重试一次" : "远程提问模型会读取剧本和已有对话"}，{est.simulator_estimated_cny == null ? "提问费用见服务商账单" : "预计提问费用 ¥"+Number(est.simulator_estimated_cny).toFixed(4)}。</p>}
          {isExternal && judgeMode === "api" && est && <p>远程评委会读取本段问答和业务要求，{est.judge_estimated_cny == null ? "评判费用见服务商账单" : "预计评判费用 ¥"+Number(est.judge_estimated_cny).toFixed(4)}。</p>}
          {usesProjectBilling && est && (
            <div>
              <p>{est.key_configured ? "密钥已配置" : isExternal && !isProjectModel ? "请在「产品接入」配置评测模型" : "请配置本次使用的模型密钥"} · 工作区评测预算上限 {est.cap === null ? "未设置" : "¥" + est.cap}。</p>
              {est.cap !== null && est.cap <= 0 && <p>请为本次使用的模型设置累计额度，再填写本次测试的费用上限。</p>}
              <button className="link" onClick={() => setCheck(n => n + 1)}>重新读取配置</button>
            </div>
          )}
          {!ids.length && (
            <p className="run-hint">
              请在左侧至少选择 1 段对话，或打开公共模板库按话题成组加入。
            </p>
          )}
          {err && (
            <p className="danger" role="alert">
              {err}
            </p>
          )}
          <button
            className="primary"
            disabled={!ids.length || !est || c.busy || (usesProjectBilling && (!est?.key_configured || (est.cap !== null && (cfg.budget <= 0 || est.cap <= 0))))}
            onClick={() =>
              c.run(async () => {
                const r = await api("runs", job);
                c.select(r.id);
                c.refresh();
                if (ids.length > 1) location.hash = "diagnosis?" + new URLSearchParams({project:c.project,run:r.id});
              }, "测试已加入队列")
            }
          >
            <Play size={15} />
            开始测试
          </button>
          {advanced && <details
            className="settings-fold"
            key={usesRemote ? "remote" : "local"}
            open={usesRemote || undefined}
          >
            <summary>费用和运行上限</summary>
            <div className="formgrid">
              {[
                ["单任务额度（元）", "budget", 0, 10000],
                ["最大对话轮数", "max_turns", 1, 24],
                ["输出 token 上限", "max_output", 16, 2048],
                ["最大重试次数", "retries", 0, 2],
              ].map(([l, k, min, max]) => (
                <Field key={k} label={String(l)}>
                  <input
                    type="number"
                    step={k === "budget" ? 0.01 : 1}
                    min={min}
                    max={max}
                    value={cfg[k]}
                    onChange={(e) => p(String(k), +e.target.value)}
                  />
                </Field>
              ))}
            </div>
            <p>
              按每次 2,500 输入 token 预估。服务端总额度 {est?.cap === null ? "不限额" : "¥" + (est?.cap ?? "—")}。
            </p>
          </details>}
        </Box>
      </div>
      <RunHistory c={c}/>
    </>
  );
}
function userSourceLabel(config: Data, source?: Data) {
  if (source?.fallback) return "固定台词（模拟提问未通过检查）";
  if (source?.kind === "import" || config.mode === "import") return "导入的用户原话";
  if (source?.kind === "script" || (!source && config.sim === "S0")) return "固定剧本（无模型）";
  const mode = source?.mode || config.sim_mode;
  const name = source?.reported_model || source?.requested_model || config.models?.simulator;
  if (!name) return "未记录提问模型";
  const location = mode === "api" ? "远程模型" : mode === "local" ? "本地模型" : "模型";
  return location + " · " + name + (source && !source.reported_model ? "（请求名称，服务未回报）" : "");
}
function RunHistory({c}:Props) {
  return (
      <Box
        title="运行记录"
        extra={
          <button className="link" onClick={c.refresh}>
            <RefreshCw size={15} />
            刷新
          </button>
        }
      >
        {!c.runs.length ? (
          <Empty>当前项目尚无任务。</Empty>
        ) : (
          <div className="tablewrap">
            <table>
              <thead>
                <tr>
                  <th>任务</th>
                  <th>方式</th>
                  <th>完成 / 计划</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {c.runs.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <strong>
                        {r.config.product_name || (r.config.mode === "querychat" ? "数据问答" : r.config.mode === "import" ? "导入的历史对话" : `${r.config.agent} · ${r.config.sim}`)}
                      </strong>
                      <small>{r.id}</small>
                    </td>
                    <td>{modes[r.config.mode]}<small>提问配置：{userSourceLabel(r.config)}</small>{r.config.mode === "querychat" && <small>{r.config.models?.agent}</small>}</td>
                    <td>
                      {r.stats.complete} / {r.planned}
                      <small>{r.recorded_turns} 轮已保存</small>
                    </td>
                    <td>
                      <Pill
                        tone={
                          r.status === "done"
                            ? "green"
                            : r.status === "error"
                              ? "red"
                              : r.status === "running" || r.status === "queued"
                                ? "accent"
                                : r.status === "paused" || r.status === "budget_stop"
                                  ? "gold"
                                  : ""
                        }
                      >
                        {statuses[r.status]}
                      </Pill>
                      {r.error && <small className="danger">{r.error}</small>}
                    </td>
                    <td>
                      <div className="actions compact">
                        {[
                          ["pause", "暂停", ["queued", "running"]],
                          [
                            "resume",
                            "恢复",
                            ["paused", "error", "budget_stop"],
                          ],
                          [
                            "cancel",
                            "取消",
                            [
                              "queued",
                              "running",
                              "paused",
                              "error",
                              "budget_stop",
                            ],
                          ],
                        ].map(
                          ([a, l, allow]: any) =>
                            allow.includes(r.status) && (
                              <button
                                key={a}
                                onClick={() =>
                                  c.run(async () => {
                                    await api("runs/" + r.id + "/" + a, {});
                                    c.refresh();
                                  })
                                }
                              >
                                {l}
                              </button>
                            ),
                        )}
                        <button
                          onClick={() => {
                            c.select(r.id);
                            c.go("diagnosis");
                          }}
                        >
                          {r.planned > 1 ? "批量结论" : "诊断"}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Box>
  );
}
export function Diagnosis({ c, round }: Props & { round: number }) {
  const id = useSelected(c);
  return id ? (
    <TraceView key={id} c={c} id={id} round={round} />
  ) : (
    <Empty>运行测试或导入对话后，可以在此核对逐轮证据。</Empty>
  );
}
function TraceView({ c, id, round }: Props & { id: string; round: number }) {
  const run = c.runs.find((item) => item.id === id);
  const q = useData<Data>(
    "runs/" + id,
    (run?.recorded_turns || 0) + (run?.stats.complete || 0),
  );
  if (!q.data) return <Wait q={q} />;
  const idx = q.data.traces[c.idx] ? c.idx : 0;
  const tr = q.data.traces[idx];
  const focusRound = round || tr?.result.first_failure || 1;
  const t = tr?.turns[Math.min(focusRound, tr.turns.length) - 1];
  return (
    <div className="diagnosis-desk">
      <div className="diagnosis-toolbar">
        <RunSelect c={c} id={id} />
        {tr && <CaseSelect c={c} id={id} data={q.data} />}
        <div className="diagnosis-actions">
          {tr && tr.scenario.domain !== "general" && (
            <button
              onClick={() => {
                c.select(id, idx, t?.n || 1);
                c.go("fault");
              }}
            >
              <GitBranch size={15} />
              生成对照
            </button>
          )}
          <a className="button" href={"/api/report/" + id}>
            <ArrowDownToLine size={15} />
            导出记录
          </a>
        </div>
      </div>
      {q.data.batch && <BatchSummary batch={q.data.batch} open={(caseIndex, n)=>{
        c.select(id, caseIndex, n);
        requestAnimationFrame(()=>document.querySelector(".case-spread")?.scrollIntoView({block:"start"}));
      }}/>}
      {!tr ? (
        <Empty>尚无已保存的完整轮次。{run?.error}</Empty>
      ) : (
        <>
          <div className="band case-summary">
            <b>{[q.data.config.product_name,modes[q.data.config.mode]].filter(Boolean).join(" · ")}</b>
            <span className={tr.result.first_failure ? "summary-fail" : undefined}>
              首次失败{" "}
              <strong>
                {tr.result.first_failure
                  ? "第 " + tr.result.first_failure + " 轮"
                  : "—"}
              </strong>
            </span>
            <span className={tr.result.verdict === "fail" ? "summary-fail" : tr.result.verdict === "pass" ? "summary-pass" : undefined}>
              末轮 <strong>{labels[tr.result.verdict]}</strong>
            </span>
            <span>
              {q.data.config.mode === "import" ? "导入对话" : "模拟用户"} <strong>{labels[tr.result.validity]}</strong>
            </span>
            {tr.result.first_failure && (
              <span className={tr.result.recovered ? "summary-pass" : "summary-fail"}>
                恢复情况{" "}
                <strong>{tr.result.recovered ? "已恢复" : "未恢复"}</strong>
              </span>
            )}
          </div>
          <div className="case-spread">
            <nav className="round-index" aria-label="对话时间线">
              <h2>
                对话时间线 <span>{tr.turns.length} 轮</span>
              </h2>
              <div className="round-list">
                {tr.turns.map((item: Data) => (
                  <button
                    key={item.n}
                    className="timeline"
                    aria-current={item.n === t?.n ? "step" : undefined}
                    aria-label={`第 ${item.n} 轮，${item.user}，${labels[item.decision.verdict]}`}
                    onClick={() => c.select(id, idx, item.n)}
                  >
                    <span className="round-number">
                      {String(item.n).padStart(2, "0")}
                    </span>
                    <span className="round-copy">
                      <b>{item.user}</b>
                      <small>
                        {[
                          ...new Set(
                            item.events.map((e: Data) => opNames[e.op] || e.op),
                          ),
                        ].join(" · ")}
                      </small>
                    </span>
                    <span className="round-state">
                      <i className={"round-dot " + item.decision.verdict} />
                      {labels[item.decision.verdict]}
                    </span>
                  </button>
                ))}
              </div>
            </nav>
            {t ? (
              <TurnDetail
                key={id + "/" + idx}
                t={t}
                turnCount={tr.turns.length}
                onStep={(nextRound) => c.select(id, idx, nextRound)}
                config={q.data.config}
                notePath={`note/${id}/${idx}`}
              />
            ) : (
              <Empty>暂无轮次。</Empty>
            )}
          </div>
        </>
      )}
    </div>
  );
}
const actionText: Data = {
  plan: "继续规划",
  clarify: "请求澄清",
  conditional: "按条件给方案",
  cancel: "取消任务",
};
const decisionSource: Data = {
  business_check: "业务硬性要求",
  simulator_review: "提问待复核",
  rule_only: "自动规则",
  hybrid: "规则与模型评委",
  llm: "模型评委",
};
function fieldText(value: unknown, key: string): string {
  if (Array.isArray(value))
    return value.map((item) => fieldText(item, key)).join(" 或 ");
  if (value == null) return "未提供";
  return key === "action"
    ? actionText[String(value)] || String(value)
    : String(value);
}
function RecordedReply({ output }: { output: Data }) {
  const [expanded, setExpanded] = useState(false);
  const raw = String(output.raw ?? "");
  const structured = output.action && /^\s*(?:`{3}(?:json)?\s*)?\{/i.test(raw);
  if (structured)
    return (
      <>
        <div className="action-output">
          <b>所选动作</b> {fieldText(output.action, "action")}{" "}
          <code>{output.action}</code>
        </div>
        <div className="output-fields">
          {Object.entries(output.fields || {}).map(([key, value]) => (
            <span key={key}>
              {key} <strong>{String(value)}</strong>
            </span>
          ))}
        </div>
        <details>
          <summary>查看原始输出</summary>
          <pre>{raw}</pre>
        </details>
      </>
    );
  const long = raw.length > 180;
  const excerpt = long
    ? raw
        .slice(0, 120)
        .split("\n")
        .find((line) => line.trim())
    : raw;
  return (
    <>
      <div className="verbatim">
        {long && !expanded
          ? (excerpt || raw.slice(0, 120)) + "…"
          : raw || "本轮没有记录回复正文。"}
      </div>
      {long && (
        <button
          className="text-button"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? "收起回复" : "展开完整回复"}
        </button>
      )}
    </>
  );
}
function JudgeQuote({ check, turn }: { check: Data; turn: Data }) {
  const quote = check.evidence;
  if (!quote) return null;
  // Older records predate source labels. Match their quote against the actual speakers.
  const source = check.evidence_source ?? (
    turn.output.raw?.includes(quote) ? "assistant" : turn.user.includes(quote) ? "user" : "unverified"
  );
  const labels: Record<string, string> = {
    assistant: "回答原文", user: "用户原话", tool: "业务日志", unverified: "评委引文（来源未核实）",
  };
  return <blockquote>{labels[source] ?? labels.unverified}　{quote}</blockquote>;
}
function TurnDetail({
  t,
  turnCount,
  onStep,
  config,
  notePath,
}: {
  t: Data;
  turnCount: number;
  onStep: (round: number) => void;
  config: Data;
  notePath: string;
}) {
  const notes = useData<{ note: string }>(notePath);
  const note = notes.data?.note || "";
  const linePrefix = new RegExp("^第\\s*" + t.n + "\\s*轮[，、：:。\\s]+");
  const turnNote = note
    .split(/\r?\n/)
    .find((line) => linePrefix.test(line.trim()))
    ?.trim()
    .replace(linePrefix, "");
  const st = t.state,
    decision = t.decision;
  return (
    <article className="evidence-sheet" aria-label={"第 " + t.n + " 轮证据"}>
      <div className="evidence-meta">
        <div className="evidence-meta-left">
          <span>第 {String(t.n).padStart(2, "0")} 轮证据</span>
          {verdict(decision.verdict)}
        </div>
        {turnCount > 1 && (
          <div className="evidence-pager" role="group" aria-label="切换轮次">
            <button
              type="button"
              disabled={t.n <= 1}
              onClick={() => onStep(t.n - 1)}
            >
              <ChevronLeft size={14} aria-hidden="true" />
              上一轮
            </button>
            <button
              type="button"
              disabled={t.n >= turnCount}
              onClick={() => onStep(t.n + 1)}
            >
              下一轮
              <ChevronRight size={14} aria-hidden="true" />
            </button>
          </div>
        )}
      </div>
      <div className="speaker-label">用户原话 · {userSourceLabel(config, t.user_source)}</div>
      <h2 className="request-quote">{t.user}</h2>
      {t.user_source?.fallback && <details><summary>为什么改用固定台词？</summary><p>{t.user_source.reasons.join("；")}</p><p>模型原提问　{t.user_source.candidate}</p></details>}
      <section className="reply-section">
        <h3>助手实际回答</h3>
        <RecordedReply key={t.n} output={t.output} />
      </section>
      {turnNote && (
        <section className="round-note">
          <h3>本轮诊断笔记</h3>
          <p>{turnNote}</p>
        </section>
      )}
      <section className="decision-section">
        <h3>
          判定依据{" "}
          <small>{decisionSource[decision.source] || decision.source}</small>
        </h3>
        {t.rule.violations?.length > 0 && decision.source !== "rule_only" && (
          <small>规则发现的问题</small>
        )}
        {t.rule.violations?.map((v: Data, i: number) => (
          <div className="violation" key={i}>
            <b>
              {v.code} · {v.key === "action" ? "动作" : v.key}
            </b>
            <span>
              预期{" "}
              {v.expected == null ? "不填写" : fieldText(v.expected, v.key)}
              ，实际 {fieldText(v.observed, v.key)}
            </span>
          </div>
        ))}
        <p>
          {decision.condition === "未提供结构化行动"
            ? "这段回复是普通文字，需要人工核对。"
            : decision.condition}
        </p>
        {decision.uncertainty && <p>{decision.uncertainty}</p>}
        {decision.original_verdict && <p>已用当时的评委记录重新核对引文来源。原判为{labels[decision.original_verdict]}。</p>}
        {decision.model && <p>本轮评委　{decision.model.reported_model || decision.model.requested_model}</p>}
        {decision.dimensions?.map((d:Data)=><div className="decision-dimension" key={d.name}>
          <h4>{d.name} {verdict(d.verdict)}</h4>
          <p>{d.condition || d.uncertainty}</p>
          <JudgeQuote check={d} turn={t} />
          {d.condition && d.uncertainty && <small>{d.uncertainty}</small>}
        </div>)}
        {decision.model && !decision.dimensions && decision.judge && <JudgeQuote check={decision.judge} turn={t} />}
        <small className="criterion-note">场景要求　{decision.criterion}</small>
        {t.rule.checks?.length > 0 && <dl>{t.rule.checks.map((check:Data)=>
          <React.Fragment key={check.field}><dt>{check.field} · {labels[check.verdict]}</dt>
            <dd>预期 {String(check.expected)}　实际 {String(check.actual)}</dd></React.Fragment>)}</dl>}
      </section>
      <div className="evidence-extra">
        <details>
          <summary>本轮意图变化与预期状态</summary>
          <p>
            {t.events
              .map((e: Data) =>
                [opNames[e.op] || e.op, e.key, e.value]
                  .filter(Boolean)
                  .join(" "),
              )
              .join(" · ")}
          </p>
          <b>{st.goal}</b>
          <dl>
            {Object.values(st.active)
              .filter((e: any) => [st.scope, "global"].includes(e.scope))
              .map((e: any) => (
                <React.Fragment key={e.scope + "/" + e.key}>
                  <dt>
                    {e.key} <small>第 {e.turn} 轮</small>
                  </dt>
                  <dd>{e.value}</dd>
                </React.Fragment>
              ))}
          </dl>
          <JsonDetails title="完整意图状态与历史" data={st} />
        </details>
        <JsonDetails
          title={
            "评分与模拟用户审计 · " + (labels[t.audit.status] || t.audit.status)
          }
          data={{ decision, rule: t.rule, simulator: t.audit, user_source: t.user_source }}
        />
        {t.output.internal?.protocol && <details><summary>实际请求与会话证据</summary>
          <p>已带入 {t.output.internal.previous_turns} 轮对话</p>
          <p>请求模型　{t.output.internal.requested_model || t.output.internal.request?.model || "本次请求未指定模型"}</p>
          <p>接口返回的模型名称　{t.output.internal.reported_model || "产品未提供"}</p>
          <pre>{JSON.stringify(t.output.internal.request,null,2)}</pre>
          {(t.output.internal.business_state !== undefined || t.output.internal.state_error || t.rule.checks?.some((item:Data)=>item.field!=="回复全文")) &&
            <p>业务状态　{t.output.internal.business_state !== undefined ? "已读取测试记录" : "待核实"}</p>}
          {t.output.internal.business_state !== undefined && <pre>{JSON.stringify(t.output.internal.business_state,null,2)}</pre>}
        </details>}
        <JsonDetails
          title="工具调用与已记录的内部日志"
          data={{ tools: t.output.tools, internal: t.output.internal }}
        />
        {note && (
          <details>
            <summary>整段对话的诊断笔记</summary>
            <p className="verbatim">{note}</p>
          </details>
        )}
      </div>
    </article>
  );
}
function Annotation({
  submit,
  busy,
  quote = false,
  bug = false,
}: {
  submit: (label: Data) => void;
  busy: boolean;
  quote?: boolean;
  bug?: boolean;
}) {
  const [label, L] = useState("review"),
    [reviewer, R] = useState(""),
    [note, N] = useState(""),
    [evidence, E] = useState(""),
    [defect, D] = useState("");
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        submit({ label, reviewer, note, evidence, defect_id: defect });
      }}
    >
      <div className="formgrid">
        <Field label="独立判定">
          <select value={label} onChange={(e) => L(e.target.value)}>
            {options(["review", "pass", "fail"], labels)}
          </select>
        </Field>
        <Field label="审核人署名">
          <input
            required
            value={reviewer}
            onChange={(e) => R(e.target.value)}
          />
        </Field>
      </div>
      {bug && label === "fail" && (
        <Field label="去重后的缺陷编号">
          <input required value={defect} onChange={(e) => D(e.target.value)} />
        </Field>
      )}
      {quote && (
        <Field label="原话引文">
          <input
            required
            value={evidence}
            onChange={(e) => E(e.target.value)}
          />
        </Field>
      )}
      <Field label="审核依据">
        <textarea required value={note} onChange={(e) => N(e.target.value)} />
      </Field>
      <button className="primary" disabled={busy}>
        <Check size={15} />
        保存人工审核
      </button>
    </form>
  );
}
function AuditPicker({ c, items, render }: { c: Ctx; items: Data[]; render: (item: Data) => React.ReactNode }) {
  const [search, setSearch] = useState("");
  const [progress, setProgress] = useState("");
  const [score, setScore] = useState("");
  const [selected, select] = useState(() => {
    const p = new URLSearchParams(location.hash.split("?")[1]);
    return [p.get("run"), p.get("case"), p.get("turn")].join(":");
  });
  useEffect(() => {
    const navigate = () => {
      if (!location.hash.startsWith("#audit?")) return;
      const p = new URLSearchParams(location.hash.split("?")[1]);
      if (p.get("run")) {
        setSearch(""); setProgress(""); setScore("");
        select([p.get("run"),p.get("case"),p.get("turn")].join(":"));
      }
    };
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, []);
  const query = search.trim().toLocaleLowerCase();
  const dates = new Map<string,string>(c.runs.map(r => [r.id, r.created]));
  const matches = items.filter(i =>
    (!query || (i.title + " " + i.user).toLocaleLowerCase().includes(query))
    && (!score || i.verdict === score)
    && (!progress || (progress === "flagged" ? i.flagged && !i.label : progress === "done" ? i.label : !i.label)))
    .sort((a,b)=>(dates.get(b.run) || "").localeCompare(dates.get(a.run) || "") || a.case_index-b.case_index || a.n-b.n);
  const groups = new Map<string, Data[]>();
  for (const i of matches) {
    const group = groups.get(i.scenario_id) || [];
    group.push(i); groups.set(i.scenario_id, group);
  }
  const previous = items.find(i => i.id === selected);
  const group = groups.get(previous?.scenario_id) || groups.values().next().value || [];
  const item = group.find(i => i.id === selected) ||
    group.find(i => i.run === previous?.run && i.case_index === previous?.case_index) || group[0];
  const recordings = new Map<string, Data>();
  for (const i of group) {
    const key = i.run + ":" + i.case_index;
    if (!recordings.has(key)) recordings.set(key, i);
  }
  const rounds = group.filter(i => i.run === item.run && i.case_index === item.case_index).sort((a,b) => a.n - b.n);
  function open(i: Data) {
    select(i.id);
    history.replaceState(null, "", "#audit?" + new URLSearchParams({
      project:c.project,run:i.run,case:String(i.case_index),turn:String(i.n),
    }));
  }
  return <>
    <div className="audit-filters">
      <Field label="搜索题目或用户原话"><input type="search" placeholder="例如：报修、感谢师傅" value={search} onChange={e=>setSearch(e.target.value)} /></Field>
      <Field label="自动判定"><select value={score} onChange={e=>setScore(e.target.value)}>
        <option value="">全部判定</option>{options(["fail","review","pass"],labels)}</select></Field>
      <Field label="人工复核"><select value={progress} onChange={e=>setProgress(e.target.value)}>
        {options(["","flagged","open","done"],{"":"全部进度",flagged:"系统提示待复核",open:"尚未人工标注",done:"已人工标注"})}</select></Field>
    </div>
    {!item ? <div className="empty">没有符合条件的轮次。 <button onClick={()=>{setSearch("");setProgress("");setScore("");}}>清除筛选</button></div> :
    <div className="audit-browser">
      <nav className="audit-case-list" aria-label="审计题目目录">
        <strong>{groups.size} 道题 · {matches.length} 轮</strong>
        {Array.from(groups, ([id, list]) =>
          <button key={id} aria-current={id === item.scenario_id ? "true" : undefined} onClick={()=>open(list[0])}>{list[0].title}<small>{list.length} 轮</small></button>)}
      </nav>
      <section className="audit-reading" aria-label="所选题目的复核记录">
        <h3>{item.title}</h3>
        <Field label="这道题的测试记录"><select value={item.run + ":" + item.case_index}
          onChange={e=>open(recordings.get(e.target.value)!)}>
          {Array.from(recordings, ([key, row]) => <option key={key} value={key}>
            {dates.has(row.run) ? new Date(dates.get(row.run)!).toLocaleString("zh-CN",{hour12:false}) + " · " : ""}{row.run} · 第 {row.case_index+1} 段
          </option>)}</select></Field>
        <div className="audit-rounds" role="group" aria-label="选择复核轮次">
          {rounds.map(r => <button key={r.id} aria-pressed={r.id===item.id} onClick={()=>open(r)}>第 {r.n} 轮</button>)}
        </div>
        {render(item)}
        <a href={"#diagnosis?" + new URLSearchParams({project:c.project,run:item.run,case:String(item.case_index),turn:String(item.n)})}>查看本轮诊断证据</a>
      </section>
    </div>}
  </>;
}

function BlindPanel({ c, kind }: { c: Ctx; kind: string }) {
  const [rev, R] = useState(0), [idx, I] = useState(0);
  const q = useData<Data>(kind === "live" ? scoped("review",c.project) : "blind/" + kind, rev);
  if (!q.data) return <Wait q={q} />;
  const items: Data[] = q.data.items;
  if (!items.length) return <Empty>当前项目暂无可审核案例。</Empty>;
  const refresh = () => R(v=>v+1);
  function entry(item: Data) {
    const packet = item.packet || item;
    return <>
      {kind === "e3" ? (
        <>
          <blockquote>{packet.user_text}</blockquote>
          <pre>{packet.agent_text}</pre>
          <JsonDetails title="匿名历史上下文" data={packet.history} />
          <p>{packet.criteria.join(" · ")}</p>
        </>
      ) : kind === "e5" ? (
        <Json
          data={{ dialogue: packet.dialogue, expected: packet.expected_state }}
        />
      ) : (
        <>
          <b>第 {item.n} 轮 · 用户原话</b>
          <blockquote>{item.user}</blockquote>
          <b>产品回答</b>
          <pre>{item.output}</pre>
          <JsonDetails
            title="预期行为与状态"
            data={{ expected: item.expected, state: item.state }}
          />
        </>
      )}
      {item.label && (
        <p className="audit-review-banner">
          已有审核 · {item.label.reviewer} · {labels[item.label.label]} ·{" "}
          {item.label.note}
        </p>
      )}
      <Annotation
        bug={kind === "e5"}
        quote={kind !== "live"}
        key={item.id || packet.id}
        busy={c.busy}
        submit={(label) =>
          c.run(async () => {
            await api(
              kind === "live"
                ? "review/" + item.id.replaceAll(":", "/")
                : "blind/" + kind + "/" + packet.id,
              label,
            );
            refresh();
          }, "人工判定已保存")
        }
      />
    </>;
  }
  return (
    <div className="reviewbody">
      {kind === "live" ? <AuditPicker c={c} items={items} render={entry}/> : <>
        <div className="sectionline"><b>盲审条目 {idx+1} / {items.length}</b>
          <div className="actions compact">
            <button aria-label="上一条" disabled={!idx} onClick={()=>I(idx-1)}><ChevronLeft size={15}/></button>
            <button aria-label="下一条" disabled={idx+1>=items.length} onClick={()=>I(idx+1)}><ChevronRight size={15}/></button>
          </div></div>
        <Field label="跳到盲审条目"><select value={idx} onChange={e=>I(Number(e.target.value))}>
          {items.map((row,i)=><option key={row.packet.id} value={i}>第 {i+1} 条 · {row.packet.id}{row.label ? " · 已标注" : ""}</option>)}
        </select></Field>
        {entry(items[idx])}
      </>}
      {(kind === "e3" || kind === "live") && (
        <>
          <div className="eyeline">与当前人工标注的一致性</div>
          <div className="tablewrap">
            <table>
              <thead>
                <tr>
                  <th>方法</th>
                  <th>已审</th>
                  <th>F1</th>
                  <th>已决一致率</th>
                  <th>误报 / 漏报</th>
                  <th>弃判</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(q.data.metrics).map(([k, m]: any) => (
                  <tr key={k}>
                    <td>{k}</td>
                    <td>{m.n}</td>
                    <td>{m.f1?.toFixed(3) ?? "—"}</td>
                    <td>{m.agreement == null ? "—" : pct(m.agreement, 1)}</td>
                    <td>
                      {m.fp} / {m.fn}
                    </td>
                    <td>
                      {m.review_rate == null ? "—" : pct(m.review_rate, 1)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {kind === "e5" && (
        <JsonDetails
          title="人工复核进度与经确认的去重缺陷"
          data={q.data.confirmed}
        />
      )}
      {kind !== "live" && (
        <button
          onClick={() =>
            download(
              kind + "-labels.jsonl",
              Object.entries(q.data!.labels).map(([id, v]: any) => ({
                id,
                label: v.label,
                blinded: true,
                reviewer: v.reviewer,
                reason: v.note,
                evidence: v.evidence,
              })),
            )
          }
        >
          <ArrowDownToLine size={14} />
          导出审核标签
        </button>
      )}
    </div>
  );
}
export function Audit({ c }: Props) {
  const meta = c.studies.meta,
    sim = c.studies.simulator,
    eff = c.studies.efficiency;
  const [kind, K] = useState("e3");
  const [protocol, setProtocol] = useState("session");
  if (c.project !== "travel") return <Box title="本项目的判定复核">{c.runs.length ? <BlindPanel c={c} kind="live"/> : <Empty>完成首次测试或导入对话后，可以在这里复核判定依据。</Empty>}</Box>;
  if (!meta) return <Empty>请先运行元评测实验。</Empty>;
  const m = meta.metrics;
  return (
    <>
      <div className="audit-lead">
        <h2>
          {m.tp + m.fn + m.abstained_positive} 个已知问题，检出了 {m.tp} 个
        </h2>
        <p>
          已知缺陷注入实验 · {meta.n_pairs} 对样本。漏报 {m.fn} 个，另有{" "}
          {m.abstained_positive} 个有问题的样本待审。
        </p>
      </div>
      <div className="cards">
        {[
          [
            "全阳性检出率",
            pct(m.tp, m.tp + m.fn + m.abstained_positive),
            "所有已知问题，含待审样本",
          ],
          [
            "已决样本 F1",
            m.f1.toFixed(3),
            m.decided + " 条明确判定，综合误报和漏报",
          ],
          [
            "误报 / 漏报",
            m.fp + " / " + m.fn,
            "另有 " + (m.n - m.decided) + " 条弃判",
          ],
          [
            "模拟器有效",
            meta.simulator.counts.valid + " / " + meta.simulator.total,
            "仅限注入实验的合成用户轨迹",
          ],
        ].map(([a, b, d]) => (
          <div className="metric" key={a}>
            <span>{a}</span>
            <strong>{b}</strong>
            <small>{d}</small>
          </div>
        ))}
      </div>
      <div className="twocol">
        <Box title="缺陷类型检出">
          <div className="tablewrap">
            <table>
              <thead>
                <tr>
                  <th>注入目标</th>
                  <th>命中 / 阳性</th>
                  <th>误报</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(meta.by_target).map(([k, x]: any) => (
                  <tr key={k}>
                    <td>{meta.names?.[k] || k}</td>
                    <td>
                      {x.tp} / {x.tp + x.fn + x.abstained_positive}
                    </td>
                    <td>{x.fp}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Box>
        <Box
          title="模拟用户可靠性"
          extra={<Pill tone="green">E2 · 本地推理</Pill>}
        >
          <Field label="实验协议">
            <select
              value={protocol}
              onChange={(e) => setProtocol(e.target.value)}
            >
              {options(["session", "turn_prompt"], {
                session: "自由规划 / 状态披露",
                turn_prompt: "逐轮给定请求 · v1",
              })}
            </select>
          </Field>
          {sim ? (
            <>
              <p>
                同一组 3 个场景、同一 T0
                确定性对手。每条完整路径的所有轮次通过，才计入有效。
              </p>
              <table>
                <thead>
                  <tr>
                    <th>策略</th>
                    <th>有效 / 全部</th>
                    <th>无效</th>
                    <th>待审</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(
                    protocol === "session" && c.studies.session
                      ? c.studies.session.groups
                      : sim.e2,
                  ).map(([k, x]: any) => (
                    <tr key={k}>
                      <td>{k}</td>
                      <td>
                        {x.valid} / {x.n}
                      </td>
                      <td>{x.invalid}</td>
                      <td>{x.audit_review}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p>自由表达可能绕过词面披露检查。有效率仅衡量这里定义的契约。</p>
            </>
          ) : (
            <Empty>尚无模拟用户实验记录。</Empty>
          )}
          <h3>同预算缺陷候选</h3>
          {eff?.groups?.map((g: Data) => (
            <div className="statline" key={g.group}>
              <span>
                {
                  {
                    fixed: "固定",
                    free: "自由模拟",
                    dynamic: "动态意图",
                    dynamic_fault: "动态 + 对照",
                  }[g.group as string]
                }
              </span>
              <b>
                {g.unique_candidate_signatures} 种 · {g.tokens} token
              </b>
            </div>
          ))}
          <small>独立确认的缺陷数等待人工审核。</small>
        </Box>
      </div>
      <Box title="人工审核与评委校准" extra={<Pill>独立标注</Pill>}>
        <p>
          当前项目有{" "}
          {c.runs.reduce((n, r) => n + (r.stats.judge_turns || 0), 0)}{" "}
          个模型评委轮次，其中{" "}
          {c.runs.reduce((n, r) => n + (r.stats.judge_conflicts || 0), 0)}{" "}
          轮规则与模型各给出了相反的明确结论。
        </p>
        <div className="turntabs">
          {[
            ["e3", "评委校准 E3"],
            ["e5", "候选复核 E5"],
            ["live", "工作区记录"],
          ].map(([k, l]) => (
            <button
              className={k === kind ? "selected" : ""}
              onClick={() => K(k)}
              key={k}
            >
              {l}
            </button>
          ))}
        </div>
        <BlindPanel key={kind} c={c} kind={kind} />
      </Box>
    </>
  );
}
export function Fault({ c }: Props) {
  const id = useSelected(c),
    [mode, M] = useState("local");
  if (c.project !== "travel") return c.runs.filter(r=>r.status==="done").length>=2
    ? <PairCompare c={{...c,runs:c.runs.filter(r=>r.status==="done")}}/>
    : <Box title="比较本项目的两次测试"><p>已有 {c.runs.filter(r=>r.status==="done").length} 次已完成记录。用同一个场景再测试一个版本，就可以比较逐轮结果。</p><button onClick={()=>c.go("workbench")}>去测试工作台</button></Box>;
  const groups = c.studies[mode]?.groups;
  return (
    <>
      <Box
        title="配对版本回归 · E6"
        extra={
          <div className="seg">
            {["local", "mock"].map((k) => (
              <button
                key={k}
                className={k === mode ? "sel" : ""}
                onClick={() => M(k)}
              >
                {modes[k]}
              </button>
            ))}
          </div>
        }
      >
        {groups ? (
          <div className="tablewrap">
            <table>
              <thead>
                <tr>
                  <th>版本</th>
                  <th>成功 / 有效</th>
                  <th>逐轮遵循</th>
                  <th>模型 token</th>
                  <th>中位时延</th>
                </tr>
              </thead>
              <tbody>
                {["T0", "T1", "T2"].map((v) => {
                  const g = groups["E6 / " + v];
                  return (
                    <tr key={v}>
                      <td>
                        <b>{v}</b>
                      </td>
                      <td>
                        {g.pass} / {g.valid}
                      </td>
                      <td>{pct(g.adherent, g.turns)}</td>
                      <td>{g.tokens}</td>
                      <td>{g.median_turn_ms.toFixed(1)} ms</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p>同一组案例逐版本运行。时延包含本机推理与调度，费用均为 ¥0。</p>
          </div>
        ) : (
          <Empty>此分组暂无实验。</Empty>
        )}
      </Box>
      {c.runs.filter(r=>r.status==="done").length >= 2 && <PairCompare key={c.project} c={{...c,runs:c.runs.filter(r=>r.status==="done")}} />}
      {id ? (
        <FaultCase id={id} key={id} c={c} />
      ) : (
        <Empty>当前项目尚无可复现测试记录。</Empty>
      )}
    </>
  );
}
function FaultCase({ c, id }: { c: Ctx; id: string }) {
  const q = useData<Data>("runs/" + id);
  const [res, R] = useState<Data | null>(null),
    [note, N] = useState(""),
    [branch, B] = useState("");
  useEffect(() => {
    R(null);
    B("");
    let live = true;
    api("fault/" + id + "/" + c.idx)
      .then((x) => {
        if (live) R(x.record);
      })
      .catch((e) => c.notice(e.message));
    api("note/" + id + "/" + c.idx)
      .then((d) => {
        if (live) N(d.note);
      })
      .catch((e) => c.notice(e.message));
    return () => {
      live = false;
    };
  }, [id, c.idx]);
  if (!q.data) return <Wait q={q} />;
  const tr = q.data.traces[c.idx] || q.data.traces[0];
  const saveBranch = async (v: Data) => {
    const r = await api("branch/" + id + "/" + c.idx, v);
    c.setPick([r.id]);
    c.refresh();
    c.go("workbench");
  };
  return (
    <Box title="失败复现与对照">
      <div className="toolbar">
        <RunSelect c={c} id={id} />
        {tr && <CaseSelect c={c} id={id} data={q.data} />}
      </div>
      {!tr ? (
        <Empty>运行后可生成对照。</Empty>
      ) : (
        <>
          <p>
            先比较最终目标、作用域和约束，再核对违规类型及字段。固定用户与规则评委可自动删减。真实本地模型最多处理八轮，候选须连续两次复现；远程模型另开限额任务。
          </p>
          <div className="actions">
            <button
              className="primary"
              disabled={c.busy}
              onClick={() =>
                c.run(async () => R(await api("fault/" + id + "/" + c.idx, {})))
              }
            >
              <GitBranch size={16} />
              {c.busy ? "正在重放…" : "生成对照与复现"}
            </button>
            <button onClick={() => B(JSON.stringify(tr.scenario, null, 2))}>
              <Copy size={15} />
              从历史路径创建分支
            </button>
            <a className="button" href={"/api/report/" + id}>
              <ArrowDownToLine size={15} />
              导出原始记录
            </a>
          </div>
          {res && (
            <>
              <div className="eyeline">原始记录与对照</div>
              {res.paired_replays?.map((r: Data, i: number) => (
                <div className="statline" key={r.scenario.id}>
                  <span>
                    {i ? "逐步披露" : "完整输入"} · {r.result.rounds} 轮
                  </span>
                  {verdict(r.result.verdict)}
                </div>
              ))}
              <JsonDetails
                title="原始违规签名与对照轨迹"
                data={{
                  signature: res.observed_signature,
                  traces: res.paired_replays,
                }}
              />
              <h3>原因假设</h3>
              <p>{res.hypothesis}</p>
              <p>{res.suggestion}</p>
              <div className="eyeline">最小差异结果</div>
              {res.minimal.available ? (
                <>
                  <h3>
                    {res.minimal.before} 轮 → {res.minimal.after} 轮
                  </h3>
                  <p>保留终态与末轮故障签名，拒绝失去指代对象的修改。</p>
                  <JsonDetails
                    title="全部删减尝试"
                    data={res.minimal.attempts}
                  />
                  <button
                    onClick={() =>
                      c.run(() => saveBranch(res.minimal.scenario))
                    }
                  >
                    重放删减案例
                  </button>
                </>
              ) : (
                <p>{res.minimal.reason}</p>
              )}
              <div className="actions">
                {res.controls.map((v: Data, i: number) => (
                  <button key={v.id} onClick={() => c.run(() => saveBranch(v))}>
                    <Play size={14} />
                    {i ? "逐步披露" : "完整单轮"} · {v.turns.length} 轮
                  </button>
                ))}
                {!res.controls.length && (
                  <p>
                    此终态包含作用域、偏好、歧义或状态变化，自动重写没有适用模板。
                  </p>
                )}
              </div>
            </>
          )}
          {branch && (
            <>
              <Field label="分支场景 JSON · 保留共享前缀，编辑后续轮次">
                <textarea
                  rows={9}
                  value={branch}
                  onChange={(e) => B(e.target.value)}
                />
              </Field>
              <button
                onClick={() => c.run(() => saveBranch(JSON.parse(branch)))}
              >
                保存分支并配置测试
              </button>
            </>
          )}
          <div className="eyeline">诊断笔记</div>
          <p>可观察证据由逐轮记录给出。请记录可能原因和能检验该假设的干预。</p>
          <textarea
            aria-label="优化建议"
            value={note}
            onChange={(e) => N(e.target.value)}
            rows={3}
          />
          <button
            onClick={() =>
              c.run(
                () => api("note/" + id + "/" + c.idx, { note }),
                "诊断笔记已保存",
              )
            }
          >
            <Save size={14} />
            保存建议
          </button>
        </>
      )}
    </Box>
  );
}

const changeLabels: Record<string,string> = {
  improved:"改善", regressed:"退化", same:"相同", review:"含待审核判定", excluded:"未纳入统计",
};

function comparisonLabel(r: Data) {
  const cases: Data[] = r.comparison_cases;
  const title = cases[0]?.title || "未记录题目";
  const date = new Date(r.created).toLocaleString("zh-CN",{month:"numeric", day:"numeric",hour:"2-digit",minute:"2-digit"});
  return [date, cases.length > 1 ? title + " 等 " + cases.length + " 道" : title, r.id].join(" · ");
}

function PairCompare({ c }: { c: Ctx }) {
  const runs = c.runs;
  const index = React.useMemo(() => {
    const seen = new Map<string, Data>();
    const counts = new Map<string, Map<string,number>>();
    let suggested: Data[] = [];
    for (const run of runs) {
      const cases = new Map<string,number>();
      for (const {key} of run.comparison_cases) {
        cases.set(key,(cases.get(key) || 0)+1);
        const newer = seen.get(key);
        if (!suggested.length && newer) suggested = [run,newer];
      }
      counts.set(run.id,cases);
      for (const key of cases.keys()) seen.set(key, run);
    }
    return {counts,suggested};
  },[runs]);
  const demoBase = runs.find(r=>r.id==="study-local-T0"), demoNew = runs.find(r=>r.id==="study-local-T2");
  const recommended = demoBase && demoNew ? [demoBase,demoNew] : index.suggested;
  const [pair, setPair] = useState<string[]>(() => {
    const params = new URLSearchParams(location.hash.split("?")[1]);
    const a=runs.find(r=>r.id===params.get("left")), b=runs.find(r=>r.id===params.get("right"));
    return (a && b && a!==b ? [a,b] : recommended.length ? recommended : [runs[1],runs[0]]).map(r=>r.id);
  });
  const [left,right]=pair;
  function select(a:string,b:string) {
    setPair([a,b]);
    history.replaceState(null,"","#fault?"+new URLSearchParams({project:c.project,left:a,right:b}));
  }
  function candidates(base:string) {
    const keys = index.counts.get(base)!;
    return runs.filter(r=>r.id!==base).map(run=>{
      let common=0;
      for (const [key,count] of index.counts.get(run.id)!) common+=Math.min(count,keys.get(key)||0);
      return {run,common};
    }).sort((a,b)=>b.common-a.common);
  }
  const optionsRight=candidates(left);
  const q = useData<Data>("compare?"+new URLSearchParams({left,right}));
  const a=runs.find(r=>r.id===left)!, b=runs.find(r=>r.id===right)!;
  const data=q.data;
  const evidenceLink=(run:string,idx:number,n:number)=>"#diagnosis?"+new URLSearchParams({project:c.project,run,case:String(idx),turn:String(n)});
  function setup(r:Data) {
    const cfg=r.config;
    const simulator=cfg.sim==="S0" ? "固定剧本" : [cfg.sim,cfg.models?.simulator || modes[cfg.sim_mode]].filter(Boolean).join(" · ");
    const judge=cfg.judge==="rule" ? "规则" : cfg.models?.judge || modes[cfg.judge_mode] || cfg.judge;
    return <p><b>{runLabel(cfg)}</b>{cfg.product_revision ? " · 接入配置 v"+cfg.product_revision : ""}
      {cfg.models?.agent && " · "+cfg.models.agent}<br/>模拟用户 {simulator}　评委 {judge}</p>;
  }
  useEffect(() => {
    const navigate = () => {
      if (!location.hash.startsWith("#fault?")) return;
      const p = new URLSearchParams(location.hash.split("?")[1]);
      const a=p.get("left"),b=p.get("right");
      if (a && b && a!==b && index.counts.has(a) && index.counts.has(b)) setPair([a,b]);
    };
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, [index]);
  const differentProtocol = a.config.sim !== b.config.sim || a.config.models?.simulator !== b.config.models?.simulator ||
    a.config.judge !== b.config.judge || a.config.models?.judge !== b.config.models?.judge;
  return <Box title="比较两次测试">
    <div className="formgrid comparison-pickers">
      <div><Field label="第一次测试（基线）"><select value={left} onChange={e=>{
        const base=e.target.value, peers=candidates(base), current=peers.find(p=>p.run.id===right);
        select(base,current && (current.common || !peers[0].common) ? right : peers[0].run.id);
      }}>{runs.map(r=><option value={r.id} key={r.id}>{comparisonLabel(r)}</option>)}</select></Field>{setup(a)}</div>
      <div><Field label="第二次测试（与基线比较）"><select value={right} onChange={e=>select(left,e.target.value)}>
        {optionsRight.map(({run,common})=><option value={run.id} key={run.id}>{common ? "共同 "+common+" 道" : "无共同题"} · {comparisonLabel(run)}</option>)}
      </select></Field>{setup(b)}</div>
    </div>
    {a.config.product_id && a.config.product_id === b.config.product_id && a.config.product_revision &&
      a.config.product_revision === b.config.product_revision &&
      <p className="compare-notice">两次沿用了同一版产品接入配置（v{a.config.product_revision}），这里比较的是两次测试记录。</p>}
    {differentProtocol && <p className="compare-notice">两次的模拟用户或评分方式有变化，这也可能影响判定。</p>}
    {!data ? <Wait q={q}/> : <>
      {!data.matched ? <section className="compare-empty" aria-label="不可比较原因"><h3>这两次测试没有可配对的题目</h3>
        <p>两边需要有相同版本的剧本和评分要求。题目不同，或同名题改过台词、判据，都单独保留。</p>
        {optionsRight[0]?.common ? <button className="primary" onClick={()=>select(left,optionsRight[0].run.id)}>改选有共同题的测试</button>
          : recommended.length ? <button className="primary" onClick={()=>select(recommended[0].id,recommended[1].id)}>查看一对有共同题的记录</button>
          : <button className="primary" onClick={()=>c.go("workbench")}>去工作台再测同一道题</button>}
      </section> : <section aria-label="对比结果">
        <h3>共同题 {data.matched} 道</h3>
        {data.eligible ? <p>两边都测完且提问有效的有 {data.eligible} 道。末轮通过数从 <b>{data.left_pass}</b> 道变为 <b>{data.right_pass}</b> 道。</p>
          : <p>这些题目前没有两边都测完且提问有效的记录。</p>}
        {data.pairs.map((p:Data)=>{
          const differences=p.rounds.filter((t:Data)=>t.left!==t.right);
          const changeTone = p.change === "improved" ? "green" : p.change === "regressed" ? "red" : p.change === "review" ? "gold" : "";
          return <article className="compare-case" key={p.left_idx}>
            <div className="compare-case-head">
              <h4>{p.title}</h4>
              <Pill tone={changeTone}>{changeLabels[p.change]}</Pill>
            </div>
            <p>末轮 {labels[p.left.verdict]} → {labels[p.right.verdict]} · {changeLabels[p.change]}。</p>
            <details open={data.pairs.length===1 || differences.length>0}><summary>{differences.length ? differences.length+" 轮判定有变化" : p.rounds.length ? "已配对轮次的判定相同" : "暂无共同轮次"} · 查看逐轮对照</summary>
              <div className="tablewrap"><table><thead><tr><th>轮次</th><th>第一次判定</th><th>第二次判定</th><th>变化</th></tr></thead>
              <tbody>{p.rounds.map((t:Data)=><tr key={t.n}><td>第 {t.n} 轮</td>
                <td><a aria-label={"第一次测试第 "+t.n+" 轮证据"} href={evidenceLink(left,p.left_idx,t.n)}>{labels[t.left]}</a></td>
                <td><a aria-label={"第二次测试第 "+t.n+" 轮证据"} href={evidenceLink(right,p.right_idx,t.n)}>{labels[t.right]}</a></td>
                <td>{changeLabels[t.change]}</td></tr>)}</tbody></table></div>
            </details></article>;
        })}
      </section>}
      {(data.left_unmatched.length>0 || data.right_unmatched.length>0) && <details>
        <summary>未配对题目 · 第一次 {data.left_unmatched.length} 道，第二次 {data.right_unmatched.length} 道</summary>
        {[a,b].map((r,i)=><div key={r.id}><b>{i ? "第二次" : "第一次"}</b><ul>{r.comparison_cases
          .filter((_:Data,idx:number)=>!data.pairs.some((p:Data)=>(i?p.right_idx:p.left_idx)===idx))
          .map((v:Data,idx:number)=><li key={idx}>{v.title}</li>)}</ul></div>)}
      </details>}
      <JsonDetails title="查看比较参数、时延与用量" data={data}/>
      <button onClick={()=>download("multiturnlens-regression-"+left+"-"+right+".json",data)}><ArrowDownToLine size={15}/> 导出配对报告</button>
    </>}
  </Box>;
}
