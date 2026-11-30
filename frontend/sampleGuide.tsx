import React, { useState } from "react";
import { analyzeSample, type Mapping } from "./sampleMapping";
import { Field } from "./shared";

const handoff =
  "我们想测试贵产品的多轮对话。请提供可供测试的对话接口完整 POST 地址、第一轮的请求和返回 JSON，以及紧接着的第二轮请求 JSON。请用示例值替换个人信息和密钥，并说明是否需要 Bearer 测试密钥、是否有其他必填参数，以及能否一次返回完整 JSON。";
const example = [
  "POST https://example.com/chat",
  '首轮请求 {"question":"你好"}',
  '首轮返回 {"text":"有什么可以帮你？","thread_id":"demo-123"}',
  '第二轮请求 {"question":"刚才聊到哪里？","thread_id":"demo-123"}',
].join("\n");

export function SampleGuide({
  apply,
  chooseReply,
  endpoint,
  reply,
}: {
  apply: (mapping: Mapping, endpoint: string) => void;
  chooseReply: (path: string) => void;
  endpoint: string;
  reply: string;
}) {
  const [sample, setSample] = useState("");
  const [result, setResult] = useState<ReturnType<typeof analyzeSample> | null>(
    null,
  );
  const [error, setError] = useState("");
  const [copied, setCopied] = useState("");
  function identify() {
    try {
      const result = analyzeSample(sample);
      apply(result.map, result.endpoint);
      setResult(result);
      setError("");
    } catch (e) {
      setResult(null);
      setError((e as Error).message);
    }
  }
  return (
    <section className="sample-guide" aria-label="从调用样例填写">
      <h3>从调用样例填写</h3>
      <p>
        粘贴产品接口实际收到和返回的
        JSON。加上第二轮请求，可以识别它如何接着聊。样例只在当前页面解析。
      </p>
      <details className="sample-handoff">
        <summary>只有聊天网址？向开发者索取接口和样例</summary>
        <p>
          请查看产品后台的「开发者」或「API」入口。能否从 MultiTurnLens
          发起测试，取决于产品方开放的接口和测试权限。
        </p>
        <blockquote>{handoff}</blockquote>
        <button
          type="button"
          className="link"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(handoff);
              setCopied("已复制");
            } catch {
              setCopied("请选中上面的文字复制");
            }
          }}
        >
          复制索取说明
        </button>{" "}
        <small role="status">{copied}</small>
      </details>
      <Field label="调用样例">
        <textarea
          aria-label="调用样例"
          rows={5}
          maxLength={60000}
          spellCheck={false}
          placeholder={example}
          value={sample}
          onChange={(e) => {
            setSample(e.target.value);
            setResult(null);
            setError("");
          }}
        />
      </Field>
      <button type="button" disabled={!sample.trim()} onClick={identify}>
        识别并填入
      </button>
      {error && (
        <p className="danger" role="alert">
          {error}
        </p>
      )}
      {result && (
        <div className="sample-result" role="status">
          <strong>已分析样例，识别出的字段已填入下方</strong>
          {!endpoint.trim() && <p>还需要产品的对话接口地址，可在下方填写。</p>}
          {result.notes.length > 0 && (
            <ul>
              {result.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          )}
          {!result.map.reply_path && result.replyOptions.length > 0 && (
            <Field label="样例中哪一项是用户看到的回复？">
              <select
                value={reply}
                onChange={(e) => chooseReply(e.target.value)}
              >
                <option value="">选择回复字段</option>
                {result.replyOptions.map((path) => (
                  <option key={path} value={path}>
                    {path}
                  </option>
                ))}
              </select>
            </Field>
          )}
        </div>
      )}
    </section>
  );
}
