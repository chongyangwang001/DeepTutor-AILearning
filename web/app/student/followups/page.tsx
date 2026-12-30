'use client'

import Link from 'next/link'
import { useEffect, useMemo, useState } from 'react'
import { useRef } from 'react'
import {
  ArrowLeft,
  CheckCircle2,
  ChevronRight,
  CircleHelp,
  LoaderCircle,
  RefreshCw,
  Send,
  Sparkles, Upload,
} from 'lucide-react'
import MarkdownRenderer from '@/components/common/MarkdownRenderer'
import { startDailyTask, studentFollowups, submitStudentFollowup, uploadStudentFollowupAttachment, type MicroLesson } from '@/lib/commercial-api'
import GuidedLesson from '@/features/commercial/GuidedLesson'
import { PracticeContinuation } from '@/features/commercial/DailyPlan'
import { cn, surface } from '@/features/commercial/components'

type Question = {
  question_id: string
  type: string
  difficulty?: string
  stem: string
  options?: string[]
  subject?: string
  material_name?: string
}
type Followup = {
  id: string
  material_id: string
  knowledge_point_id: string
  lesson?: string
  status: 'pending' | 'ready' | 'failed' | 'completed'
  knowledge_point_name: string
  material_name: string
  subject: string
  result?: {
    micro_lesson?: MicroLesson
    kind?: string
    reason?: string
    mastery_status?: string
    explanation?: string
    stem?: string
    answer?: string
    reference_answer?: string
    mastery_before?: number
    mastery_after?: number
    next_step?: string
    error?: string
    score?: number
    feedback?: string
    verdict?: string
    confidence?: number
    summary?: string
    likely_reason?: string
    misconception?: string
    correction_guidance?: string
    guiding_question?: string
  }
  question?: Question | null
  attachments?: Array<{ filename: string }>
}

const typeLabel: Record<string, string> = {
  choice: '单项选择题',
  multiple_choice: '多项选择题',
  判断: '判断题',
  填空: '填空题',
  简答: '简答题',
  written: '简答题',
  short_answer: '简答题',
}

function ready(question: Question, answer: string | undefined) {
  return question.type === '简答' ||
    question.type === 'written' ||
    question.type === 'short_answer' ||
    question.type === '填空'
    ? Boolean(answer?.trim())
    : Boolean(answer)
}

function optionsFor(question: Question) {
  return question.options?.length
    ? question.options
    : question.type === '判断'
      ? ['正确', '错误']
      : []
}

export default function FollowupsPage() {
  const [tasks, setTasks] = useState<Followup[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [busy, setBusy] = useState<string>('')
  const [notice, setNotice] = useState('')
  const [attachments, setAttachments] = useState<Record<string, string>>({})
  const [uploading, setUploading] = useState<string>('')
  const viewedLessons = useRef(new Set<string>())
  const editorRefs = useRef<Record<string, HTMLTextAreaElement | null>>({})

  const mathSymbols = ['+', '−', '×', '÷', '=', '≠', '≤', '≥', '√', 'π', '∠', '△', '°', '²', '³', '½', '\\frac{}{}', '\\sqrt{}', '^{}', '_{}', '|x|']
  function insertMath(id: string, symbol: string) {
    const editor = editorRefs.current[id]
    if (!editor) {
      setAnswer(id, `${answers[id] || ''}${symbol}`)
      return
    }
    const start = editor.selectionStart ?? editor.value.length
    const end = editor.selectionEnd ?? start
    const next = `${editor.value.slice(0, start)}${symbol}${editor.value.slice(end)}`
    setAnswer(id, next)
    requestAnimationFrame(() => {
      editor.focus()
      editor.setSelectionRange(start + symbol.length, start + symbol.length)
    })
  }

  async function load(silent = false) {
    silent ? setRefreshing(true) : setLoading(true)
    try {
      setTasks(await studentFollowups())
    } catch (error) {
      setNotice(error instanceof Error ? error.message : '追踪任务加载失败')
    } finally {
      silent ? setRefreshing(false) : setLoading(false)
    }
  }

  useEffect(() => {
    setSelected(new URLSearchParams(window.location.search).get('task'))
    let cancelled = false
    let timer: number | undefined
    async function poll() {
      try {
        const value = await studentFollowups()
        if (!cancelled) {
          setTasks(value)
          if (value.some((item: Followup) => item.status === 'pending'))
            timer = window.setTimeout(poll, 5000)
        }
      } catch {
        if (!cancelled) setNotice('追踪任务加载失败，请稍后刷新')
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    void poll()
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [])

  const visible = useMemo(() => selected ? tasks.filter(task => task.id === selected) : tasks, [tasks, selected])
  const activeTasks = visible.filter(task => task.status !== 'completed')
  const completedTasks = visible.filter(task => task.status === 'completed')

  async function retry(task: Followup) {
    setBusy(task.id)
    try {
      const { id } = await startDailyTask(task.material_id, task.knowledge_point_id)
      window.location.assign(`/student/followups?task=${encodeURIComponent(id)}`)
    } catch (error) {
      setNotice(error instanceof Error ? error.message : '请刷新今日学习计划')
      setBusy('')
    }
  }

  function setAnswer(id: string, value: string) {
    setAnswers(previous => ({ ...previous, [id]: value }))
  }
  function toggleMultiple(id: string, option: string) {
    const selected = new Set((answers[id] || '').split('|').filter(Boolean))
    selected.has(option) ? selected.delete(option) : selected.add(option)
    setAnswer(id, Array.from(selected).join('|'))
  }
  async function submit(task: Followup) {
    if (!task.question) return
    const answer = answers[task.id] || ''
    if (!ready(task.question, answer) && !attachments[task.id]) {
      setNotice('请填写答案，或上传手写解题照片后再提交。')
      return
    }
    setBusy(task.id)
    setNotice('')
    try {
      const result = await submitStudentFollowup(task.id, task.question.question_id, answer, viewedLessons.current.has(task.id))
      await load(true)
      if (result.verdict === 'uncertain') setNotice(result.message)
      setAnswers(previous => {
        const next = { ...previous }
        delete next[task.id]
        return next
      })
    } catch (error) {
      setNotice(error instanceof Error ? error.message : '提交失败，请稍后重试')
    } finally {
      setBusy('')
    }
  }

  async function upload(task: Followup, file: File) {
    if (!task.question) return
    setUploading(task.id)
    setNotice('')
    try {
      const result = await uploadStudentFollowupAttachment(task.id, file, task.question.question_id)
      setAttachments(previous => ({ ...previous, [task.id]: result.filename || file.name }))
    } catch (error) {
      setNotice(error instanceof Error ? error.message : '上传失败，请重试')
    } finally {
      setUploading('')
    }
  }

  function renderTask(task: Followup) {
    const question = task.question
    const value = answers[task.id] || ''
    return (
      <section key={task.id} className={surface + ' overflow-hidden'}>
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--border)] bg-[var(--muted)]/40 px-5 py-4">
          <div className="min-w-0">
            <p className="text-xs text-[var(--primary)]">
              {task.subject || '综合学习'} · {task.material_name}
            </p>
            <h2 className="mt-1 text-lg font-semibold">{task.knowledge_point_name}</h2>
            <p className="mt-1 text-xs text-[var(--muted-foreground)]">
              {task.result?.kind === 'review' ? '间隔复习' : task.result?.kind === 'coverage' ? '新知识点补测' : '专项练习'}
            </p>
          </div>
          <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-amber-500/10 px-3 py-1 text-xs text-amber-700">
            <CircleHelp size={14} />
            {task.status === 'ready' ? '待作答' : task.status === 'pending' ? '准备中' : '出题失败'}
          </span>
        </div>
        {task.status === 'pending' && (
          <div className="flex items-center gap-3 p-6 text-sm text-[var(--muted-foreground)]">
            <LoaderCircle size={18} className="animate-spin text-[var(--primary)]" />
            正在根据这个知识点生成新的迁移题，请稍候...
          </div>
        )}
        {task.status === 'failed' && (
          <div className="flex flex-wrap items-center justify-between gap-3 p-6 text-sm">
            <span className="text-red-600">
              {task.result?.error || '追踪题生成失败，请联系校区管理员。'}
            </span>
            <button
              disabled={busy === task.id}
              onClick={() => void retry(task)}
              className="inline-flex h-9 items-center gap-2 rounded-lg border border-[var(--border)] px-3"
            >
              <RefreshCw size={14} />
              重新出题
            </button>
          </div>
        )}
        {task.status === 'ready' && question && (
          <div className="p-5 sm:p-7">
            {task.result?.reason && <p className="mb-3 text-sm text-[var(--muted-foreground)]">{task.result.reason}</p>}
            <GuidedLesson id={task.id} cached={task.result?.micro_lesson} />
            {task.lesson && <details className="mb-5 border-b border-[var(--border)] pb-4" onToggle={event => { if (event.currentTarget.open) viewedLessons.current.add(task.id) }}>
              <summary className="cursor-pointer text-sm font-medium text-[var(--primary)]">知识点讲解（查看后本题计为辅助练习）</summary>
              <div className="mt-3 text-sm leading-7"><MarkdownRenderer content={task.lesson} enableMath /></div>
            </details>}
            <div className="mb-4 flex flex-wrap items-center gap-2 text-xs text-[var(--muted-foreground)]">
              <span className="rounded-full bg-[var(--primary)]/10 px-2.5 py-1 text-[var(--primary)]">
                {typeLabel[question.type] || question.type}
              </span>
              <span>{question.difficulty || '提高'}</span>
            </div>
            <div className="text-sm leading-7">
              <MarkdownRenderer content={question.stem} enableMath enableCode allowHtml />
            </div>
            {question.type === '简答' ||
            question.type === 'written' ||
            question.type === 'short_answer' ||
            question.type === '填空' ? (
              <textarea
                ref={element => { editorRefs.current[task.id] = element }}
                value={value}
                onChange={event => setAnswer(task.id, event.target.value)}
                placeholder={question.type === '填空' ? '填写答案' : '写出你的思路、步骤和结论'}
                className="mt-6 min-h-32 w-full resize-y rounded-2xl border border-[var(--input)] bg-[var(--background)] p-4 text-sm leading-6 outline-none focus:border-[var(--primary)] focus:ring-4 focus:ring-[var(--primary)]/10"
              />
            ) : (
              <div className="mt-6 grid gap-3">
                {optionsFor(question).map(option => {
                  const selected =
                    question.type === 'multiple_choice'
                      ? value.split('|').includes(option)
                      : value === option
                  return (
                    <label
                      key={option}
                      className={cn(
                        'flex cursor-pointer items-start gap-3 rounded-2xl border p-4 text-sm',
                        selected
                          ? 'border-[var(--primary)] bg-[var(--primary)]/10'
                          : 'border-[var(--border)] hover:bg-[var(--muted)]'
                      )}
                    >
                      <input
                        type={question.type === 'multiple_choice' ? 'checkbox' : 'radio'}
                        name={task.id}
                        checked={selected}
                        onChange={() =>
                          question.type === 'multiple_choice'
                            ? toggleMultiple(task.id, option)
                            : setAnswer(task.id, option)
                        }
                        className="mt-1 h-4 w-4 accent-[var(--primary)]"
                      />
                      <span className="min-w-0 flex-1">
                        <MarkdownRenderer content={option} variant="compact" enableMath allowHtml />
                      </span>
                    </label>
                  )
                })}
              </div>
            )}
            {(question.type === '简答' || question.type === 'written' || question.type === 'short_answer' || question.type === '填空') && (
              <>
                <div className="mt-3 flex flex-wrap gap-1.5 rounded-xl border border-[var(--border)] bg-[var(--muted)]/40 p-2">
                  {mathSymbols.map(symbol => <button type="button" key={symbol} onClick={() => insertMath(task.id, symbol)} className="min-w-8 rounded-lg border border-[var(--border)] bg-[var(--background)] px-2 py-1.5 text-sm hover:border-[var(--primary)]" title={`插入 ${symbol}`}>{symbol}</button>)}
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-[var(--muted-foreground)]">
                  <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg border border-[var(--border)] px-3 py-2 hover:bg-[var(--muted)]">
                    <Upload size={14} />
                    {uploading === task.id ? '正在上传...' : '上传手写解题照片 / PDF'}
                    <input type="file" accept="image/jpeg,image/png,image/webp,application/pdf" className="sr-only" disabled={uploading === task.id} onChange={event => { const file = event.target.files?.[0]; if (file) void upload(task, file); event.currentTarget.value = '' }} />
                  </label>
                  {attachments[task.id] && <span className="text-emerald-600">已上传：{attachments[task.id]}</span>}
                </div>
              </>
            )}
            <button
              disabled={busy === task.id || uploading === task.id}
              onClick={() => void submit(task)}
              className="mt-6 inline-flex h-10 items-center gap-2 rounded-xl bg-[var(--primary)] px-5 text-sm text-[var(--primary-foreground)] disabled:opacity-50"
            >
              {busy === task.id ? (
                <LoaderCircle size={15} className="animate-spin" />
              ) : (
                <Send size={15} />
              )}
              {busy === task.id ? 'AI 正在分析...' : '提交追踪题'}
            </button>
          </div>
        )}
      </section>
    )
  }

  if (loading)
    return (
      <main className="flex min-h-dvh items-center justify-center gap-3 bg-[var(--background)] text-[var(--foreground)]">
        <LoaderCircle size={22} className="animate-spin text-[var(--primary)]" />
        <span className="text-sm text-[var(--muted-foreground)]">正在准备知识点追踪任务...</span>
      </main>
    )
  return (
    <main className="min-h-dvh overflow-y-auto bg-[var(--background)] px-4 py-5 text-[var(--foreground)] sm:px-8 sm:py-8">
      <div className="mx-auto max-w-4xl">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Link
            href="/student"
            className="inline-flex items-center gap-2 text-sm text-[var(--muted-foreground)]"
          >
            <ArrowLeft size={16} />
            返回学生主页
          </Link>
          <button
            onClick={() => void load(true)}
            disabled={refreshing}
            className="inline-flex h-9 items-center gap-2 rounded-lg border border-[var(--border)] px-3 text-sm"
          >
            {refreshing ? (
              <LoaderCircle size={14} className="animate-spin" />
            ) : (
              <RefreshCw size={14} />
            )}
            刷新任务
          </button>
        </div>
        <header className="mt-8 border-b border-[var(--border)] pb-6">
          <p className="flex items-center gap-2 text-xs font-semibold tracking-[0.16em] text-[var(--primary)]">
            <Sparkles size={15} />
            系统自动安排
          </p>
          <h1 className="mt-2 text-3xl font-semibold">知识点追踪练习</h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-[var(--muted-foreground)]">
            系统会根据你的年级、教材和测评结果，针对不确定的知识点安排新的题目。完成后会再次分析掌握程度，并调整学习计划。
          </p>
        </header>
        {notice && (
          <p className="mt-5 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-800">
            {notice}
          </p>
        )}
        {activeTasks.length ? (
          <div className="mt-6 grid gap-5">
            {activeTasks.map(renderTask)}
          </div>
        ) : (selected && completedTasks.length) || notice ? null : (
          <section className={surface + ' mt-8 p-8 text-center sm:p-12'}>
            <CheckCircle2 size={42} className="mx-auto text-emerald-600" />
            <h2 className="mt-4 text-xl font-semibold">{selected ? '这项任务已更新，请返回首页查看' : '当前没有待完成的追踪题'}</h2>
            <p className="mt-2 text-sm leading-6 text-[var(--muted-foreground)]">
              系统会在新的测评或学习活动后，自动安排需要确认的知识点。
            </p>
            <Link
              href="/student/knowledge"
              className="mt-6 inline-flex items-center gap-2 text-sm text-[var(--primary)]"
            >
              查看知识分布图
              <ChevronRight size={15} />
            </Link>
          </section>
        )}
        {completedTasks.length > 0 && (
          <section className="mt-9">
            <h2 className="text-lg font-semibold">{selected ? '本次练习结果' : '最近完成'}</h2>
            <div className="mt-3 grid gap-3">
              {completedTasks.slice(0, 8).map(task => (
                <div key={task.id} className={surface + ' p-4'}>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">{task.knowledge_point_name}</p>
                      <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                        {task.material_name} · {task.result?.feedback || '已完成掌握度复核'}
                      </p>
                    </div>
                    <span
                      className={cn(
                        'shrink-0 text-sm font-semibold',
                        task.result?.verdict === 'correct' ? 'text-emerald-600' : 'text-amber-700'
                      )}
                    >
                      {task.result?.verdict === 'uncertain' ? '待确认' : `${task.result?.score ?? 0} 分`}
                    </span>
                  </div>
                  {task.result?.mastery_after != null && task.result.verdict !== 'uncertain' && (
                    <p className="mt-3 flex items-center gap-2 text-sm">
                      本次知识点掌握度
                      {task.result.mastery_before != null && <>{task.result.mastery_before}% <ChevronRight size={14} aria-label="变为" /></>}
                      <strong>{task.result.mastery_after}%</strong> {task.result.mastery_status}
                    </p>
                  )}
                  {(task.result?.stem || task.result?.explanation || task.result?.reference_answer) && (
                    <details open={!!selected} className="mt-4 border-t border-[var(--border)] pt-3 text-sm leading-7">
                      <summary className="cursor-pointer font-medium">作答与解析</summary>
                      {task.result.stem && <MarkdownRenderer content={task.result.stem} enableMath />}
                      <div className="my-3 grid gap-3 break-words sm:grid-cols-2">
                        {task.result.answer != null && <div className="min-w-0 rounded-lg bg-[var(--muted)] p-3">
                          <b>我的答案</b>
                          <p className="whitespace-pre-wrap">{task.result.answer.trim() || '已提交手写附件'}</p>
                        </div>}
                        {task.result.reference_answer && <div className="min-w-0 rounded-lg bg-emerald-500/10 p-3">
                          <b>参考答案</b>
                          <MarkdownRenderer content={task.result.reference_answer} enableMath />
                        </div>}
                      </div>
                      {task.result.explanation && <><b>题目解析</b><MarkdownRenderer content={task.result.explanation} enableMath /></>}
                    </details>
                  )}
                  {task.result?.micro_lesson && <div className="mt-4"><GuidedLesson id={task.id} cached={task.result.micro_lesson} completed /></div>}
                  {task.result?.next_step && <p className="mt-3 text-sm">{task.result.next_step}</p>}
                  {task.result?.likely_reason && (
                    <p className="mt-3 rounded-lg bg-amber-500/10 p-3 text-sm leading-6">
                      <span className="font-medium">可能的解题思路（AI 推测）</span>
                      <br />
                      {task.result.likely_reason}
                    </p>
                  )}
                  {task.result?.misconception && (
                    <p className="mt-2 text-sm leading-6">
                      <span className="font-medium">需要澄清：</span>
                      {task.result.misconception}
                    </p>
                  )}
                  {task.result?.correction_guidance && (
                    <p className="mt-2 rounded-lg bg-emerald-500/10 p-3 text-sm leading-6">
                      <span className="font-medium">试着这样修正</span>
                      <br />
                      {task.result.correction_guidance}
                    </p>
                  )}
                  {task.result?.guiding_question && (
                    <p className="mt-2 text-sm leading-6">
                      <span className="font-medium">想一想：</span>
                      {task.result.guiding_question}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </section>
        )}
        {completedTasks.some(task => task.result?.verdict === 'incorrect') && (
          <Link href="/student/mistakes" className="mt-5 inline-flex min-h-11 items-center gap-1 text-sm font-medium text-[var(--primary)]">查看错题本<ChevronRight size={16} /></Link>
        )}
        {selected && completedTasks.length > 0 && <PracticeContinuation key={selected} id={selected} />}
        {selected && <Link href="/student" className="mt-6 inline-flex items-center gap-2 text-sm font-medium text-[var(--primary)]">返回今日学习<ChevronRight size={16} /></Link>}
      </div>
    </main>
  )
}
