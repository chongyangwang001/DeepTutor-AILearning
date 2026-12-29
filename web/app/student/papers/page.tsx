'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowRight, BookOpen, FileText, LoaderCircle, RefreshCw } from 'lucide-react'
import { studentPapers } from '@/lib/commercial-api'
import { cn, surface } from '@/features/commercial/components'

type Paper = { adaptive_active: boolean; adaptive_limit: number; id: string; name: string; material_name: string; subject: string; grade: string; term: string; question_count: number; initial_required: boolean; learning_stage: 'new' | 'partial' | 'unknown'; assessment?: { id: string; status: string; score: number } }

export default function StudentPapersPage() {
  const [papers, setPapers] = useState<Paper[]>([])
  const [subject, setSubject] = useState('全部')
  const [loading, setLoading] = useState(true)
  const [message, setMessage] = useState('')
  async function load() {
    setLoading(true); setMessage('')
    try { setPapers(await studentPapers()) }
    catch (error) { setMessage(error instanceof Error ? error.message : '试卷暂时无法加载') }
    finally { setLoading(false) }
  }
  useEffect(() => { void load() }, [])
  const visible = papers.filter(paper => subject === '全部' || (paper.subject || '综合学习') === subject)
  return <main className="h-dvh overflow-y-auto overscroll-contain bg-[var(--background)] text-[var(--foreground)]"><div className="mx-auto max-w-6xl px-4 py-6 sm:px-8 sm:py-10">
    <Link href="/student" className="inline-flex items-center gap-2 text-sm text-[var(--muted-foreground)]"><ArrowLeft size={16} />返回学习空间</Link>
    <header className="relative mt-6 overflow-hidden rounded-3xl bg-[var(--primary)] p-6 text-[var(--primary-foreground)] sm:p-9"><div className="pointer-events-none absolute -right-12 -top-16 h-56 w-56 rounded-full bg-white/10" /><div className="relative"><p className="flex items-center gap-2 text-xs opacity-80"><BookOpen size={16} />按教材学习 · 按试卷练习</p><h1 className="mt-3 text-3xl font-semibold">我的试卷</h1><p className="mt-3 max-w-2xl text-sm leading-7 opacity-85">老师已为你准备好试卷，选择后就可以开始。系统会根据作答结果分析薄弱知识点，为你安排后续练习。</p></div></header>
    <div className="my-6 flex flex-wrap items-center justify-between gap-3"><div className="flex flex-wrap gap-2">{['全部', ...new Set(papers.map(paper => paper.subject || '综合学习'))].map(name => <button key={name} onClick={() => setSubject(name)} className={cn('rounded-full px-4 py-2 text-sm', subject === name ? 'bg-[var(--primary)] text-[var(--primary-foreground)]' : 'bg-[var(--muted)] text-[var(--muted-foreground)]')}>{name}</button>)}</div><button disabled={loading} onClick={() => void load()} className="inline-flex items-center gap-2 rounded-xl border border-[var(--border)] px-3 py-2 text-sm"><RefreshCw size={15} className={loading ? 'animate-spin' : ''} />刷新</button></div>
    {message && <div role="alert" className="mb-5 rounded-2xl border border-amber-300 bg-amber-500/10 p-4 text-sm">{message}</div>}
    {loading ? <div className="flex items-center justify-center gap-3 py-20 text-sm text-[var(--muted-foreground)]"><LoaderCircle className="animate-spin" size={20} />正在读取试卷…</div> : visible.length ? <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">{visible.map(paper => {
      const continuing = paper.assessment?.status === 'in_progress'
      const completed = paper.assessment?.status === 'completed'
      return <article key={paper.id} className={surface + ' flex min-w-0 flex-col p-5 sm:p-6'}><div className="flex items-center justify-between gap-2"><span className="grid h-11 w-11 place-items-center rounded-2xl bg-[var(--primary)]/10 text-[var(--primary)]"><FileText size={22} /></span><span className={cn('rounded-full px-3 py-1 text-xs', continuing ? 'bg-blue-500/10 text-blue-600' : completed ? 'bg-emerald-500/10 text-emerald-600' : 'bg-[var(--muted)] text-[var(--muted-foreground)]')}>{continuing ? '正在作答' : completed ? `上次 ${paper.assessment?.score} 分` : paper.initial_required ? '首次测评' : '巩固练习'}</span></div>
        <p className="mt-5 text-xs text-[var(--primary)]">{paper.subject || '综合学习'} · {paper.grade} {paper.term}</p><h2 className="mt-2 break-words text-lg font-semibold leading-7">{paper.name}</h2><p className="mt-2 text-xs leading-5 text-[var(--muted-foreground)]">{paper.material_name} · {paper.learning_stage === 'new' ? '从未系统学过' : paper.learning_stage === 'partial' ? '学过一部分' : '学习情况待测评'}</p>
        <div className="mt-auto pt-6"><p className="mb-3 text-sm text-[var(--muted-foreground)]">共 {paper.question_count} 道题 · 系统会自动分析薄弱知识点</p>
          <Link href={`/student/diagnosis?paper=${encodeURIComponent(paper.id)}&mode=adaptive`}
            className="flex min-h-11 items-center justify-between gap-2 rounded-xl bg-[var(--primary)] px-4 py-2 text-sm text-[var(--primary-foreground)]">
            <span>{paper.adaptive_active ? '继续自适应摸底' : '自适应摸底'} · 最多 {paper.adaptive_limit} 题</span><ArrowRight size={16} />
          </Link>
          <p className="my-2 text-xs leading-5 text-[var(--muted-foreground)]">每答一题，系统根据答案选择下一题。可以中途退出，下次继续。</p>
          <Link href={`/student/diagnosis?paper=${encodeURIComponent(paper.id)}`}
            className="flex min-h-11 items-center justify-between gap-2 rounded-xl border border-[var(--border)] px-4 text-sm">
            {continuing ? '继续整卷作答' : completed ? '再次练习整卷' : '整卷作答或打印'}<ArrowRight size={16} />
          </Link>
        </div></article>
    })}</div> : !message && <section className={surface + ' px-6 py-14 text-center'}><FileText size={36} className="mx-auto text-[var(--muted-foreground)]" /><h2 className="mt-4 text-lg font-semibold">当前还没有可用试卷</h2><p className="mx-auto mt-2 max-w-md text-sm leading-7 text-[var(--muted-foreground)]">请先确认已选择当前年级的教材。教材已选但没有试卷时，请联系老师安排；试卷发布后会出现在这里。</p><Link href="/student/materials" className="mt-5 inline-flex rounded-xl border border-[var(--border)] px-5 py-3 text-sm">查看我的教材</Link></section>}
  </div></main>
}
