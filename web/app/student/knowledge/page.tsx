"use client"

import Link from "next/link"
import { useEffect, useMemo, useState } from "react"
import { ArrowLeft, ArrowRight, CheckCircle2, LoaderCircle, Search, Target } from "lucide-react"
import { studentLearningOverview } from "@/lib/commercial-api"
import { cn, surface } from "@/features/commercial/components"
import KnowledgeStarMap from "@/features/commercial/KnowledgeStarMap"

type Unit = { id: string; name: string; subject: string; progress_percent: number; plan?: { confirmed_points: number; tested_points: number; total_points: number; untested_points: number }; knowledge_points: any[]; relations: any[]; graph_nodes?: any[]; graph_edges?: any[] }

export default function KnowledgePage() {
  const [units, setUnits] = useState<Unit[]>([])
  const [subject, setSubject] = useState("")
  const [unitId, setUnitId] = useState("")
  const [selected, setSelected] = useState<string>()
  const [loading, setLoading] = useState(true)
  useEffect(() => {
    studentLearningOverview().then(result => {
      const next = result.units || []
      setUnits(next)
      setSubject(next[0]?.subject || "")
      setUnitId(next[0]?.id || "")
    }).finally(() => setLoading(false))
  }, [])
  const subjects = Array.from(new Set(units.map(item => item.subject || "综合学习")))
  const subjectUnits = units.filter(item => (item.subject || "综合学习") === (subject || subjects[0]))
  const unit = units.find(item => item.id === unitId)
  const conceptNodes = useMemo(() => unit?.knowledge_points?.map(point => ({ id: point.id, name: point.name, state: point.status || "未测评", description: point.description || "", color: Number(point.mastery || 0) >= 80 ? "#34d399" : Number(point.mastery || 0) >= 60 ? "#38bdf8" : Number(point.mastery || 0) > 0 ? "#fbbf24" : "#94a3b8", mastery: Number(point.mastery || 0) })) || [], [unit])
  const nodes = useMemo(() => unit?.graph_nodes?.length ? unit.graph_nodes : conceptNodes, [unit, conceptNodes])
  const edges = useMemo(() => unit?.graph_edges || unit?.relations || [], [unit])
  if (loading) return <main className="flex min-h-screen items-center justify-center bg-[var(--background)]"><LoaderCircle className="animate-spin" size={22} /><span className="ml-2 text-sm">正在加载知识图谱...</span></main>
  return <main className="min-h-screen bg-[var(--background)] p-4 text-[var(--foreground)] sm:p-8"><div className="mx-auto max-w-7xl">
    <div className="flex flex-wrap items-center justify-between gap-3"><Link href="/student" className="inline-flex items-center gap-2 text-sm text-[var(--muted-foreground)]"><ArrowLeft size={16} />返回学生主页</Link><Link href="/student/followups" className="inline-flex h-10 items-center gap-2 rounded-xl bg-[var(--primary)] px-4 text-sm text-[var(--primary-foreground)]">查看系统任务<Search size={15} /></Link></div>
    <div className="mt-6 flex flex-wrap items-end justify-between gap-4"><div><p className="text-xs font-semibold tracking-[0.18em] text-[var(--primary)]">学习分析</p><h1 className="mt-2 text-3xl font-semibold">我的知识图谱</h1><p className="mt-2 text-sm text-[var(--muted-foreground)]">先选择学科，再查看这个年级的知识掌握情况。</p></div><div className="flex flex-wrap gap-2">{subjects.map(item => <button key={item} type="button" onClick={() => { setSubject(item); setUnitId(units.find(value => (value.subject || "综合学习") === item)?.id || ""); setSelected(undefined) }} className={cn("rounded-xl px-4 py-2 text-sm", (subject || subjects[0]) === item ? "bg-[var(--primary)] text-[var(--primary-foreground)]" : "bg-[var(--muted)] text-[var(--muted-foreground)]")}>{item}</button>)}{subjectUnits.length > 1 && <select className="h-10 min-w-44 rounded-xl border border-[var(--input)] bg-[var(--background)] px-3 text-sm" value={unitId} onChange={event => { setUnitId(event.target.value); setSelected(undefined) }}>{subjectUnits.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select>}</div></div>
    {unit ? <><section className={surface + " mt-6 overflow-hidden p-2 sm:p-3"}><KnowledgeStarMap mode="student" nodes={nodes} edges={edges} selectedId={selected} onSelect={setSelected} /></section><div className="mt-5 grid gap-5 lg:grid-cols-[1fr_320px]"><section className={surface + " p-5"}><div className="flex items-center justify-between"><div><h2 className="font-semibold">{unit.subject} · 知识点掌握</h2><p className="mt-1 text-xs text-[var(--muted-foreground)]">{unit.name} · {unit.plan && <>已测 {unit.plan.tested_points}/{unit.plan.total_points} 个 · 未测 {unit.plan.untested_points} 个 · </>}{unit.plan?.confirmed_points ? `已确认知识点平均掌握度 ${unit.progress_percent}%` : "暂无已确认结果"}</p></div><Target size={18} className="text-[var(--primary)]" /></div><div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{conceptNodes.map(node => <button key={node.id} onClick={() => setSelected(node.id)} className={cn("rounded-xl border p-4 text-left", selected === node.id ? "border-[var(--primary)] bg-[var(--primary)]/10" : "border-[var(--border)] hover:bg-[var(--muted)]")}><b className="text-sm">{node.name}</b><p className="mt-2 text-xs text-[var(--muted-foreground)]">{node.state}{!["待确认", "未测评"].includes(node.state) && ` · 掌握度 ${node.mastery}%`}</p></button>)}</div></section><aside className={surface + " p-5"}><div className="flex items-center gap-2"><CheckCircle2 size={18} className="text-emerald-600" /><h2 className="font-semibold">学习建议</h2></div><p className="mt-3 text-sm leading-6 text-[var(--muted-foreground)]">系统会根据本学科教材中的前置关系和测评结果，优先安排薄弱知识点。待确认的知识点可以通过追踪练习或请老师核对。</p><Link href="/student/followups" className="mt-5 inline-flex items-center gap-1 text-sm text-[var(--primary)]">查看系统任务<ArrowRight size={14} /></Link></aside></div></> : <div className={surface + " mt-8 p-8 text-center text-sm text-[var(--muted-foreground)]"}>请先在个人资料中确定学科教材，系统才能展示知识掌握情况。</div>}
  </div></main>
}
