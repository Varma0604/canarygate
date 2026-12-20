export type Diff={path:string;kind:string;baseline?:unknown;canary?:unknown}
export function JsonDiffViewer({diffs}:{diffs:Diff[]}){return <article><p>CONTRACT DIFFS</p>{diffs.length?<ul>{diffs.slice(0,5).map((d,i)=><li key={`${d.path}-${i}`}><code>{d.path}</code><span>{d.kind}</span></li>)}</ul>:<div className="empty">No breaking response differences</div>}</article>}
