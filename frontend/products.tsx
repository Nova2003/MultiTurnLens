import React, { useState } from "react";
import { SampleGuide } from "./sampleGuide";
import { api, Box, Ctx, Data, Field, scoped } from "./shared";

const officialDeepSeek = (url: string) => ["https://api.deepseek.com", "https://api.deepseek.com/v1"].includes(url.trim().replace(/\/+$/, ""));

const defaults: Data = {
  name: "",
  endpoint: "",
  connector: "http",
  project_key: false,
  protocol: "messages",
  message_field: "message",
  history_field: "messages",
  session_field: "session_id",
  session_path: "session_id",
  reply_path: "choices.0.message.content",
  model: "",
  state_url: "",
  token: "",
  clear_token: false,
};
function mappingKeys(protocol: string) {
  if (protocol === "messages") return ["reply_path", "history_field"];
  if (protocol === "history") return ["reply_path", "message_field", "history_field"];
  if (protocol === "session") return ["reply_path", "message_field", "session_field", "session_path"];
  return [];
}

export function ProductConnections({ c }: { c: Ctx }) {
  const demo = c.project === "travel";
  const [form, setForm] = useState<Data | null>(null);
  const [edit, setEdit] = useState("");
  const [imported, setImported] = useState(false);
  const [guideVersion, setGuideVersion] = useState(0);
  const [sendModel, setSendModel] = useState(false);
  const [trial, setTrial] = useState<Data | null>(null);
  const external = c.products.filter((p) => p.modes.includes("http"));
  const [selected, select] = useState(() => new URLSearchParams(location.hash.split("?")[1]).get("product") || c.product || (!demo ? external[0]?.id : "") || "");
  const current = external.find((p) => p.id === selected);
  function start(product?: Data) {
    setForm(
      Object.fromEntries(
        Object.keys(defaults).map((k) => [k, product?.[k] ?? defaults[k]]),
      ),
    );
    setEdit(product?.id || "");
    setImported(false);
    setGuideVersion(v => v + 1);
    setSendModel(Boolean(product?.model));
    setTrial(null);
  }
  const field = (
    key: string,
    label: string,
    placeholder = "",
    type = "text",
  ) => (
    <Field label={label}>
      <input
        type={type}
        value={form?.[key] ?? ""}
        placeholder={placeholder}
        autoComplete={type === "password" ? "new-password" : "off"}
        onChange={(e) => {
          const value = e.target.value;
          setForm({...form, [key]: value, ...(key === "endpoint" ? {token: "", project_key: Boolean(form?.project_key) && officialDeepSeek(value)} : {})});
        }}
      />
    </Field>
  );
  return (
    <Box
      title={demo ? "产品与回答模型" : "本项目的产品"}
      extra={
        <button className="link" onClick={() => start()}>
          ＋ 新增产品
        </button>
      }
    >
      {(
        <>
          {external.length > 0 && (
            <Field label="已保存的产品">
              <select
                value={selected}
                onChange={(e) => {
                  select(e.target.value); c.chooseProduct(e.target.value);
                  setTrial(null);
                  setForm(null);
                }}
              >
                <option value="">选择产品</option>
                {external.map((p) => (
                  <option value={p.id} key={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </Field>
          )}
          {!external.length && !form && (
            <p>添加产品的对话接口后，可以在工作台用同一段会话测试它。</p>
          )}
          {current && !form && (
            <>
              <div className="product-summary-grid">
                <div>
                  <small>{current.connector === "aichat" ? "模型服务" : "产品接口"}</small>
                  <strong>{current.endpoint}</strong>
                </div>
                <div>
                  <small>回答方式</small>
                  <strong>{current.model && current.model !== "default" ? current.model : "由被测产品自行回答"}</strong>
                </div>
              </div>
              <p>连接测试会发两条消息。第一条检查能否收到回复，第二条检查产品能否记住上一条里的编号。</p>
              <div className="actions">
                <button
                  className="primary"
                  disabled={c.busy}
                  onClick={() =>
                    c.run(async () => {
                      setTrial(null);
                      setTrial(
                        await api(scoped("products/" + current.id + "/trial", c.project), {}),
                      );
                    })
                  }
                >
                  连接测试
                </button>
                <button onClick={() => start(current)}>编辑连接</button>
                <a
                  className="button"
                  href={
                    "#workbench?project=" +
                    encodeURIComponent(c.project) +
                    "&product=" +
                    current.id
                  }
                >
                  去工作台测试
                </a>
              </div>
              {trial && (
                <section aria-label="连接测试记录">
                  <h3>
                    {trial.remembered
                      ? "第二轮正确复述了第一轮的编号"
                      : "收到两轮回复，编号需要核对"}
                  </h3>
                  {trial.turns.map((t: Data, i: number) => (
                    <details key={i} open>
                      <summary>
                        第 {i + 1} 轮 · 已带入{" "}
                        {t.output.internal.previous_turns} 轮对话
                      </summary>
                      <p>{t.user}</p>
                      <p>{t.output.raw}</p>
                      <details>
                        <summary>实际发送的 JSON</summary>
                        <pre>
                          {JSON.stringify(t.output.internal.request, null, 2)}
                        </pre>
                      </details>
                    </details>
                  ))}
                </section>
              )}
            </>
          )}
          {form && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                c.run(async () => {
                  const result = await api(
                    scoped(edit ? "products/" + edit + "/edit" : "products", c.project),
                    {
                      ...form,
                      // Unused mapping fields still have validated defaults on the server.
                      ...Object.fromEntries(["reply_path","message_field","history_field","session_field","session_path"]
                        .filter(k => !mappingKeys(form.protocol).includes(k)).map(k => [k, defaults[k]])),
                      expected_revision: edit ? current?.revision : undefined,
                    },
                  );
                  select(result.id); c.chooseProduct(result.id);
                  setForm(null);
                  setTrial(null);
                  c.refresh();
                }, "连接已保存");
              }}
            >
              <div className="formgrid">
                {!c.hosted && (demo || form.connector === "aichat") && <Field label="接入方式">
                  <select value={form.connector} onChange={e=>{
                    const connector=e.target.value;
                    setForm({...defaults, name:form.name, connector});
                    setSendModel(false);
                    setImported(false);
                  }}>
                    <option value="http">已有产品，使用它的对话接口</option>
                    <option value="aichat">运行 AIChat，连接我自己的模型服务</option>
                  </select>
                </Field>}
                {field("name","产品名称","例如 我的写作助手")}
                {form.connector === "aichat" ? <>
                  {field("endpoint","模型服务地址（Base URL）","例如 https://api.deepseek.com 或本地服务的 /v1","url")}
                  {field("model","模型 ID","填写模型服务实际提供的名称")}
                  <Field label="模型服务密钥来源"><select value={form.project_key ? "project" : "own"}
                    onChange={e=>setForm({...form, project_key:e.target.value==="project",token:""})}>
                    <option value="own">使用我自己的 API Key</option>
                    <option value="project" disabled={!officialDeepSeek(form.endpoint)}>使用此工作区已配置的 DeepSeek 密钥</option>
                  </select></Field>
                  {!form.project_key && field("token","模型服务 API Key","本地服务允许免密时可留空","password")}
                  <small>支持兼容 OpenAI Chat Completions 的服务。测试经过本机 AIChat，使用你填写的模型。</small>
                </> : <>
                <SampleGuide key={guideVersion} endpoint={form.endpoint} reply={form.reply_path}
                  chooseReply={path => setForm({...form, reply_path: path})} apply={(map, endpoint) => {
                  setForm({...form, ...map, ...(endpoint && endpoint !== form.endpoint ? {endpoint, token:""} : {})});
                  setImported(true);
                }} />
                <div>
                  {field("endpoint","对话接口地址","https://…/chat","url")}
                  <small className="endpoint-help">填写产品接收聊天消息的完整 POST 地址。只有聊天网页时，可展开上方的索取说明。</small>
                </div>
                <Field label="如何延续对话">
                  <select
                    value={form.protocol}
                    onChange={(e) => {
                      const v = e.target.value;
                      setForm({
                        ...form,
                        protocol: v,
                        ...(imported ? {} : {
                          history_field: v === "messages" ? "messages" : "history",
                          reply_path: v === "messages" ? "choices.0.message.content" : "answer",
                        }),
                      });
                    }}
                  >
                    <option value="" disabled>请选择对方接口的续聊方式</option>
                    <option value="messages">发送完整消息列表</option>
                    <option value="history">本轮问题和历史分开传</option>
                    <option value="session">沿用产品返回的会话编号</option>
                  </select>
                </Field>
                {field("reply_path", "回复所在字段", "例如 data.answer")}
                {(form.protocol === "history" || form.protocol === "session") &&
                  field("message_field", "本轮提问字段")}
                {(form.protocol === "history" || form.protocol === "messages") &&
                  field(
                    "history_field",
                    form.protocol === "messages"
                      ? "消息列表字段"
                      : "历史对话字段",
                  )}
                {form.protocol === "session" && (
                  <>
                    {field("session_field", "请求中的会话字段")}
                    {field("session_path", "返回的会话编号字段")}
                  </>
                )}
                {field(
                  "token",
                  "Bearer 密钥（可选）",
                  edit ? "地址相同时留空沿用原密钥" : "",
                  "password",
                )}
                {c.hosted && <small>产品密钥与测试对话会保存在站主电脑上，请使用专用测试密钥和脱敏数据。</small>}
                <Field label="回答方式"><select value={sendModel ? "specify" : "inherit"} onChange={e=>{
                  setSendModel(e.target.value==="specify");setForm({...form, model:""});
                }}>
                  <option value="inherit">由被测产品自行回答</option>
                  <option value="specify">指定产品接口支持的模型 ID</option>
                </select>
                  {!sendModel && <small>使用固定规则或自带模型的产品都可以选这一项。</small>}
                </Field>
                {sendModel && field("model","模型 ID","填写此产品接口支持的名称")}
                </>}
              </div>
              {edit && current?.has_token && (
                <label>
                  <input
                    type="checkbox"
                    checked={Boolean(form.clear_token)}
                    onChange={(e) =>
                      setForm({ ...form, clear_token: e.target.checked })
                    }
                  />{" "}
                  清除已保存的密钥
                </label>
              )}
              {form.connector !== "aichat" && <details className="settings-fold">
                <summary>读取测试业务状态</summary>
                {field(
                  "state_url",
                  "只读状态接口（可选）",
                  "同一服务上测试订单的 GET 地址",
                  "url",
                )}
                <small>
                  每轮回复后读取同一条测试记录。可以在场景里指定要核对的字段。
                </small>
              </details>}
              <div className="actions">
                <button
                  type="submit"
                  className="primary"
                  disabled={
                    c.busy || !form.name.trim() || !form.endpoint.trim() ||
                    (form.connector === "http" && (!form.protocol || mappingKeys(form.protocol).some(k => !form[k]?.trim()))) ||
                    ((form.connector==="aichat" || sendModel) && !form.model.trim())
                  }
                >
                  保存连接
                </button>
                <button type="button" onClick={() => setForm(null)}>
                  收起
                </button>
              </div>
            </form>
          )}
        </>
      )}
    </Box>
  );
}
