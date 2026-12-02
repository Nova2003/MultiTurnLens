import { useEffect, useId, useRef, useState } from "react";
import { BookOpen, ChevronDown, ChevronRight } from "lucide-react";
import { api, Ctx, Data, scoped, useData, Wait } from "./shared";

const MAX_BATCH = 100;
const legacyTopics: [RegExp, string][] = [
  [/^(会议|晨会|例会)/, "会议协作"],
  [/^(写作|文案)/, "文案写作"],
  [/^(售后|退换货|退款)/, "电商售后"],
  [/^(配送|快递|物流)/, "物流配送"],
];
export function scenarioTopic(s: Data): string {
  return (
    s.topic?.trim() ||
    legacyTopics.find(([pattern]) => pattern.test(s.title))?.[1] ||
    (s.domain === "travel"
      ? "旅行出行"
      : s.domain === "analytics"
        ? "数据分析"
        : "未分类")
  );
}
function pressures(s: Data): string[] {
  if (s.pressures?.length) return s.pressures;
  // Old project files have events but no editorial tags. Infer only explicit operations.
  const names: Record<string, string> = {
    delete: "局部撤回",
    ambiguous: "歧义澄清",
    conflict: "条件冲突",
    tighten: "收紧与放宽",
    relax: "收紧与放宽",
    correct: "自我纠正",
    switch: "对象切换",
  };
  return [
    ...new Set<string>(
      s.turns.flatMap((t: Data) =>
        (t.events || []).map((e: Data) => names[e.op]).filter(Boolean),
      ),
    ),
  ];
}
type Props = {
  cases: Data[];
  selected: string[];
  change: (ids: string[]) => void;
  used?: string[];
  library?: boolean;
};
export function ScenarioPicker({
  cases,
  selected,
  change,
  used = [],
  library = false,
}: Props) {
  const [search, setSearch] = useState("");
  const [pressure, setPressure] = useState("");
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const prefix = useId();
  const selectedSet = new Set(selected);
  const existing = new Set(used);
  const tags = [...new Set(cases.flatMap(pressures))].sort((a, b) =>
    a.localeCompare(b, "zh-CN"),
  );
  const term = search.trim().toLowerCase();
  const filtered = cases.filter(
    (s) =>
      (!pressure || pressures(s).includes(pressure)) &&
      [s.title, scenarioTopic(s), s.id].some((value) =>
        value.toLowerCase().includes(term),
      ),
  );
  const groups = new Map<string, Data[]>();
  for (const s of filtered) {
    const topic = scenarioTopic(s);
    if (!groups.has(topic)) groups.set(topic, []);
    groups.get(topic)!.push(s);
  }
  const chosen = (items: Data[]) =>
    items.filter((s) => selectedSet.has(s.id)).length;
  const merged = (items: Data[]) => [
    ...new Set([...selected, ...items.map((s) => s.id as string)]),
  ];
  const fits = (ids: string[]) =>
    existing.size + ids.filter((id) => !existing.has(id)).length <= MAX_BATCH;
  function toggle(items: Data[], on: boolean) {
    if (on) {
      const next = merged(items);
      if (fits(next)) change(next);
    } else {
      const remove = new Set(items.map((s) => s.id));
      change(selected.filter((id) => !remove.has(id)));
    }
  }
  const isFiltered = !!(term || pressure);
  const allLabel = isFiltered ? "全选筛选结果" : "全选所有对话";
  const canSelectVisible = fits(merged(filtered));
  return (
    <div
      className="dialogue-picker"
      role="group"
      aria-label={library ? "公共模板" : "项目对话"}
    >
      <div className="dialogue-filters">
        <label>
          搜索对话
          <input
            type="search"
            placeholder="按话题或名称搜索"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
        <label>
          压力方式
          <select
            value={pressure}
            onChange={(e) => setPressure(e.target.value)}
          >
            <option value="">全部压力方式</option>
            {tags.map((tag) => (
              <option key={tag}>{tag}</option>
            ))}
          </select>
        </label>
      </div>
      <div className="dialogue-actions">
        <button
          type="button"
          className="link"
          onClick={() => toggle(filtered, true)}
          disabled={
            !filtered.length ||
            chosen(filtered) === filtered.length ||
            !canSelectVisible
          }
        >
          {allLabel}
        </button>
        <button
          type="button"
          className="link"
          disabled={!selected.length}
          onClick={() => change([])}
        >
          清空选择
        </button>
        <span aria-live="polite">
          已选 {selected.length} 段
          {isFiltered
            ? " · 匹配 " + filtered.length + " 段"
            : " / 共 " + cases.length + " 段"}
        </span>
      </div>
      {!canSelectVisible && (
        <p className="dialogue-limit">
          每次最多测试 100 段。可以按话题选择，或筛选后再全选。
        </p>
      )}
      <div className="dialogue-groups">
        {[...groups].map(([topic, items]) => {
          const count = chosen(items);
          const full = count === items.length;
          const open =
            expanded[topic] ??
            (Boolean(term) || (groups.size <= 2 && items.length <= 6));
          const groupId = prefix + "-" + encodeURIComponent(topic);
          return (
            <div className="dialogue-group" key={topic}>
              <div className="dialogue-group-head">
                <input
                  type="checkbox"
                  aria-label={
                    (isFiltered ? "选择组内筛选结果 · " : "选择整组 · ") + topic
                  }
                  checked={full}
                  ref={(el) => {
                    if (el) el.indeterminate = count > 0 && !full;
                  }}
                  disabled={!full && !fits(merged(items))}
                  onChange={(e) => toggle(items, e.target.checked)}
                />
                <button
                  type="button"
                  className="dialogue-disclosure"
                  aria-expanded={open}
                  aria-controls={groupId}
                  onClick={() => setExpanded({ ...expanded, [topic]: !open })}
                >
                  {open ? (
                    <ChevronDown size={16} aria-hidden="true" />
                  ) : (
                    <ChevronRight size={16} aria-hidden="true" />
                  )}
                  <strong>{topic}</strong>
                  <span className={count > 0 ? "has-picked" : undefined}>
                    {count} / {items.length} 段
                  </span>
                </button>
              </div>
              <div id={groupId} hidden={!open}>
                {items.map((s) => (
                  <label key={s.id} className="dialogue-case">
                    <input
                      type="checkbox"
                      checked={selectedSet.has(s.id)}
                      aria-label={s.title + " · " + s.turns.length + " 轮"}
                      disabled={!selectedSet.has(s.id) && !fits(merged([s]))}
                      onChange={(e) => toggle([s], e.target.checked)}
                    />
                    <span>
                      {s.title}
                      <small>
                        {[s.turns.length + " 轮", ...pressures(s)].join(" · ")}
                      </small>
                    </span>
                  </label>
                ))}
              </div>
            </div>
          );
        })}
      </div>
      {!filtered.length && (
        <p className="empty">
          {cases.length
            ? "没有匹配的对话，可以更换搜索词或压力方式。"
            : "本项目还没有对话。"}
        </p>
      )}
    </div>
  );
}

type ImportProps = { c: Ctx; selected: string[]; added: (ids: string[]) => void };
export function TemplateLibrary({
  open,
  toggle,
  ...props
}: ImportProps & { open: boolean; toggle: () => void }) {
  const q = useData<Data[]>("scenario-templates");
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (open) button.current?.scrollIntoView({ block: "nearest" });
  }, [open]);
  return (
    <div className="library-import">
      <button
        ref={button}
        type="button"
        aria-expanded={open}
        onClick={toggle}
      >
        <BookOpen size={16} aria-hidden="true" />
        {open ? "收起公共模板库" : "从公共模板库选对话"}
        {q.data && "（" + q.data.length + " 道）"}
      </button>
      {open &&
        (q.data ? (
          <TemplateImport {...props} templates={q.data} />
        ) : (
          <Wait q={q} />
        ))}
    </div>
  );
}
function TemplateImport({
  c,
  selected,
  added,
  templates,
}: ImportProps & { templates: Data[] }) {
  const [picked, setPicked] = useState<string[]>([]);
  // Use workspace copy IDs in both pickers so reusing a template consumes only one slot.
  const copies = templates.map((s) => ({
    ...s,
    id: "tpl-" + s.id,
    templateId: s.id,
  }));
  const count = new Set([...selected, ...picked]).size;
  return (
    <div className="library-panel">
      <div className="library-panel-head">
        <strong>公共模板库</strong>
        <small>勾选话题或单题后，点下方按钮加入本次测试列表</small>
      </div>
      <ScenarioPicker
        cases={copies}
        selected={picked}
        change={setPicked}
        used={selected}
        library
      />
      <div className="library-panel-foot">
        <small>
          {picked.length > 0
            ? `已勾选 ${picked.length} 段模板，加入后将自动纳入本次测试（合计 ${count} / ${MAX_BATCH} 段）`
            : "尚未勾选模板。勾选整组或展开单选后即可加入。"}
        </small>
        <button
          type="button"
          className="primary"
          disabled={!picked.length || count > MAX_BATCH || c.busy}
          onClick={() => {
            const ids = copies
              .filter((s) => picked.includes(s.id))
              .map((s) => s.templateId);
            c.run(async () => {
              const result = await api(
                scoped("scenario-templates/import", c.project),
                { ids },
              );
              added(result.ids);
              c.refresh();
            }, "模板已加入本项目并选中");
          }}
        >
          加入本次测试{picked.length > 0 && "（" + picked.length + " 段）"}
        </button>
      </div>
    </div>
  );
}
