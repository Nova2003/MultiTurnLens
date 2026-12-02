import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Aperture,
  LayoutDashboard,
  PanelsTopLeft,
  Workflow,
  FlaskConical,
  MessagesSquare,
  ShieldCheck,
  GitCompareArrows,
  ChevronRight,
  Plus,
  Trash2,
  Menu,
  Layers3,
  ExternalLink,
  CircleHelp,
  X,
} from "lucide-react";
import {
  api,
  Box,
  Ctx,
  Data,
  Empty,
  Field,
  modes,
  pct,
  Pill,
  statuses,
  useData,
  scoped,
  Wait,
} from "./shared";
import {
  Connections,
  Editor,
  Workbench,
  Diagnosis,
  Audit,
  Fault,
} from "./workspace";
import { Welcome } from "./Welcome";
import "./style.css";
import "./diagnosis.css";
const nav = [
  ["overview", "项目总览", LayoutDashboard],
  ["agents", "产品接入", PanelsTopLeft],
  ["scenarios", "场景编辑器", Workflow],
  ["workbench", "测试工作台", FlaskConical],
  ["diagnosis", "对话诊断", MessagesSquare],
  ["audit", "可信度审计", ShieldCheck],
  ["fault", "版本回归", GitCompareArrows],
] as const;
const guideCopy = {
  overview: ["创建你的第一个项目", "给项目起个名字。接下来，你接入的产品、选的题和跑出的报告都会放在里面。"],
  agents: ["接上你想测试的产品", "填写产品接收消息的接口，然后点「连接测试」。如果手边还没有接口，可以先继续参观。"],
  scenarios: ["选一段符合业务的对话", "点「从模板开始」，按话题挑一道题。每一轮都能查看用户怎么问、希望产品记住什么。"],
  workbench: ["安排并运行测试", "选产品和场景，再点「开始测试」。想一次测多道题，可以在「场景范围」选择「批量选择对话」。"],
  diagnosis: ["找到出问题的那一轮", "测试完成后，在这里点某一轮，对照用户原话、产品回答和判定依据。"],
  audit: ["复核有疑问的判断", "按题目或判分结果筛选，读完原话后记下你自己的判断。"],
  fault: ["对比两次测试", "同一道题跑过两次后，在这里选择两份记录，查看哪些问题改善了，哪些仍然存在。"],
} as const;
const subtitles: Data = {
  overview: "查看这一批测试跑了多少、通过多少，以及助手在哪些地方出错。",
  agents: "配置模型角色、验证本地业务环境，或导入脱敏对话。",
  scenarios: "写下用户每轮会说什么，以及助手应该记住哪些要求。",
  workbench: "选择产品和测试对话，查看整批结果及每轮证据。",
  diagnosis: "逐轮核对用户意图、Agent 的实际行为与判定依据。",
  audit: "审计模拟用户与评委，核对指标分母和独立审核结果。",
  fault: "重放失败路径，比较版本的任务成功率、时延与用量。",
};
function readLocation() {
  const [name, query] = location.hash.slice(1).split("?");
  const page = nav.find(([key]) => key === name)?.[0] || "overview";
  const params = new URLSearchParams(query);
  return {
    page,
    project: params.get("project") || "",
    run: params.get("run") || "",
    idx: Math.max(0, parseInt(params.get("case") || "", 10) || 0),
    turn: Math.max(0, parseInt(params.get("turn") || "", 10) || 0),
  };
}
function savedSelection(key: string) {
  const current = "multiturnlens." + key;
  const saved = localStorage.getItem(current);
  if (saved !== null) return saved;
  const legacy = localStorage.getItem("agentlens." + key);
  if (legacy !== null) localStorage.setItem(current, legacy);
  return legacy;
}
function Main({ focusOnEntry = false }: { focusOnEntry?: boolean }) {
  const pageTitle = useRef<HTMLHeadingElement>(null);
  const pendingFocus = useRef(focusOnEntry);

  const [entry] = useState(readLocation);
  const [page, setPage] = useState<string>(entry.page),
    [requestedProject, setProject] = useState(() => {
      const saved = savedSelection("project");
      return entry.project || (saved === "travel" && !localStorage.getItem("multiturnlens.project-choice-v2") ? "" : saved) || "";
    }),
    [rev, bump] = useState(0),
    [tick, T] = useState(0),
    [selected, S] = useState(entry.run),
    [idx, I] = useState(entry.idx),
    [round, setRound] = useState(entry.turn),
    [msg, M] = useState(""),
    [busy, B] = useState(false),
    [menu, U] = useState(false),
    [modal, P] = useState<"" | "create" | "delete">(""),
    [catalogVersion, updateCatalog] = useState(0),
    [name, N] = useState(""),
    [pick, setPick] = useState<string[]>([]);
  const [guide, setGuide] = useState(() => {
    const saved = localStorage.getItem("multiturnlens.guide");
    return saved === "active" || (!saved && entry.page === "overview" && (!entry.project || entry.project === "example"));
  });
  function showGuide(open: boolean) {
    setGuide(open);
    localStorage.setItem("multiturnlens.guide", open ? "active" : "closed");
  }
  const deployment = useData<Data>("config", rev);
  const hosted = Boolean(deployment.data?.hosted);
  const pq = useData<Data[]>("projects?include_deleted=true&v=" + catalogVersion);
  const activeProjects = (pq.data || []).filter(p => !p.deleted);
  const deletedProjects = (pq.data || []).filter(p => p.deleted);
  const currentProject = activeProjects.find(p => p.id === requestedProject) || activeProjects.find(p => p.id === "example") || activeProjects[0];
  const project = currentProject?.id || "";
  const demo = project === "travel";
  useEffect(() => {
    if (pendingFocus.current && (pq.data || pq.error)) {
      pendingFocus.current = false;
      pageTitle.current?.focus({ preventScroll: true });
    }
  }, [pq.data, pq.error]);
  const [productSelection, setProductSelection] = useState<Record<string,string>>({});
  function rememberProduct(id:string) {
    setProductSelection(prev => ({...prev,[project]:id}));
    localStorage.setItem("multiturnlens.product."+project,id);
  }
  useEffect(() => {
    if (project) {
      localStorage.setItem("multiturnlens.project",project);
      localStorage.setItem("multiturnlens.project-choice-v2","1");
    }
    setPick([]);
  },[project]);
  function openProject(id: string, target = "overview") {
    setProject(id); setPage(target); U(false); I(0); setRound(0); S("");
    history.replaceState(null, "", "#" + target + (id ? "?project=" + encodeURIComponent(id) : ""));
    window.scrollTo(0, 0);
  }
  const projectDialog = useRef<HTMLDialogElement>(null);
  const menuButton = useRef<HTMLButtonElement>(null);
  const closeMenu = (restoreFocus = false) => {
    U(false);
    if (restoreFocus) requestAnimationFrame(() => menuButton.current?.focus());
  };
  useEffect(() => {
    if (modal) projectDialog.current?.showModal();
  }, [modal]);
  useEffect(() => {
    if (!menu) return;
    const close = () => U(false);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !modal) {
        closeMenu(true);
      }
    };
    const desktop = matchMedia("(min-width: 801px)");
    desktop.addEventListener("change", close);
    document.addEventListener("keydown", onKey);
    return () => {
      desktop.removeEventListener("change", close);
      document.removeEventListener("keydown", onKey);
    };
  }, [menu, modal]);
  const sq = useData<Data[]>(project ? scoped("scenarios",project) : null, rev),
    products = useData<Data[]>(project ? scoped("products",project) : null, rev),
    rq = useData<Data[]>(project ? scoped("runs",project) : null, rev + tick),
    eq = useData<Data>(project ? scoped("studies",project) : null, rev);
  useEffect(() => {
    const fn = () => {
      const link = readLocation();
      setPage(link.page);
      if (link.project) {
        setProject(link.project);
        if (link.run || link.project !== project) {
          S(link.run); I(link.idx); setRound(link.turn);
        }
      }
    };
    window.addEventListener("hashchange", fn);
    return () => window.removeEventListener("hashchange", fn);
  }, [project]);
  useEffect(() => {
    if (msg) {
      const id = setTimeout(() => M(""), 6500);
      return () => clearTimeout(id);
    }
  }, [msg]);
  const go = (s: string) => {
    const query = new URLSearchParams({project});
    location.hash = s + "?" + query;
    setPage(s);
    U(false);
    window.scrollTo(0, 0);
  };
  const refresh = () => bump((x) => x + 1);
  const run = async (f: () => Promise<any>, success?: string) => {
    B(true);
    try {
      await f();
      if (success) M(success);
    } catch (e) {
      M((e as Error).message);
    } finally {
      B(false);
    }
  };
  const choose = (r: string, i = 0, turn = 0) => {
    S(r);
    I(i);
    setRound(turn);
    if (page === "diagnosis") {
      const params = new URLSearchParams({
        project,
        run: r,
        case: String(i),
        turn: String(turn),
      });
      history.replaceState(null, "", "#diagnosis?" + params);
    }
  };
  const active = nav.find((x) => x[0] === page) || nav[0];
  const stepIndex = nav.indexOf(active);
  const touring = guide && !!project;
  const c: Ctx = {
    hosted,
    project,
    products: products.data || [],
    product: productSelection[project] || savedSelection("product."+project) || "",
    chooseProduct: rememberProduct,
    runs: rq.data || [],
    scenarios: sq.data || [],
    studies: eq.data || {},
    refresh,
    go,
    select: choose,
    selected,
    idx,
    notice: M,
    run,
    busy,
    pick,
    setPick,
  };
  const pending =
    rq.data?.some((r) => ["queued", "running"].includes(r.status)) || false;
  useEffect(() => {
    if (!pending) return;
    const timer = setInterval(() => T((v) => v + 1), 850);
    return () => clearInterval(timer);
  }, [pending]);
  const query = [pq, sq, rq, eq, products].find((q) => !q.data);
  return (
    <div className="shell" data-guide={touring ? active[0] : undefined}>
      <aside
        id="workspace-navigation"
        aria-label="工作空间导航"
        className={menu ? "open" : ""}
      >
        <div className="sidebar-inner">
        <div className="brand-row">
          <div className="brand">
            <i>
              <Aperture size={19} />
            </i>
            MultiTurnLens
          </div>
          <button
            type="button"
            className="iconbtn drawer-close"
            aria-label="关闭导航菜单"
            onClick={() => closeMenu(true)}
          >
            <X size={18} />
          </button>
        </div>
        <div className="project-switch">
          <span className="project-icon" aria-hidden="true">
            <Layers3 size={16} />
          </span>
          <select
            aria-label="当前项目"
            title={currentProject?.name || "当前项目"}
            value={project}
            onChange={(e) => {
              setProject(e.target.value);
              S("");
              I(0);
              setRound(0);
              history.replaceState(null, "", "#" + page + "?project=" + encodeURIComponent(e.target.value));
            }}
          >
            {!activeProjects.length && <option value="">暂无项目</option>}
            {activeProjects.map(
              (p) => (
                <option key={p.id} value={p.id}>
                  {p.name}{p.id === "travel" ? "（示例项目）" : ""}
                </option>
              ),
            )}
          </select>
          <button
            className="iconbtn"
            aria-label="创建项目"
            title="创建项目"
            onClick={() => P("create")}
          >
            <Plus size={15} />
          </button>
          <button className="iconbtn" aria-label="删除项目" title="删除当前项目"
            disabled={!project} onClick={() => P("delete")}><Trash2 size={15} /></button>
        </div>
        <div className="nav-label">工作空间</div>
        {nav.map(([key, title, Icon], i) => (
          <React.Fragment key={key}>
            {i === 5 && <div className="nav-label next">评估与分析</div>}
            <button
              aria-current={active[0] === key ? "page" : undefined}
              className={"nav " + (active[0] === key ? "on" : "")}
              onClick={() => go(key)}
            >
              <Icon size={17} aria-hidden="true" />
              {title}
            </button>
          </React.Fragment>
        ))}
        <div className="sidefoot">
          <span className="live" />
          {hosted ? "此浏览器的工作区" : "本地工作空间"}<span className="mono">v0.2</span>
        </div>
        </div>
      </aside>
      {menu && (
        <button
          className="scrim"
          aria-label="关闭导航"
          onClick={() => closeMenu(true)}
        />
      )}
      <main className={page + "-page"} inert={menu}>
        <div className="top">
          <button
            className="mobile iconbtn"
            aria-label="菜单"
            ref={menuButton}
            aria-controls="workspace-navigation"
            aria-expanded={menu}
            onClick={() => U(!menu)}
          >
            <Menu size={19} />
          </button>
          <span
            className="current-project"
            title={currentProject?.name || "工作空间"}
          >
            {pq.data?.find((item) => item.id === project)?.name || "工作空间"}
          </span>
          <ChevronRight size={14} aria-hidden="true" />
          <strong>{active[1]}</strong>
          <button className="guide-launch" onClick={() => {showGuide(true);go("overview");}}>
            <CircleHelp size={15} aria-hidden="true"/>新手指引
          </button>
          <span className="topright">
            <span className="live" />
            {hosted ? "访客工作区" : "本地环境"}
          </span>
        </div>
        <div className="content" key={project}>
          <div className="pagehead">
            <div>
              <h1 ref={pageTitle} tabIndex={-1}>{active[1]}</h1>
              {page !== "diagnosis" && <p>{(!demo && customerSubtitles[active[0]]) || subtitles[active[0]]}</p>}
            </div>
            {page === "overview" && demo && (
              <button className="primary" onClick={() => go("workbench")}>
                <Plus size={17} />
                新建测试
              </button>
            )}
          </div>
          {touring && <section className="guide-card" aria-label="新手指引">
            <div className="guide-count">新手指引 · {stepIndex + 1} / {nav.length}
              <button className="link" onClick={() => showGuide(false)}>跳过指引</button>
            </div>
            <h2>{guideCopy[active[0]][0]}</h2>
            <p>{stepIndex === 0 && project === "example" && "你现在看到的是免费的通用助手示例。"}{guideCopy[active[0]][1]}</p>
            <div className="actions">
              {stepIndex === 0 && <button className="guide-secondary" onClick={() => {showGuide(true);P("create");}}>创建我的项目</button>}
              {stepIndex > 0 && <button onClick={() => go(nav[stepIndex-1][0])}>上一步</button>}
              {stepIndex < nav.length - 1
                ? <button onClick={() => {showGuide(true);go(nav[stepIndex+1][0]);}}>下一步 · {nav[stepIndex+1][1]} <ChevronRight size={16}/></button>
                : <button className="primary" onClick={() => {showGuide(false);go("overview");}}>完成指引</button>}
            </div>
          </section>}
          {pq.data && !project ? (
            <Box title="当前没有项目"><button onClick={() => P("create")}>创建或恢复项目</button></Box>
          ) : query ? (
            <Wait q={query} />
          ) : page === "overview" ? (
            demo ? <Overview c={c} /> : project === "example" ? <ExampleOverview c={c} create={() => P("create")} touring={touring}/> : <CustomerOverview c={c} />
          ) : page === "agents" ? (
            <Connections c={c} />
          ) : page === "scenarios" ? (
            <Editor c={c} />
          ) : page === "workbench" ? (
            <Workbench key={project} c={c} />
          ) : page === "diagnosis" ? (
            <Diagnosis c={c} round={round} />
          ) : page === "audit" ? (
            <Audit c={c} />
          ) : (
            <Fault c={c} />
          )}
        </div>
      </main>
      {msg && (
        <div role="status" className="toast">
          {msg}
          <button aria-label="关闭提示" onClick={() => M("")}>
            ×
          </button>
        </div>
      )}
      {modal && (
        <dialog
          className="dialog"
          ref={projectDialog}
          aria-labelledby="project-dialog-title"
          onCancel={() => P("")}
        >
          {modal === "delete" ? <>
            <h2 id="project-dialog-title">删除项目「{currentProject?.name}」？</h2>
            <p>项目会移入回收站。可从左上角「＋」恢复产品连接、题目和测试记录。</p>
            {pending && <p>本项目正在运行的测试会继续执行。</p>}
            <div className="actions"><button autoFocus onClick={() => P("")}>取消</button>
              <button className="danger-action" disabled={busy} onClick={() => run(async () => {
                await api("projects/" + project + "/trash", {});
                openProject(activeProjects.find(p => p.id !== project)?.id || "");
                updateCatalog(v => v + 1); P("");
              }, "项目已移入回收站")}>确认删除</button></div>
          </> : <><form
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                const r = await api("projects", { name });
                openProject(r.id, guide ? "agents" : "overview");
                updateCatalog(v => v + 1); P("");
                N("");
                refresh();
              }, "项目已创建");
            }}
          >
            <h2 id="project-dialog-title">创建测试项目</h2>
            <Field label="项目名称">
              <input
                autoFocus
                required
                value={name}
                onChange={(e) => N(e.target.value)}
              />
            </Field>
            <div className="actions">
              <button type="button" onClick={() => P("")}>
                取消
              </button>
              <button className="primary" disabled={busy}>创建</button>
            </div>
          </form>
          {!!deletedProjects.length && <details><summary>项目回收站（{deletedProjects.length}）</summary>
            {deletedProjects.map(p => <div className="statline" key={p.id}><span>{p.name}</span>
              <button disabled={busy} aria-label={"恢复项目 " + p.name} onClick={() => run(async () => {
                await api("projects/" + p.id + "/restore", {});
                openProject(p.id); updateCatalog(v => v + 1); P("");
              }, "项目已恢复")}>恢复</button></div>)}
          </details>}</>}
        </dialog>
      )}
    </div>
  );
}
const customerSubtitles: Record<string,string> = {
  overview:"接入产品，准备业务场景，查看本项目的测试进度。",
  agents:"连接产品的对话接口，用两轮试聊验证连接。规则回复、固定模板和大模型生成的回复都可以测试。",
  scenarios:"写下用户会怎样改主意，以及产品每轮应该怎样回应。",
  audit:"查找一道题，选择要复核的测试记录和轮次。",
  fault:"选两次测试，看同一道题在哪一轮变好或变差。",
};
function runStatusTone(status: string) {
  return status === "done"
    ? "green"
    : status === "error"
      ? "red"
      : status === "running" || status === "queued"
        ? "accent"
        : status === "budget_stop" || status === "paused"
          ? "gold"
          : "";
}
function ExampleOverview({c,create,touring}:{c:Ctx;create:()=>void;touring:boolean}) {
  const workbench = "#workbench?project=example&product=general-example";
  return <>
    <Box title="通用助手（示例）" extra={<Pill tone="accent">免费示例 · 无需密钥</Pill>}>
      <p>用会议、快递或学习计划试一次。这个助手按固定规则记便签，你可以看它在用户改口后还记得哪些条件。体验示例免费，无需密钥。</p>
      <div className="example-hero-meta" aria-label="示例体验路径">
        <Pill>1. 选示例或 100 道公共题库</Pill>
        <Pill>2. 试跑单题或成组批量测试</Pill>
        <Pill>3. 逐轮核对用户原话与判定依据</Pill>
      </div>
      <div className="actions">
        <a className="button primary" href={workbench}>试跑示例</a>
        <a className="button" href={workbench+"&scope=batch&library=open"}>浏览公共题库</a>
        {!touring && <button onClick={create}>创建我的项目</button>}
      </div>
    </Box>
    {!!c.runs.length && <Box title="最近的示例测试">
      <div className="run-quick-list">
        {c.runs.slice(0,5).map(r => (
          <div className="run-quick-row" key={r.id}>
            <button className="link" onClick={()=>{c.select(r.id);c.go("diagnosis");}}>查看逐轮记录 · {r.id}</button>
            <span className="run-quick-meta">
              <Pill tone={runStatusTone(r.status)}>{statuses[r.status]}</Pill>
              <span>{r.stats.complete}/{r.planned} 段 · {r.recorded_turns} 轮</span>
            </span>
          </div>
        ))}
      </div>
    </Box>}
  </>;
}
function CustomerOverview({c}:{c:Ctx}) {
  const completed = c.runs.reduce((n,r)=>n+r.stats.valid,0);
  const passed = c.runs.reduce((n,r)=>n+r.stats.pass,0);
  const step = !c.products.length ? ["接入第一个产品","agents"] : !c.scenarios.length ? ["创建测试场景","scenarios"] : ["去测试工作台","workbench"];
  return <>
    <div className="cards">
      {[[c.products.length,"已接入产品"],[c.scenarios.length,"项目场景"],[c.runs.length,"测试记录"]].map(([n,label])=>
        <div key={label} className="metric"><span>{label}</span><strong>{n}</strong></div>)}
    </div>
    {completed > 0 && <p>本项目完整有效的 {completed} 个案例中，{passed} 个在最后一轮通过（末轮通过率 {pct(passed, completed)}）。</p>}
    <Box title={c.runs.length ? "最近测试" : "还没有测试记录"}>
      {c.runs.length ? (
        <div className="run-quick-list">
          {c.runs.slice(0,5).map(r=>(
            <div className="run-quick-row" key={r.id}>
              <button className="link" onClick={()=>{c.select(r.id); c.go("diagnosis");}}>{r.config.product_name || modes[r.config.mode]} · {r.id}</button>
              <span className="run-quick-meta">
                <Pill tone={runStatusTone(r.status)}>{statuses[r.status]}</Pill>
                <span>{r.recorded_turns} 轮</span>
              </span>
            </div>
          ))}
        </div>
      ) : (
        <>
          <p>{!c.products.length ? "先添加产品的对话接口，然后为它创建一道业务题。" : "用自己的业务编写场景，或从模板开始。首次测试完成后，在这里查看记录。"}</p>
          <div className="step-track" aria-label="项目准备进度">
            <div className={"step-tile " + (c.products.length ? "done" : "current")}>
              <b>1. 接入产品</b>
              <small>{c.products.length ? `已接入 ${c.products.length} 个产品` : "填写对话接口并用两轮试聊验证"}</small>
            </div>
            <div className={"step-tile " + (c.scenarios.length ? "done" : c.products.length ? "current" : "")}>
              <b>2. 准备场景</b>
              <small>{c.scenarios.length ? `已准备 ${c.scenarios.length} 段场景` : "新建业务场景或从模板库选取"}</small>
            </div>
            <div className={"step-tile " + (c.products.length && c.scenarios.length ? "current" : "")}>
              <b>3. 运行与诊断</b>
              <small>单题或批量运行后逐轮核对证据</small>
            </div>
          </div>
        </>
      )}
      <div className="actions">
        <button className="primary" onClick={()=>c.go(step[1])}>{step[0]}</button>
      </div>
    </Box>
  </>;
}
function Overview({ c }: { c: Ctx }) {
  const [mode, m] = useState(c.runs.some(r=>r.config.mode==="mock") ? "mock" : (c.runs[0]?.config.mode || "mock"));
  const runs = c.runs.filter((r) => r.config.mode === mode);
  const sum = (k: string) => runs.reduce((s, r) => s + r.stats[k], 0);
  const tokens = runs.reduce((s, r) => s + r.usage.tokens, 0),
    cost = runs.reduce((s, r) => s + r.usage.cost, 0);
  const matches = c.studies.meta?.metrics;
  const cards = [
    [
      "任务成功率",
      pct(sum("pass"), sum("valid")),
      sum("pass") + " / " + sum("valid") + " 条完整有效案例末轮通过",
    ],
    [
      "意图遵循率",
      pct(sum("adherent"), sum("turns")),
      sum("adherent") + " / " + sum("turns") + " 个有效轮次通过",
    ],
    ["已完成案例", String(sum("complete")), sum("n") + " 条已记录轨迹"],
    [
      "估算运行费用",
      runs.some(r=>r.usage.cost === null) ? "见服务商账单" : mode === "http" ? "由产品端核算" : "¥" + cost.toFixed(2),
      mode === "http" ? "此连接只记录对话与业务证据" : tokens.toLocaleString() + " 个模型 token",
    ],
  ] as const;
  const byProduct = mode === "http";
  const groupKey = (r:Data) => byProduct ? r.config.product_id : r.config.agent;
  const groupIds:string[] = byProduct ? Array.from(new Set(runs.map(groupKey))) : ["T0", "T1", "T2"];
  const g = groupIds.map((id) => {
    const rs = runs.filter((r) => groupKey(r) === id);
    const v = byProduct ? rs[0]?.config.product_name || id : id;
    return {
      v,
      n: rs.reduce((s, r) => s + r.stats.valid, 0),
      p: rs.reduce((s, r) => s + r.stats.pass, 0),
    };
  });
  const failures: Data = {};
  runs.forEach((r) =>
    Object.entries(r.stats.failure_types).forEach(
      ([k, n]) => (failures[k] = (failures[k] || 0) + Number(n)),
    ),
  );
  return (
    <>
      <div className="sectionline">
        <div className="subhead">本项目的测试结果</div>
        <div className="seg">
          {Object.entries(modes)
            .filter(
              ([k]) =>
                ["mock", "local"].includes(k) ||
                c.runs.some((r) => r.config.mode === k),
            )
            .map(([k, v]) => (
              <button
                aria-pressed={mode === k}
                className={mode === k ? "sel" : ""}
                onClick={() => m(k)}
                key={k}
              >
                {v}
              </button>
            ))}
        </div>
      </div>
      <div className="cards">
        {cards.map(([title, value, foot]) => (
          <div className="metric" key={title}>
            <div>
              <span>{title}</span>
            </div>
            <strong>{value}</strong>
            <small>{foot}</small>
          </div>
        ))}
      </div>
      <div className="twocol">
        <Box title={byProduct ? "各产品的任务成功率" : "各版本的任务成功率"}>
          <div className="version-chart">
            {g.map(({ v, n, p }) => (
              <div className="version-row" key={v}>
                <span>{v}</span>
                <div className="version-track" aria-hidden="true">
                  <i style={{ width: (n ? (p / n) * 100 : 0) + "%" }} />
                </div>
                <strong>{pct(p, n)}</strong>
                <small>
                  {p} / {n} 例
                </small>
              </div>
            ))}
          </div>
          <div className="foot">
            成功数 / 完整有效案例数。要比较同一批题，打开「版本回归」。
          </div>
        </Box>
        <section className="auditcard">
          <h2>评测系统能发现多少问题？</h2>
          <div className="audit-count">
            <strong>{matches?.tp ?? "—"}</strong>
            <span>
              {" "}
              /{" "}
              {matches
                ? matches.tp + matches.fn + matches.abstained_positive
                : "—"}
            </span>
          </div>
          <p>
            已知缺陷中被明确检出的数量
            {matches && (
              <>
                ，检出率{" "}
                {pct(
                  matches.tp,
                  matches.tp + matches.fn + matches.abstained_positive,
                )}
              </>
            )}
            。
          </p>
          <button onClick={() => c.go("audit")}>
            <ShieldCheck size={15} />
            查看审计证据
          </button>
        </section>
      </div>
      <div className="twocol lower">
        <Box
          title="最近测试"
          extra={
            <button className="link" onClick={() => c.go("workbench")}>
              工作台
            </button>
          }
        >
          {runs.length ? (
            <div className="tablewrap">
              <table>
                <thead>
                  <tr>
                    <th>测试任务</th>
                    <th>案例</th>
                    <th>状态</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {runs.slice(0, 5).map((r) => (
                    <tr key={r.id}>
                      <td>
                        <strong>
                          {r.config.product_name || r.config.agent} ·{" "}
                          {r.config.study ? "版本回归" : "意图测试"}
                        </strong>
                        <small>{r.id}</small>
                      </td>
                      <td>
                        {r.stats.complete}/{r.planned}
                      </td>
                      <td>
                        <Pill
                          tone={
                            r.status === "done"
                              ? "green"
                              : r.status === "error"
                                ? "red"
                                : r.status === "budget_stop" ||
                                    r.status === "paused"
                                  ? "gold"
                                  : ""
                          }
                        >
                          {statuses[r.status]}
                        </Pill>
                      </td>
                      <td>
                        <button
                          aria-label={"诊断 " + r.id}
                          className="iconbtn"
                          onClick={() => {
                            c.select(r.id);
                            c.go("diagnosis");
                          }}
                        >
                          <ExternalLink size={16} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty>此分组暂无运行。新建测试后可查看记录。</Empty>
          )}
        </Box>
        <Box title="失败类型">
          <div className="fail-list">
            {Object.entries(failures)
              .sort((a, b) => b[1] - a[1])
              .slice(0, 4)
              .map(([k, v]) => (
                <div key={k}>
                  <div>
                    <span>{k}</span>
                    <b>{v}</b>
                  </div>
                  <div className="track">
                    <i
                      style={{
                        width:
                          (v / Math.max(...Object.values(failures))) * 100 +
                          "%",
                      }}
                    />
                  </div>
                </div>
              ))}
            {!Object.keys(failures).length && (
              <Empty>此分组暂无明确失败。</Empty>
            )}
          </div>
          <div className="foot">
            模拟器无效 {sum("invalid")} / {sum("n")} 条，另有{" "}
            {sum("audit_review")} 条待审。
          </div>
        </Box>
      </div>
    </>
  );
}
const welcomeSeen = "multiturnlens.welcome-seen";

function shouldShowWelcome() {
  return location.hash === "#welcome" || (!location.hash && !localStorage.getItem(welcomeSeen));
}

function App() {
  const [welcome, setWelcome] = useState(shouldShowWelcome);
  const enteredFromWelcome = useRef(false);

  useEffect(() => {
    const update = () => setWelcome(shouldShowWelcome());
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);

  useEffect(() => {
    if (!welcome) localStorage.setItem(welcomeSeen, "1");
  }, [welcome]);

  return welcome
    ? <Welcome onEnter={() => { enteredFromWelcome.current = true; }} />
    : <Main focusOnEntry={enteredFromWelcome.current} />;
}

createRoot(document.getElementById("root")!).render(<App />);
