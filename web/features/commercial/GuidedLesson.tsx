'use client'

import { useState } from 'react'
import { ArrowLeft, ArrowRight, BookOpen, ChevronDown, Lightbulb, LoaderCircle } from 'lucide-react'
import { studentMicroLesson, type MicroLesson } from '@/lib/commercial-api'

export default function GuidedLesson({ id, cached, completed = false }: {
  id: string
  cached?: MicroLesson
  completed?: boolean
}) {
  const [generated, setGenerated] = useState<MicroLesson>()
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [expanded, setExpanded] = useState(false)
  const [step, setStep] = useState(0)
  const [choice, setChoice] = useState<number>()
  const [attempts, setAttempts] = useState(0)
  const lesson = generated ?? cached
  const finished = lesson && (choice === lesson.correct_index || attempts >= 2)

  async function toggle() {
    if (lesson) {
      setExpanded(!expanded)
      return
    }
    setLoading(true)
    setError('')
    try {
      setGenerated(await studentMicroLesson(id))
      setExpanded(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : '暂时无法生成微课，请稍后重试')
    } finally {
      setLoading(false)
    }
  }

  return (
    <section className="mb-5 border-b border-[var(--border)] pb-4 text-sm leading-6">
      <button type="button" onClick={toggle} disabled={loading} aria-expanded={expanded}
        className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-[var(--primary)]/10 px-4 font-semibold text-[var(--primary)]">
        {loading ? <LoaderCircle size={17} className="animate-spin" /> : <BookOpen size={17} />}
        {loading ? '正在准备微课…' : expanded ? '收起微课' : lesson ? '回看 AI 微课' : error ? '重新生成微课' : '学习 AI 微课'}
        {lesson && <ChevronDown size={16} className={expanded ? 'rotate-180' : ''} />}
      </button>
      {error && <p role="alert" className="mt-2 text-amber-700">{error}</p>}
      {expanded && lesson && <div className="mt-4 space-y-4 whitespace-pre-wrap break-words">
        <h3 className="text-base font-semibold">{lesson.focus}</h3>
        <progress className="block h-1.5 w-full accent-emerald-600" aria-label="微课进度" value={step + 1} max={lesson.steps.length + 1} />
        <div aria-live="polite">
          {step < lesson.steps.length ? <>
            <p className="mb-1 text-xs text-[var(--muted-foreground)]">第 {step + 1} 步，共 {lesson.steps.length} 步</p>
            <p>{lesson.steps[step]}</p>
          </> : <>
            <h4 className="mb-1 font-semibold">引导例题</h4>
            <p>{lesson.example}</p>
            <div className="my-3 grid gap-2">
              {lesson.options.map((option, index) => (
                <button key={option} type="button" disabled={!!finished || choice === index}
                  onClick={() => { setChoice(index); setAttempts(value => value + 1) }}
                  className={`flex min-h-11 gap-3 rounded-lg border px-3 py-2 text-left ${
                    finished && index === lesson.correct_index ? 'border-emerald-600 bg-emerald-500/10' :
                    choice === index ? 'border-amber-500 bg-amber-500/10' : 'border-[var(--border)] enabled:hover:border-[var(--primary)]'
                  }`}>
                  <b>{'ABC'[index]}</b><span className="min-w-0">{option}</span>
                </button>
              ))}
            </div>
            {finished ? <p><b>{choice === lesson.correct_index ? '答对了。' : `正确选项是 ${'ABC'[lesson.correct_index]}。`}</b>{lesson.explanation}</p>
              : choice !== undefined && <p className="flex items-start gap-2"><Lightbulb size={18} className="mt-1 shrink-0 text-amber-600" />{lesson.hint} 再试一次。</p>}
          </>}
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <button type="button" className="inline-flex items-center gap-1 disabled:invisible" disabled={!step} onClick={() => setStep(step - 1)}><ArrowLeft size={16} />上一步</button>
          {step < lesson.steps.length ? <button type="button" onClick={() => setStep(step + 1)} className="inline-flex min-h-10 items-center gap-1 font-medium text-[var(--primary)]">
            {step + 1 === lesson.steps.length ? '试做例题' : '下一步'}<ArrowRight size={16} />
          </button> : finished && <button type="button" className="min-h-10 font-medium text-[var(--primary)]" onClick={() => setExpanded(false)}>{completed ? '返回练习结果' : '开始独立练习'}</button>}
        </div>
      </div>}
    </section>
  )
}
