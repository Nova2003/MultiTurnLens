import React from "react";
import {Box, Data, labels, verdict} from "./shared";

export function BatchSummary({batch, open}: {batch:Data; open:(idx:number, round:number)=>void}) {
  const counts = batch.counts;
  const later = batch.followups || {};
  const multi = (later.pass || 0) + (later.fail || 0) + (later.review || 0);
  const groups:Data[] = [...batch.categories].sort((a,b)=>b.failed_cases-a.failed_cases || b.tested_cases-a.tested_cases);
  const reviews = batch.cases.reduce((n:number,c:Data)=>n+c.issues.filter((i:Data)=>i.verdict==="review").length,0);
  const complete = batch.planned - (counts.incomplete || 0);
  const cases:Data[] = [...batch.cases].sort((a,b)=> {
    const order:Record<string,number> = {fail:0,review:1,incomplete:2,pass:3};
    return order[a.status]-order[b.status] || a.idx-b.idx;
  });
  return <Box title="批量测试结论">
    {groups.some(g=>g.name==="回答依据")
      ? <p>这批记录使用旧评分规则，包含对额外补充内容的检查。</p>
      : multi>0 && <p><strong>从第 2 轮起</strong>，{multi} 段完整且提问有效的对话中，{later.pass || 0} 段后续各轮均通过，{later.fail || 0} 段出现失败，{later.review || 0} 段待复核。</p>}
    <p>共 {batch.planned} 段对话，{complete} 段已测完。自动判定为 {counts.pass || 0} 段全程通过，{counts.fail || 0} 段出现失败，{counts.review || 0} 段仅待复核。{reviews>0 && <>另有 {reviews} 条评分需要复核。</>}</p>
    {groups.some(g=>g.failed_cases>0) && <p>影响对话最多的是<strong>「{groups[0].name}」</strong>，在检查该项的 {groups[0].tested_cases} 段中有 {groups[0].failed_cases} 段出现失败。</p>}
    {!!groups.length && <div className="tablewrap"><table><thead><tr><th>检查项</th><th>受影响 / 已检查对话</th><th>失败项次</th><th>待复核项次</th></tr></thead>
      <tbody>{groups.map(g=><tr key={g.name}><td>{g.name}</td><td>{g.failed_cases} / {g.tested_cases}</td><td>{g.counts.fail || 0}</td><td>{g.counts.review || 0}</td></tr>)}</tbody></table></div>}
    <small>按完整、提问有效的对话汇总，未涉及的评分项不计入分母。同一段对话在同一项多次失败，只算一段受影响。</small>
    <div className="batch-cases">{cases.map(item=><div key={item.idx}>
      <div className="actions"><b>{item.title}</b>{verdict(item.status)}<small>{item.recorded} / {item.planned} 轮</small>
        {item.recorded>0 && <button className="link" onClick={()=>open(item.idx,item.issues[0]?.round || 1)}>查看对话</button>}</div>
      {item.issues.length>0 && <details><summary>{item.issues.length} 条判定需要关注</summary>
        {item.issues.map((x:Data,i:number)=><p key={i}><button className="link" onClick={()=>open(item.idx,x.round)}>第 {x.round} 轮 · {x.name}</button>　{labels[x.verdict]}　{x.reason}</p>)}
      </details>}
    </div>)}</div>
  </Box>;
}
