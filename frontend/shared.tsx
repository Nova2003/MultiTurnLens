import React, { useEffect, useRef, useState } from "react";
import { AlertCircle, LoaderCircle, RefreshCw } from "lucide-react";
export type Data = Record<string, any>;
export async function api(path: string, body?: unknown) {
  const res = await fetch(
    "/api/" + path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  ).catch((error) => {
    if (error instanceof TypeError) throw Error("无法连接到 MultiTurnLens，请稍后重试。");
    throw error;
  });
  let data;
  try {
    data = await res.json();
  } catch {
    throw Error("服务未返回有效数据，请刷新重试。");
  }
  if (!res.ok)
    throw Error(
      typeof data.detail === "string"
        ? data.detail
        : JSON.stringify(data.detail),
    );
  return data;
}
export function useData<T>(path: string | null, rev = 0) {
  const [data, set] = useState<T | null>(null),
    [error, err] = useState(""),
    [retry, inc] = useState(0);
  const last = useRef<string | null>(null);
  useEffect(() => {
    let live = true;
    if (last.current !== path) set(null);
    last.current = path;
    err("");
    if (!path) return;
    api(path)
      .then((x) => live && set(x))
      .catch((e) => live && err(e.message));
    return () => {
      live = false;
    };
  }, [path, rev, retry]);
  return { data: last.current === path ? data : null, error, retry: () => inc((x) => x + 1) };
}
export function Wait({ q }: { q: { error: string; retry: () => void } }) {
  return (
    <div className="wait">
      {q.error ? (
        <>
          <AlertCircle />
          {q.error}
          <button onClick={q.retry}>
            <RefreshCw size={15} />
            重试
          </button>
        </>
      ) : (
        <>
          <LoaderCircle className="spin" />
          正在读取工作区…
        </>
      )}
    </div>
  );
}
export function Box({
  children,
  title,
  extra,
}: {
  children: React.ReactNode;
  title?: string;
  extra?: React.ReactNode;
}) {
  return (
    <section className="box">
      {title && (
        <div className="boxhead">
          <h2>{title}</h2>
          {extra}
        </div>
      )}
      {children}
    </section>
  );
}
export function Pill({
  children,
  tone = "",
}: {
  children: React.ReactNode;
  tone?: string;
}) {
  return <span className={"pill " + tone}>{children}</span>;
}
export function Empty({ children }: { children: React.ReactNode }) {
  return <div className="empty">{children}</div>;
}
export function Field({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
    </label>
  );
}
export function Json({ data }: { data: any }) {
  return <pre>{JSON.stringify(data, null, 2)}</pre>;
}
export function download(name: string, obj: any) {
  const url = URL.createObjectURL(
    new Blob(
      [
        name.endsWith(".jsonl")
          ? obj.map((x: any) => JSON.stringify(x)).join("\n") + "\n"
          : JSON.stringify(obj, null, 2),
      ],
      { type: "application/json" },
    ),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
export const pct = (n: number, d: number) =>
  d ? Math.round((100 * n) / d) + "%" : "—";
export const modes: Data = {
  example: "规则示例",
  mock: "本地 Mock",
  local: "本地真模型",
  api: "远程 API",
  import: "离线导入",
  querychat: "QueryChat",
  custom: "自定义适配器",
  http: "真实 HTTP 调用",
};
export const statuses: Data = {
  queued: "排队中",
  running: "运行中",
  paused: "已暂停",
  done: "已完成",
  cancelled: "已取消",
  budget_stop: "预算停止",
  error: "运行异常",
};
export const labels: Data = {
  valid: "有效",
  invalid: "无效",
  review: "待审核",
  pass: "通过",
  fail: "失败",
  incomplete: "未完成",
  not_applicable: "未涉及",
};
export function verdict(s: string) {
  return (
    <Pill
      tone={
        s === "pass" || s === "valid"
          ? "green"
          : s === "fail" || s === "invalid"
            ? "red"
            : "gold"
      }
    >
      {labels[s] || s}
    </Pill>
  );
}
export const scoped = (path: string, project: string) =>
  path + (path.includes("?") ? "&" : "?") + "project=" + encodeURIComponent(project);

export type Ctx = {
  hosted: boolean;
  products: Data[];
  product: string;
  chooseProduct: (id:string) => void;
  project: string;
  runs: Data[];
  scenarios: Data[];
  studies: Data;
  refresh: () => void;
  go: (s: string) => void;
  select: (run: string, idx?: number, turn?: number) => void;
  selected: string;
  idx: number;
  notice: (s: string) => void;
  run: (f: () => Promise<any>, success?: string) => Promise<void>;
  busy: boolean;
  pick: string[];
  setPick: (v: string[]) => void;
};
