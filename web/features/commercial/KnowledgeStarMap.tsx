"use client";

import { useMemo, useRef, useState } from "react";
import { Maximize2, Minus, Plus } from "lucide-react";

type StarNode = { id:string; name:string; description?:string; status?:string; state?:string; match_type?:string; mastery?:number; kind?:"concept"|"outline"; outline_level?:number };
type StarEdge = { id:string; source:string; target:string; type?:string; label?:string; confidence?:number; explanation?:string };
type Point = { x:number; y:number };

const clamp = (value:number, min:number, max:number) => Math.min(max, Math.max(min, value));
const edgeText = (edge:StarEdge) => {
  const label = edge.label || ({ prerequisite:"前置知识", progression:"递进学习", application:"应用关系", confusable:"易混淆", contains:"目录归属" } as Record<string,string>)[edge.type || ""] || "关联";
  return edge.explanation ? `${label}：${edge.explanation}` : label;
};
const stateColor = (node:StarNode, mode:"student"|"admin") => {
  if (node.kind === "outline") return mode === "admin" ? "#f59e0b" : "#60a5fa";
  if (mode === "admin") return node.match_type === "new" ? "#a78bfa" : "#38bdf8";
  if (node.state === "待确认") return "#fbbf24";
  if (node.state === "未掌握") return "#fb7185";
  const mastery = Number(node.mastery || 0);
  if (mastery >= 85) return "#34d399";
  if (mastery >= 70) return "#38bdf8";
  if (mastery >= 50) return "#fbbf24";
  return "#94a3b8";
};

function makeLayeredLayout(nodes:StarNode[], edges:StarEdge[]):Record<string,Point> {
  if (!nodes.length) return {};
  const ids = new Set(nodes.map(node => node.id));
  const outgoing = new Map<string,string[]>();
  const indegree = new Map<string,number>();
  nodes.forEach(node => { outgoing.set(node.id, []); indegree.set(node.id, 0); });
  edges.forEach(edge => {
    if (!ids.has(edge.source) || !ids.has(edge.target) || edge.source === edge.target) return;
    outgoing.get(edge.source)?.push(edge.target);
    indegree.set(edge.target, (indegree.get(edge.target) || 0) + 1);
  });
  const level = new Map<string,number>();
  const queue = nodes.filter(node => (indegree.get(node.id) || 0) === 0).map(node => node.id);
  queue.forEach(id => level.set(id, 0));
  for (let cursor=0; cursor<queue.length; cursor += 1) {
    const source = queue[cursor];
    (outgoing.get(source) || []).forEach(target => {
      level.set(target, Math.max(level.get(target) || 0, (level.get(source) || 0) + 1));
      indegree.set(target, (indegree.get(target) || 0) - 1);
      if (indegree.get(target) === 0) queue.push(target);
    });
  }
  const fallbackLevel = Math.max(0, ...Array.from(level.values())) + 1;
  nodes.forEach(node => { if (!level.has(node.id)) level.set(node.id, fallbackLevel); });
  const groups = new Map<number,string[]>();
  nodes.forEach(node => { const current=level.get(node.id) || 0; groups.set(current, [...(groups.get(current) || []), node.id]); });
  const maxLevel = Math.max(...Array.from(groups.keys()), 0);
  const result:Record<string,Point> = {};
  groups.forEach((group,currentLevel) => {
    group.sort((a,b) => (outgoing.get(b)?.length || 0) - (outgoing.get(a)?.length || 0));
    const columns = Math.max(1, Math.ceil(group.length / 7));
    group.forEach((id,index) => {
      const column = Math.floor(index / 7);
      const row = index % 7;
      const rows = Math.min(7, group.length - column * 7);
      const baseX = maxLevel ? 105 + currentLevel * (790 / maxLevel) : 500;
      const x = baseX + (column - (columns - 1) / 2) * 58;
      const y = rows === 1 ? 310 : 90 + row * (440 / Math.max(1, rows - 1));
      result[id] = { x, y };
    });
  });
  return result;
}

export default function KnowledgeStarMap({ nodes, edges, mode="student", selectedId, onSelect }:{ nodes:StarNode[]; edges:StarEdge[]; mode?:"student"|"admin"; selectedId?:string; onSelect?: (id:string)=>void }) {
  const [zoom,setZoom] = useState(1); const [pan,setPan] = useState({x:0,y:0}); const [overrides,setOverrides] = useState<Record<string,Point>>({}); const [dragging,setDragging] = useState<{id:string;dx:number;dy:number}>(); const [panning,setPanning] = useState<{x:number;y:number;px:number;py:number}>(); const [hoveredNode,setHoveredNode] = useState<string>();
  const svgRef = useRef<SVGSVGElement>(null); const layout = useMemo(()=>makeLayeredLayout(nodes,edges),[nodes,edges]); const pointOf=(id:string)=>overrides[id] || layout[id] || {x:500,y:310};
  function localPoint(event:{clientX:number;clientY:number}) { const rect=svgRef.current?.getBoundingClientRect(); if(!rect)return {x:500,y:310}; return {x:(event.clientX-rect.left-rect.width/2-pan.x)/zoom+500,y:(event.clientY-rect.top-rect.height/2-pan.y)/zoom+310}; }
  function zoomAt(event:React.WheelEvent<SVGSVGElement>) { event.preventDefault(); const rect=svgRef.current?.getBoundingClientRect(); if(!rect)return; const next=clamp(zoom+(event.deltaY<0?.12:-.12),.45,2.6); if(next===zoom)return; const cursorX=event.clientX-rect.left-rect.width/2; const cursorY=event.clientY-rect.top-rect.height/2; const ratio=next/zoom; setPan(current=>({x:cursorX-ratio*(cursorX-current.x),y:cursorY-ratio*(cursorY-current.y)})); setZoom(next); }
  function startNode(event:React.PointerEvent,node:StarNode) { event.stopPropagation(); const current=pointOf(node.id); const local=localPoint(event); setDragging({id:node.id,dx:current.x-local.x,dy:current.y-local.y}); onSelect?.(node.id); }
  function move(event:React.PointerEvent) { if(dragging){const local=localPoint(event);setOverrides(current=>({...current,[dragging.id]:{x:local.x+dragging.dx,y:local.y+dragging.dy}}));} else if(panning){setPan({x:panning.x+event.clientX-panning.px,y:panning.y+event.clientY-panning.py});} }
  function startPan(event:React.PointerEvent) { if((event.target as Element).closest("[data-star-node]"))return; setPanning({x:pan.x,y:pan.y,px:event.clientX,py:event.clientY}); }
  function stopPointer(){setDragging(undefined);setPanning(undefined);}
  function reset(){setZoom(1);setPan({x:0,y:0});setOverrides({});}
  const focused=hoveredNode || selectedId;
  const edgePath=(source:Point,target:Point,index:number)=>{const forward=target.x>=source.x;const bend=Math.max(35,Math.min(150,Math.abs(target.x-source.x)*.38));const lane=(index%3-1)*10;const c1x=source.x+(forward?bend:-bend);const c2x=target.x-(forward?bend:-bend);return `M ${source.x} ${source.y} C ${c1x} ${source.y+lane}, ${c2x} ${target.y-lane}, ${target.x} ${target.y}`;};
  const stageLabels = mode === "student" ? ["基础理解","基础运算","当前学习","应用拓展"] : ["前置知识","知识结构","关系网络","应用节点"];
  return <div className="relative overflow-hidden rounded-2xl border border-slate-800 bg-[#071326] shadow-inner"><div className="absolute left-4 top-4 z-10 max-w-[calc(100%-11rem)]"><p className="text-xs font-semibold tracking-[0.16em] text-blue-200/70">{mode === "student" ? "MY KNOWLEDGE CONSTELLATION" : "KNOWLEDGE CONSTELLATION"}</p><p className="mt-1 text-xs text-slate-300/70">滚轮缩放 · 空白处拖动画布 · 拖动节点调整位置 · 悬停节点查看关系</p></div><div className="absolute right-3 top-3 z-10 flex items-center gap-1 rounded-xl border border-white/10 bg-slate-950/75 p-1.5 backdrop-blur"><button onClick={()=>setZoom(value=>clamp(value+.15,.45,2.6))} className="grid h-8 w-8 place-items-center rounded-lg text-slate-100 hover:bg-white/10" aria-label="放大"><Plus size={15}/></button><span className="grid h-8 min-w-12 place-items-center text-xs text-slate-300">{Math.round(zoom*100)}%</span><button onClick={()=>setZoom(value=>clamp(value-.15,.45,2.6))} className="grid h-8 w-8 place-items-center rounded-lg text-slate-100 hover:bg-white/10" aria-label="缩小"><Minus size={15}/></button><button onClick={reset} className="grid h-8 w-8 place-items-center rounded-lg text-slate-100 hover:bg-white/10" aria-label="全局预览"><Maximize2 size={15}/></button></div><svg ref={svgRef} viewBox="0 0 1000 620" className="aspect-[1000/620] h-auto min-h-[380px] w-full min-w-0 touch-none select-none sm:min-h-[500px]" onWheel={zoomAt} onPointerDown={startPan} onPointerMove={move} onPointerUp={stopPointer} onPointerCancel={stopPointer}>
    <defs><radialGradient id={`star-space-${mode}`} cx="50%" cy="50%" r="70%"><stop offset="0%" stopColor="#16345c"/><stop offset="100%" stopColor="#050d1d"/></radialGradient><filter id={`star-glow-${mode}`}><feGaussianBlur stdDeviation="3" result="blur"/><feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge></filter><marker id={`star-arrow-${mode}`} markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 Z" fill="#9bdcff" opacity=".85"/></marker></defs><rect width="1000" height="620" fill={`url(#star-space-${mode})`} data-pan="true"/><g pointerEvents="none" opacity=".48">{Array.from({length:72},(_,index)=><circle key={index} cx={(index*71)%1000} cy={(index*149)%620} r={index%9===0?1.7:index%3===0?1.1:.65} fill="#dbeafe" opacity={.18+(index%5)*.1}/>)}<circle cx="180" cy="120" r="150" fill="#2563eb" opacity=".08"/><circle cx="820" cy="450" r="190" fill="#7c3aed" opacity=".08"/><circle cx="510" cy="280" r="220" fill="#0ea5e9" opacity=".05"/></g><g pointerEvents="none" opacity=".52">{stageLabels.map((label,index)=><g key={label}><line x1={70+index*280} y1="74" x2={70+index*280} y2="550" stroke="#8ec9ed" strokeDasharray="2 10" opacity=".24"/><text x={70+index*280} y="58" textAnchor="middle" fill="#bce5ff" fontSize="11">{label}</text></g>)}</g><g transform={`translate(${pan.x+500*(1-zoom)},${pan.y+310*(1-zoom)}) scale(${zoom})`}>
      <g pointerEvents="none">{edges.map((edge,index)=>{const source=pointOf(edge.source);const target=pointOf(edge.target);const active=Boolean(focused&&(focused===edge.source||focused===edge.target));const opacity=focused?(active?1:.13):.62;return <g key={edge.id}><path d={edgePath(source,target,index)} fill="none" stroke={active?"#d8f3ff":"#6092b8"} strokeWidth={active?3.2:1.8} strokeLinecap="round" strokeDasharray={edge.type==="confusable"?"6 6":undefined} markerEnd={`url(#star-arrow-${mode})`} opacity={opacity} vectorEffect="non-scaling-stroke"/>{active&&<g><rect x={(source.x+target.x)/2-31} y={(source.y+target.y)/2-17} width="62" height="20" rx="9" fill="#071326" stroke="#8bd8ff" strokeOpacity=".7"/><text x={(source.x+target.x)/2} y={(source.y+target.y)/2-3} textAnchor="middle" fill="#e0f5ff" fontSize="9">{edgeText(edge)}</text></g>}</g>})}</g>
      {nodes.map((node,index)=>{const point=pointOf(node.id);const degree=edges.filter(edge=>edge.source===node.id||edge.target===node.id).length;const active=focused===node.id;const connected=Boolean(focused&&edges.some(edge=>(edge.source===focused&&edge.target===node.id)||(edge.target===focused&&edge.source===node.id)));const color=stateColor(node,mode);const mastery=Number(node.mastery||0);const radius=clamp(20+Math.min(8,degree*1.6)+(mode==="student"?mastery*.045:0)+(active?5:0),20,36);return <g key={node.id} data-star-node="true" transform={`translate(${point.x},${point.y})`} onPointerDown={event=>startNode(event,node)} onPointerEnter={()=>setHoveredNode(node.id)} onPointerLeave={()=>setHoveredNode(undefined)} className="cursor-grab active:cursor-grabbing"><circle r={radius+13} fill={color} opacity={active?.3:connected?.18:.09} filter={`url(#star-glow-${mode})`}/><circle r={radius} fill={active?color:"#12345a"} stroke={active?"#f4fbff":color} strokeWidth={active?3:1.8}/><circle r={radius-6} fill="none" stroke="white" strokeOpacity=".14"/><text y="-3" textAnchor="middle" fill="white" fontSize={index===0||active?12:10} fontWeight="600">{node.name.length>10?`${node.name.slice(0,10)}…`:node.name}</text><text y="13" textAnchor="middle" fill="#dbeafe" fontSize="8">{mode==="student"?(node.mastery?`${node.state || "学习中"} ${node.mastery}%`:node.state||"未学习"):(node.match_type==="new"?"本次新增":node.status==="published"?"已发布":"待审核")}</text></g>})}
    </g></svg><div className="absolute bottom-3 left-3 right-3 z-10 flex flex-wrap items-center justify-between gap-2"><div className="rounded-xl border border-white/10 bg-slate-950/80 px-3 py-2 text-[10px] text-slate-300 backdrop-blur">{mode==="student"?<><span className="mr-3"><i className="mr-1 inline-block h-2 w-2 rounded-full bg-emerald-400"/>已掌握 85%+</span><span className="mr-3"><i className="mr-1 inline-block h-2 w-2 rounded-full bg-sky-400"/>基本掌握 70%+</span><span className="mr-3"><i className="mr-1 inline-block h-2 w-2 rounded-full bg-amber-400"/>待巩固 50%+</span><span><i className="mr-1 inline-block h-2 w-2 rounded-full bg-slate-400"/>未学习</span></>:<><span className="mr-3"><i className="mr-1 inline-block h-2 w-2 rounded-full bg-sky-400"/>平台知识点</span><span><i className="mr-1 inline-block h-2 w-2 rounded-full bg-violet-400"/>本次新增</span></>}</div><div className="rounded-xl border border-white/10 bg-slate-950/80 px-3 py-2 text-[10px] text-slate-300 backdrop-blur">{nodes.length} 个节点 · {edges.length} 条关系{focused?" · 已突出相关关系":""}</div></div></div>;
}
