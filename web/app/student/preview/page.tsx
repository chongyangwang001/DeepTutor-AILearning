'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowRight, BookOpen, Check, LockKeyhole, Sparkles } from 'lucide-react'
import { surface } from '@/features/commercial/components'
import { studentLearningOverview } from '@/lib/commercial-api'

type Topic = { id: string; name: string; grade: string; subject?: string; prerequisite?: string }

export default function PreviewPage() {
  const [topics, setTopics] = useState<Topic[]>([])
  const [selected, setSelected] = useState('')
  const current = topics.find(topic => topic.id === selected) || topics[0]

  useEffect(() => {
    studentLearningOverview().then((data: any) => {
      const units = Array.isArray(data?.units) ? data.units : Array.isArray(data?.materials) ? data.materials : []
      const rows = units.flatMap((unit: any) => (Array.isArray(unit.knowledge_points) ? unit.knowledge_points : []).filter((point: any) => !['已掌握', '基本掌握'].includes(point.status)).map((point: any) => ({ id: String(point.id), name: point.name, grade: unit.grade || point.grade || '', subject: unit.subject, prerequisite: point.prerequisite || '系统会根据知识关系安排前置内容' })))
      setTopics(rows)
      if (rows[0]) setSelected(rows[0].id)
    }).catch(() => setTopics([]))
  }, [])

  return <main className="min-h-dvh overflow-y-auto bg-[var(--background)] p-4 text-[var(--foreground)] sm:p-8"><div className="mx-auto max-w-5xl"><Link href="/student" className="inline-flex items-center gap-2 text-sm text-[var(--muted-foreground)]"><ArrowLeft size={16} />返回学生首页</Link><div className="mt-6"><p className="text-xs font-semibold tracking-[0.18em] text-[var(--primary)]">拓展学习</p><h1 className="mt-2 text-3xl font-semibold">提前学</h1><p className="mt-2 text-sm text-[var(--muted-foreground)]">仅显示与你当前年级、已选教材和学习进度相关的未掌握知识点。</p></div>{current ? <div className="mt-6 grid gap-5 lg:grid-cols-[280px_1fr]"><section className={`${surface} p-3`}>{topics.map(topic => <button key={topic.id} onClick={() => setSelected(topic.id)} className={`flex w-full items-start gap-3 rounded-xl p-4 text-left ${selected === topic.id ? 'bg-[var(--primary)]/10 text-[var(--primary)]' : 'hover:bg-[var(--muted)]'}`}><span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-[var(--muted)]"><BookOpen size={16} /></span><span><b className="block text-sm">{topic.name}</b><small className="mt-1 block text-xs text-[var(--muted-foreground)]">{topic.subject || '教材知识点'}{topic.grade ? ` · ${topic.grade}` : ''}</small></span></button>)}</section><section className={`${surface} p-5 sm:p-8`}><div className="flex items-start gap-3"><span className="grid h-12 w-12 place-items-center rounded-2xl bg-amber-500/10 text-amber-600"><Sparkles size={22} /></span><div><p className="text-sm text-[var(--muted-foreground)]">系统推荐知识点</p><h2 className="mt-1 text-2xl font-semibold">{current.name}</h2></div></div><div className="mt-6 rounded-2xl bg-[var(--muted)] p-5"><p className="text-sm font-semibold">学习前检查</p><p className="mt-2 text-sm leading-6 text-[var(--muted-foreground)]">建议先掌握：{current.prerequisite}</p><div className="mt-4 flex flex-wrap gap-2"><span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/10 px-3 py-1 text-xs text-emerald-600"><Check size={13} />已按当前教材筛选</span><span className="inline-flex items-center gap-1 rounded-full bg-amber-500/10 px-3 py-1 text-xs text-amber-600"><LockKeyhole size={13} />学习后加入复习计划</span></div></div><Link href="/student/knowledge" className="mt-6 inline-flex h-10 items-center gap-2 rounded-xl bg-[var(--primary)] px-4 text-sm text-[var(--primary-foreground)]">查看系统学习安排<ArrowRight size={15} /></Link></section></div> : <section className={`${surface} mt-8 p-8 text-center text-sm text-[var(--muted-foreground)]`}>请先完成年级和教材选择，系统会生成对应的提前学习内容。</section>}</div></main>
}
