'use client'

import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useEffect, useState } from 'react'
import { ArrowRight, CheckCircle2, Clock3, LoaderCircle, RefreshCw, Target } from 'lucide-react'
import { startDailyTask, studentDailyPlan, type DailyTask as Task, type StudentPlan as Plan } from '@/lib/commercial-api'

const actions = { pending: '查看进度', failed: '重新出题', ready: '开始练习', due: '开始练习', completed: '查看结果' }

export function PracticeContinuation({ id }: { id: string }) {
  const [plan, setPlan] = useState<Plan>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    studentDailyPlan().then(value => {
      if (active) setPlan(value)
    }).catch(() => {
      if (active) setError('今日任务加载失败，请返回首页查看。')
    })
    return () => { active = false }
  }, [id])

  const tasks = plan?.tasks ?? []
  const done = tasks.filter(task => task.status === 'completed')
  const next = tasks.find(task => task.status === 'ready' || task.status === 'due')
    ?? tasks.find(task => task.status !== 'completed')
  async function proceed(task: Task) {
    setBusy(true)
    setError('')
    try {
      const opened = await startDailyTask(task.material_id, task.knowledge_point_id)
      window.location.assign(`/student/followups?task=${encodeURIComponent(opened.id)}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : '打开失败，请重试')
      setBusy(false)
    }
  }

  if (!done.some(task => task.task_id === id)) return error ? <p role="alert">{error}</p> : null
  return (
    <section aria-label="今日进度" className="mt-6 border-t border-[var(--border)] pt-5">
      <p className="flex items-center gap-2 font-semibold">
        <CheckCircle2 size={18} className="text-emerald-600" />
        {next ? '今日已完成' : '今日任务全部完成'} {done.length}/{tasks.length}
      </p>
      {next ? <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
        <span className="min-w-0 break-words text-sm">下一项：{next.material_name} · {next.name}</span>
        <button disabled={busy} onClick={() => void proceed(next)} className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-[var(--primary)] px-4 text-sm font-medium text-[var(--primary-foreground)] disabled:opacity-60">
          {next.status === 'ready' || next.status === 'due' ? '继续练习' : actions[next.status]}
          {busy ? <LoaderCircle size={16} className="animate-spin" /> : <ArrowRight size={16} />}
        </button>
      </div> : <div className="mt-3 flex flex-wrap justify-between gap-3 text-sm">
        {plan?.next_date && <span>下次复习：{plan.next_date}</span>}
        <Link href="/student/knowledge" className="text-[var(--primary)]">查看知识地图</Link>
      </div>}
      {error && <p role="alert" className="mt-2 text-sm text-red-600">{error}</p>}
    </section>
  )
}

export default function DailyPlan({ plan }: { plan: Plan }) {
  const router = useRouter()
  const [busy, setBusy] = useState<Task>()
  const [error, setError] = useState('')
  const done = plan.tasks.filter(task => task.status === 'completed').length

  async function open(task: Task) {
    setBusy(task)
    setError('')
    try {
      const { id } = await startDailyTask(task.material_id, task.knowledge_point_id)
      router.push(`/student/followups?task=${encodeURIComponent(id)}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : '任务打开失败，请刷新后重试')
      setBusy(undefined)
    }
  }

  return (
    <section aria-labelledby="daily-title">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 id="daily-title" className="text-2xl font-bold">今日学习</h1>
        <span className="text-sm text-slate-600">{plan.date} · 已完成 {done}/{plan.tasks.length}</span>
      </div>
      <progress className="my-3 h-2 w-full accent-emerald-600" value={done} max={plan.tasks.length} aria-label="今日学习进度" />
      <ul className="divide-y divide-slate-200 border-y border-slate-200">
        {plan.tasks.map(task => {
          const completed = task.status === 'completed'
          const review = task.kind === 'review'
          const Icon = completed ? CheckCircle2 : task.status === 'pending' ? Clock3 : review ? RefreshCw : Target
          return (
            <li key={`${task.material_id}:${task.knowledge_point_id}`} className="flex items-center gap-3 py-4">
              <Icon size={22} className={completed ? 'shrink-0 text-emerald-600' : 'shrink-0 text-indigo-600'} />
              <div className="min-w-0 flex-1 break-words">
                <p className="text-xs text-slate-600">{task.material_name} · {review ? `${task.interval} 天复习` : task.kind === 'coverage' ? '新知识点补测' : '专项练习'}</p>
                <h2 className="mt-1 font-semibold">{task.name}</h2>
              </div>
              <button disabled={!!busy} onClick={() => void open(task)}
                className={`inline-flex min-h-11 shrink-0 items-center gap-1 rounded-lg px-3 text-sm font-medium disabled:opacity-60 ${completed ? 'text-emerald-700' : 'bg-indigo-600 text-white hover:bg-indigo-700'}`}>
                {actions[task.status]}{busy === task ? <LoaderCircle size={16} className="animate-spin" /> : <ArrowRight size={16} />}
              </button>
            </li>
          )
        })}
      </ul>
      {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
      <div className="mt-3 flex flex-wrap justify-between gap-2 text-sm">
        <span className="text-slate-600">{plan.next_date && `下次复习：${plan.next_date}`}</span>
        <Link href="/student/followups" className="text-indigo-700">全部追踪练习</Link>
      </div>
    </section>
  )
}
