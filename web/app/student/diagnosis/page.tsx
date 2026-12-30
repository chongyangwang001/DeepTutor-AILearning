'use client'

import Link from 'next/link'
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowLeft,
  Calculator,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  Download,
  FileText,
  Image as ImageIcon,
  LoaderCircle,
  Search,
  Send,
  Sparkles,
  Upload,
} from 'lucide-react'
import MarkdownRenderer from '@/components/common/MarkdownRenderer'
import {
  startInitialStudentAssessment,
  startStudentPaper,
  studentAssessmentReport,
  submitStudentAssessment,
  uploadStudentAssessmentAttachment,
} from '@/lib/commercial-api'
import { cn, surface } from '@/features/commercial/components'

type Question = {
  question_id: string
  subject: string
  material_name: string
  type: string
  difficulty?: string
  stem: string
  options?: string[]
  order: number
}

type ActiveEditor = { questionId: string; kind: 'text' | 'blank'; index?: number }

const typeLabel: Record<string, string> = {
  choice: '单项选择题',
  multiple_choice: '多项选择题',
  判断: '判断题',
  填空: '填空题',
  简答: '简答题',
}

const difficultyLabel: Record<string, string> = { 基础: '基础', 提高: '提高', 综合: '综合' }

const mathSymbols = [
  { label: '＋', value: '＋' },
  { label: '－', value: '－' },
  { label: '×', value: '×' },
  { label: '÷', value: '÷' },
  { label: '±', value: '±' },
  { label: '＝', value: '＝' },
  { label: '≠', value: '≠' },
  { label: '≤', value: '≤' },
  { label: '≥', value: '≥' },
  { label: '√', value: '√' },
  { label: '²', value: '²' },
  { label: '³', value: '³' },
  { label: 'π', value: 'π' },
  { label: '∠', value: '∠' },
  { label: '°', value: '°' },
  { label: '△', value: '△' },
  { label: '∵', value: '∵' },
  { label: '∴', value: '∴' },
  { label: '分数', value: '\\frac{}{}' },
  { label: '平方根', value: '\\sqrt{}' },
  { label: '上标', value: '^{}' },
  { label: '下标', value: '_{}' },
]

function blankParts(stem: string) {
  const pattern = /_{2,}|＿{2,}|（\s*）|\(\s*\)/g
  const matches = Array.from(stem.matchAll(pattern))
  if (!matches.length) return { parts: [stem], count: 1 }
  const parts: string[] = []
  let cursor = 0
  for (const match of matches) {
    parts.push(stem.slice(cursor, match.index))
    cursor = (match.index || 0) + match[0].length
  }
  parts.push(stem.slice(cursor))
  return { parts, count: matches.length }
}

function fillValues(answer: string | undefined, count: number) {
  const values = (answer || '').split(/[；;]/)
  return Array.from({ length: count }, (_, index) => values[index] || '')
}

function answerReady(question: Question, answer: string | undefined) {
  if (question.type === '简答') return Boolean(answer?.trim())
  if (question.type === '填空') {
    const { count } = blankParts(question.stem)
    return fillValues(answer, count).every(value => Boolean(value.trim()))
  }
  return Boolean(answer)
}

function answerOptions(question: Question) {
  return question.options?.length
    ? question.options
    : question.type === '判断'
      ? ['正确', '错误']
      : []
}

function OptionMarkdown({ value }: { value: string }) {
  return <MarkdownRenderer content={value} variant="compact" enableMath allowHtml />
}

function FillBlankAnswer({
  question,
  answer,
  inputRefs,
  onChange,
  onFocus,
}: {
  question: Question
  answer?: string
  inputRefs: React.MutableRefObject<Record<string, HTMLInputElement | null>>
  onChange: (index: number, value: string) => void
  onFocus: (index: number) => void
}) {
  const { parts, count } = blankParts(question.stem)
  const values = fillValues(answer, count)
  return (
    <div className="rounded-2xl border border-[var(--border)] bg-[var(--background)] p-4 text-base leading-9 sm:p-5">
      {parts.map((part, index) => (
        <span key={`blank-part-${index}`} className="align-middle">
          {part && (
            <MarkdownRenderer content={part} className="inline" enableMath enableCode allowHtml />
          )}
          {index < parts.length - 1 && (
            <input
              ref={element => {
                inputRefs.current[`${question.question_id}:${index}`] = element
              }}
              value={values[index]}
              aria-label={`第${index + 1}个填空`}
              onFocus={() => onFocus(index)}
              onChange={event => onChange(index, event.target.value)}
              className="mx-1 inline-block h-9 min-w-24 max-w-[min(48vw,18rem)] rounded-lg border-0 border-b-2 border-[var(--primary)] bg-[var(--primary)]/5 px-2 text-center align-baseline text-sm outline-none transition focus:bg-[var(--primary)]/10 focus:ring-2 focus:ring-[var(--primary)]/20"
            />
          )}
        </span>
      ))}
    </div>
  )
}

export default function DiagnosisPage() {
  const [questions, setQuestions] = useState<Question[]>([])
  const [assessmentId, setAssessmentId] = useState('')
  const [paperName, setPaperName] = useState('')
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [adaptive, setAdaptive] = useState<{ step: number; limit: number; reason: string }>()
  const [currentIndex, setCurrentIndex] = useState(0)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [readingReport, setReadingReport] = useState(false)
  const [result, setResult] = useState<any>()
  const [message, setMessage] = useState('')
  const [uploading, setUploading] = useState('')
  const [uploadedQuestionIds, setUploadedQuestionIds] = useState<Set<string>>(new Set())
  const [paperUploaded, setPaperUploaded] = useState(false)
  const [activeEditor, setActiveEditor] = useState<ActiveEditor | null>(null)
  const textareaRefs = useRef<Record<string, HTMLTextAreaElement | null>>({})
  const inputRefs = useRef<Record<string, HTMLInputElement | null>>({})

  useEffect(() => {
    let active = true
    const params = new URLSearchParams(window.location.search)
    const report = params.get('report')
    const paper = params.get('paper')
    setReadingReport(report !== null)
    const request = report !== null ? studentAssessmentReport(report)
      : paper ? startStudentPaper(paper, params.get('mode') === 'adaptive') : startInitialStudentAssessment()
    request
      .then(value => {
        if (!active) return
        if (report !== null) {
          if (value.status !== 'completed') throw new Error('测评尚未完成，暂时没有报告')
          setQuestions(value.questions || [])
          setResult(value)
          setDone(true)
          return
        }
        setAssessmentId(value.id)
        if (value.type === 'adaptive') {
          setAdaptive(value)
          if (value.uploaded) setUploadedQuestionIds(new Set([value.questions[0].question_id]))
        }
        setPaperName(value.paper_name || '')
        setQuestions((value.questions || []).sort((a: Question, b: Question) => a.order - b.order))
        try {
          const saved = JSON.parse(localStorage.getItem(`student-paper:${value.id}`) || '{}')
          if (saved && typeof saved === 'object' && !Array.isArray(saved)) setAnswers(saved)
        } catch {
          // Answering still works when browser storage is unavailable.
        }
      })
      .catch(error => {
        if (active) setMessage(error instanceof Error ? error.message : '暂无测评内容')
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    if (!assessmentId || done) return
    try {
      localStorage.setItem(`student-paper:${assessmentId}`, JSON.stringify(answers))
    } catch {
      // Answering still works without local storage.
    }
  }, [assessmentId, answers, done])

  const current = questions[currentIndex]
  const isComplete = (question: Question) =>
    paperUploaded ||
    uploadedQuestionIds.has(question.question_id) ||
    answerReady(question, answers[question.question_id])
  const completedCount = useMemo(
    () =>
      questions.filter(
        question =>
          paperUploaded ||
          uploadedQuestionIds.has(question.question_id) ||
          answerReady(question, answers[question.question_id])
      ).length,
    [answers, paperUploaded, questions, uploadedQuestionIds]
  )
  const total = adaptive?.limit ?? questions.length
  const completed = adaptive ? adaptive.step - 1 : completedCount
  const progress = total ? Math.round((completed / total) * 100) : 0

  function setAnswer(question: Question, value: string) {
    setAnswers(previous => ({ ...previous, [question.question_id]: value }))
  }

  function setBlankAnswer(question: Question, index: number, value: string) {
    const { count } = blankParts(question.stem)
    const values = fillValues(answers[question.question_id], count)
    values[index] = value
    setAnswer(question, values.join('；'))
  }

  function toggleMultiple(question: Question, option: string) {
    const selected = new Set((answers[question.question_id] || '').split('|').filter(Boolean))
    selected.has(option) ? selected.delete(option) : selected.add(option)
    setAnswer(question, Array.from(selected).join('|'))
  }

  function insertMath(questionId: string, value: string) {
    const target =
      activeEditor?.questionId === questionId ? activeEditor : { questionId, kind: 'text' as const }
    if (target.kind === 'blank' && typeof target.index === 'number') {
      const input = inputRefs.current[`${questionId}:${target.index}`]
      const question = questions.find(item => item.question_id === questionId)
      if (!question) return
      const { count } = blankParts(question.stem)
      const values = fillValues(answers[questionId], count)
      const currentValue = values[target.index] || ''
      const start = input?.selectionStart ?? currentValue.length
      const end = input?.selectionEnd ?? start
      values[target.index] = currentValue.slice(0, start) + value + currentValue.slice(end)
      setAnswer(question, values.join('；'))
      requestAnimationFrame(() => {
        input?.focus()
        input?.setSelectionRange(start + value.length, start + value.length)
      })
      return
    }
    const textarea = textareaRefs.current[questionId]
    const currentValue = answers[questionId] || ''
    const start = textarea?.selectionStart ?? currentValue.length
    const end = textarea?.selectionEnd ?? start
    const question = questions.find(item => item.question_id === questionId)
    if (!question) return
    setAnswer(question, currentValue.slice(0, start) + value + currentValue.slice(end))
    requestAnimationFrame(() => {
      textarea?.focus()
      textarea?.setSelectionRange(start + value.length, start + value.length)
    })
  }

  function mathToolbar(questionId: string) {
    return (
      <div className="mt-3 rounded-xl border border-[var(--border)] bg-[var(--muted)]/45 p-2.5 print-hide">
        <div className="mb-2 flex items-center gap-2 text-xs font-medium text-[var(--muted-foreground)]">
          <Calculator size={14} />
          常用数学符号和公式
        </div>
        <div className="flex flex-wrap gap-1.5">
          {mathSymbols.map(symbol => (
            <button
              key={symbol.label}
              type="button"
              onMouseDown={event => event.preventDefault()}
              onClick={() => insertMath(questionId, symbol.value)}
              className="min-h-8 rounded-lg border border-[var(--border)] bg-[var(--card)] px-2.5 text-xs transition hover:border-[var(--primary)] hover:text-[var(--primary)]"
              title={`插入${symbol.label}`}
            >
              {symbol.label}
            </button>
          ))}
        </div>
      </div>
    )
  }

  async function uploadWork(file: File, questionId = '') {
    if (!assessmentId) return
    setUploading(questionId || 'paper')
    setMessage('')
    try {
      const value = await uploadStudentAssessmentAttachment(assessmentId, file, questionId)
      if (questionId) setUploadedQuestionIds(previous => new Set(previous).add(questionId))
      else setPaperUploaded(true)
      setMessage(value.message || '手写答案已上传，提交试卷后系统会一起判卷。')
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '上传失败，请检查文件后重试')
    } finally {
      setUploading('')
    }
  }

  function printPaper() {
    window.print()
  }

  async function submit() {
    if (completedCount !== questions.length || !assessmentId) {
      setMessage(adaptive ? '请先完成本题或上传解题过程。' : '请完成整套试卷后再提交。不会做的题可以上传手写答案，系统会在判卷时重点分析。')
      return
    }
    setBusy(true)
    setMessage('')
    try {
      const value = await submitStudentAssessment(
        assessmentId,
        questions.map(question => ({
          question_id: question.question_id,
          answer: answers[question.question_id] || '',
        }))
      )
      if (value.type === 'adaptive') {
        setAdaptive(value)
        setQuestions(value.questions)
        setAnswers({})
        setActiveEditor(null)
        setUploadedQuestionIds(new Set())
        document.querySelector('main')?.scrollTo({ top: 0 })
        return
      }
      if (adaptive) setQuestions(value.questions)
      setResult(value)
      setMessage(value.message || '测评已完成')
      setDone(true)
      document.querySelector('main')?.scrollTo({ top: 0 })
      try {
        window.history.replaceState(null, '', '?report=' + encodeURIComponent(assessmentId))
        localStorage.removeItem(`student-paper:${assessmentId}`)
      } catch {
        /* no-op */
      }
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '提交失败，请稍后重试')
    } finally {
      setBusy(false)
    }
  }

  if (loading)
    return (
      <main className="flex min-h-dvh items-center justify-center gap-3 bg-[var(--background)] text-[var(--foreground)]">
        <LoaderCircle className="animate-spin text-[var(--primary)]" size={22} />
        <span className="text-sm text-[var(--muted-foreground)]">正在加载测评内容…</span>
      </main>
    )

  if (readingReport && !done) return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-4 p-6">
      <p role="alert">{message || '暂时无法读取测评报告'}</p>
      <Link href="/student" className="text-[var(--primary)]">返回学习空间</Link>
    </main>
  )

  const printStyles = `
    .print-paper { display: none; }
    @page { size: A4; margin: 10mm 11mm; }
    @media print {
      html, body { height: auto !important; min-height: 0 !important; overflow: visible !important; }
      body { background: #fff !important; color: #000 !important; }
      body * { visibility: hidden !important; }
      .diagnosis-page, .diagnosis-page * { visibility: visible !important; }
      .diagnosis-page { display: block !important; position: static !important; width: auto !important; height: auto !important; min-height: 0 !important; overflow: visible !important; }
      .diagnosis-print-root { display: block !important; width: auto !important; max-width: none !important; height: auto !important; margin: 0 !important; padding: 0 !important; overflow: visible !important; }
      .diagnosis-print-root > :not(.print-paper) { display: none !important; }
      .print-paper { display: block !important; position: static !important; width: auto !important; max-width: none !important; height: auto !important; margin: 0 !important; padding: 0 !important; overflow: visible !important; background: #fff !important; color: #000 !important; }
      .print-paper article { break-inside: auto; page-break-inside: auto; }
      .print-paper .print-choice-grid { display: grid !important; grid-template-columns: 1fr 1fr; column-gap: 18px; }
      .print-paper .print-long-answer { break-inside: avoid-page; page-break-inside: avoid; }
      .print-paper .katex-display { overflow: visible !important; }
      nextjs-portal { display: none !important; }
    }
  `

  return (
    <main className="diagnosis-page h-dvh overflow-y-auto overscroll-contain bg-[var(--background)] text-[var(--foreground)]">
      <style>{printStyles}</style>
      <div className="diagnosis-print-root mx-auto max-w-5xl px-4 py-5 sm:px-8 sm:py-8">
        <div className="print-hide flex flex-wrap items-center justify-between gap-3">
          <Link
            href={done ? '/student' : '/student/papers'}
            className="inline-flex items-center gap-2 text-sm text-[var(--muted-foreground)] hover:text-[var(--foreground)]"
          >
            <ArrowLeft size={16} />
            {done ? '返回学习空间' : '返回试卷中心'}
          </Link>
          {!adaptive && !done && questions.length > 0 && (
            <button
              type="button"
              onClick={printPaper}
              className="inline-flex h-10 items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--card)] px-4 text-sm hover:border-[var(--primary)] hover:text-[var(--primary)]"
            >
              <Download size={16} />
              下载 / 打印试卷
            </button>
          )}
        </div>
        {done ? (
          <section className={surface + ' mx-auto mt-8 max-w-3xl p-7 sm:p-10'}>
            <div className="text-center">
              <CheckCircle2 className="mx-auto text-emerald-600" size={48} />
              <p className="mt-5 text-xs font-semibold tracking-[0.16em] text-[var(--primary)]">
                测评报告
              </p>
              <h1 className="mt-2 text-2xl font-semibold">{result?.paper_name || paperName || '本次测评结果'}</h1>
              <p className="mt-3 text-sm leading-6 text-[var(--muted-foreground)]">
                {result?.completed_at ? new Date(result.completed_at).toLocaleString('zh-CN') + ' 完成' : message}
              </p>
            </div>
            <div className="mt-6 grid gap-3 text-left sm:grid-cols-3">
              <div className="rounded-2xl bg-[var(--muted)] p-4">
                <p className="text-xs text-[var(--muted-foreground)]">{result?.uncertain_points?.length ? '参考得分（有待确认项）' : '试卷得分'}</p>
                <p className="mt-2 text-2xl font-semibold">
                  {result?.score ?? 0}
                  <span className="ml-1 text-sm font-normal">分</span>
                </p>
              </div>
              <div className="rounded-2xl bg-[var(--muted)] p-4">
                <p className="text-xs text-[var(--muted-foreground)]">判卷方式</p>
                <p className="mt-2 text-sm font-semibold">{result?.grading_source || '系统分析'}</p>
              </div>
              <div className="rounded-2xl bg-[var(--muted)] p-4">
                <p className="text-xs text-[var(--muted-foreground)]">待追踪知识点</p>
                <p className="mt-2 text-2xl font-semibold">{result?.followup_count ?? 0}</p>
              </div>
            </div>
            {result?.point_results?.length > 0 && (
              <section className="mt-6 text-left">
                <h2 className="font-semibold">知识点掌握情况</h2>
                <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">
                  结合历次作答估算。要达到已掌握，需至少独立答对两道不同的题，其中一道为提高或综合题，且掌握度达到 85%。
                </p>
                <ul className="mt-2 divide-y divide-[var(--border)]">
                  {result.point_results.map((point: { id: string; name: string; before?: number; status: string; mastery: number; independent_correct: number }) => (
                    <li key={point.id} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm">
                      <span>{point.name}</span>
                      <span className="text-right">{point.status === '待确认' ? '待确认 · 需要单独验证' : <>
                        {point.before != null && <>{point.before}% → </>}{point.mastery}% · {point.status}
                        <small className="block text-[var(--muted-foreground)]">近期独立答对 {point.independent_correct} 道不同的题</small>
                      </>}</span>
                    </li>
                  ))}
                </ul>
                <Link href="/student/knowledge" className="text-sm text-[var(--primary)]">查看知识地图和未测内容</Link>
              </section>
            )}
            {result?.summary && (
              <div className="mt-5 rounded-2xl border border-[var(--border)] p-4 text-left text-sm leading-6">
                <div className="flex items-center gap-2 font-medium">
                  <Sparkles size={16} className="text-[var(--primary)]" />
                  系统分析
                </div>
                <p className="mt-2 text-[var(--muted-foreground)]">{result.summary}</p>
              </div>
            )}
            {Array.isArray(result?.answers) && result.answers.length > 0 && (
              <div className="mt-5 text-left">
                <h2 className="text-base font-semibold">逐题判卷</h2>
                <div className="mt-3 grid gap-2">
                  {result.answers.map((item: any, index: number) => {
                    const question = questions.find(value => value.question_id === item.question_id)
                    return (
                      <div
                        key={item.question_id || index}
                        className="rounded-2xl border border-[var(--border)] p-4"
                      >
                        {question && (
                          <div className="mb-3 rounded-lg bg-[var(--muted)]/60 p-3 text-sm leading-6">
                            <p className="mb-1 text-xs text-[var(--muted-foreground)]">
                              {typeLabel[question.type] || question.type}
                            </p>
                            <MarkdownRenderer
                              content={question.stem}
                              variant="compact"
                              enableMath
                              enableCode
                              allowHtml
                            />
                            {item.answer && (
                              <p className="mt-2">
                                <span className="font-medium">你的答案：</span>
                                {item.answer}
                              </p>
                            )}
                          </div>
                        )}
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-sm font-medium">第 {index + 1} 题</span>
                          <span
                            className={cn(
                              'rounded-full px-2.5 py-1 text-xs',
                              item.verdict === 'correct'
                                ? 'bg-emerald-500/10 text-emerald-700'
                                : item.verdict === 'uncertain'
                                  ? 'bg-amber-500/10 text-amber-700'
                                  : 'bg-red-500/10 text-red-700'
                            )}
                          >
                            {item.verdict === 'correct'
                              ? '回答正确'
                              : item.verdict === 'uncertain'
                                ? '需要确认'
                                : '需要巩固'}{' '}
                            {item.verdict !== 'uncertain' && `· ${item.score ?? 0} 分`}
                          </span>
                        </div>
                        {item.feedback && (
                          <p className="mt-2 text-sm leading-6 text-[var(--muted-foreground)]">
                            {item.feedback}
                          </p>
                        )}
                        {item.likely_reason && (
                          <p className="mt-3 rounded-lg bg-amber-500/10 p-3 text-sm leading-6">
                            <span className="font-medium">可能的解题思路（AI 推测）</span>
                            <br />
                            {item.likely_reason}
                          </p>
                        )}
                        {item.misconception && (
                          <p className="mt-2 text-sm leading-6">
                            <span className="font-medium">需要澄清：</span>
                            {item.misconception}
                          </p>
                        )}
                        {item.correction_guidance && (
                          <p className="mt-2 rounded-lg bg-emerald-500/10 p-3 text-sm leading-6">
                            <span className="font-medium">试着这样修正</span>
                            <br />
                            {item.correction_guidance}
                          </p>
                        )}
                        {item.guiding_question && (
                          <p className="mt-2 text-sm leading-6">
                            <span className="font-medium">想一想：</span>
                            {item.guiding_question}
                          </p>
                        )}
                      </div>
                    )
                  })}
                </div>
              </div>
            )}
            <div className="mt-7 flex flex-wrap justify-center gap-3">
              <Link
                href="/student/followups"
                className="inline-flex h-10 items-center justify-center gap-2 rounded-xl border border-[var(--border)] px-5 text-sm"
              >
                <Search size={15} />
                查看追踪任务
              </Link>
              <Link
                href="/student"
                className="inline-flex h-10 items-center justify-center rounded-xl bg-[var(--primary)] px-5 text-sm text-[var(--primary-foreground)]"
              >
                查看学习计划
              </Link>
            </div>
          </section>
        ) : (
          <>
            <header className="mt-7 border-b border-[var(--border)] pb-6">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <p className="flex items-center gap-2 text-xs font-semibold tracking-[0.16em] text-[var(--primary)]">
                    <FileText size={15} />
                    教材诊断试卷
                  </p>
                  <h1 className="mt-2 text-2xl font-semibold sm:text-3xl">
                    {paperName || questions[0]?.material_name || '教材测评'}
                  </h1>
                  <p className="mt-2 max-w-2xl text-sm leading-6 text-[var(--muted-foreground)]">
                    {adaptive ? adaptive.reason : '题目来自你当前年级和所选教材。请按自己的真实理解作答，系统会结合不同难度、解题过程和判卷结果安排后续学习。'}
                  </p>
                </div>
                <div className="rounded-2xl bg-[var(--card)] px-4 py-3 text-right shadow-sm">
                  <p className="text-xs text-[var(--muted-foreground)]">完成进度</p>
                  <p className="mt-1 text-xl font-semibold">
                    {completed}
                    <span className="text-sm font-normal text-[var(--muted-foreground)]">
                      {' '}
                      / {total} 题
                    </span>
                  </p>
                </div>
              </div>
              <div className="mt-5 h-2 overflow-hidden rounded-full bg-[var(--muted)]">
                <div
                  className="h-full rounded-full bg-[var(--primary)] transition-all"
                  style={{ width: `${progress}%` }}
                />
              </div>
              <div className="mt-2 flex flex-wrap justify-between gap-2 text-xs text-[var(--muted-foreground)]">
                <span>{adaptive ? '提交后将自动保存并选下一题，已交答案无法修改。' : '可以直接作答，也可以下载试卷手写后上传图片或 PDF'}</span>
                <span>{progress}% 已完成</span>
              </div>
            </header>
            {message && (
              <p className="mt-5 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-800">
                {message}
              </p>
            )}
            {current ? (
              <section key={current.question_id} className={surface + ' paper-question mt-6 overflow-hidden'}>
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border)] bg-[var(--card)] px-5 py-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="grid h-9 w-9 place-items-center rounded-xl bg-[var(--primary)]/10 text-sm font-semibold text-[var(--primary)]">
                      {adaptive?.step ?? currentIndex + 1}
                    </span>
                    <span className="text-sm font-semibold">
                      {typeLabel[current.type] || current.type}
                    </span>
                    <span className="rounded-full bg-[var(--muted)] px-2.5 py-1 text-xs text-[var(--muted-foreground)]">
                      {difficultyLabel[current.difficulty || ''] || current.difficulty || '综合'}
                    </span>
                  </div>
                  <span className="text-xs text-[var(--muted-foreground)]">
                    {current.subject} · 第 {adaptive?.step ?? currentIndex + 1} / {total} 题
                  </span>
                </div>
                <div className="p-5 sm:p-8">
                  <div className="max-w-none text-sm leading-7">
                    <MarkdownRenderer content={current.stem} enableMath enableCode allowHtml />
                  </div>
                  {current.type === '填空' ? (
                    <div className="mt-7">
                      <label className="text-sm font-medium">点击横线填写答案</label>
                      <FillBlankAnswer
                        question={current}
                        answer={answers[current.question_id]}
                        inputRefs={inputRefs}
                        onFocus={index =>
                          setActiveEditor({ questionId: current.question_id, kind: 'blank', index })
                        }
                        onChange={(index, value) => setBlankAnswer(current, index, value)}
                      />
                      {mathToolbar(current.question_id)}
                      <HandwrittenUpload
                        questionId={current.question_id}
                        uploading={uploading}
                        uploaded={uploadedQuestionIds.has(current.question_id)}
                        onUpload={file => void uploadWork(file, current.question_id)}
                      />
                    </div>
                  ) : current.type === '简答' ? (
                    <div className="mt-7">
                      <label className="text-sm font-medium">写出你的解答过程和结论</label>
                      <textarea
                        ref={element => {
                          textareaRefs.current[current.question_id] = element
                        }}
                        value={answers[current.question_id] || ''}
                        onFocus={() =>
                          setActiveEditor({ questionId: current.question_id, kind: 'text' })
                        }
                        onChange={event => setAnswer(current, event.target.value)}
                        placeholder="可以分步骤书写，系统会分析你的思路和结论"
                        className="mt-2 min-h-36 w-full resize-y rounded-2xl border border-[var(--input)] bg-[var(--background)] p-4 text-sm leading-6 outline-none transition focus:border-[var(--primary)] focus:ring-4 focus:ring-[var(--primary)]/10"
                      />
                      {mathToolbar(current.question_id)}
                      <HandwrittenUpload
                        questionId={current.question_id}
                        uploading={uploading}
                        uploaded={uploadedQuestionIds.has(current.question_id)}
                        onUpload={file => void uploadWork(file, current.question_id)}
                      />
                    </div>
                  ) : (
                    <div className="mt-7 grid gap-3">
                      {answerOptions(current).map(option => {
                        const selected =
                          current.type === 'multiple_choice'
                            ? (answers[current.question_id] || '').split('|').includes(option)
                            : answers[current.question_id] === option
                        return (
                          <label
                            key={option}
                            className={cn(
                              'flex cursor-pointer items-start gap-3 rounded-2xl border p-4 text-sm transition',
                              selected
                                ? 'border-[var(--primary)] bg-[var(--primary)]/10'
                                : 'border-[var(--border)] hover:bg-[var(--muted)]'
                            )}
                          >
                            <input
                              type={current.type === 'multiple_choice' ? 'checkbox' : 'radio'}
                              name={current.question_id}
                              checked={selected}
                              onChange={() =>
                                current.type === 'multiple_choice'
                                  ? toggleMultiple(current, option)
                                  : setAnswer(current, option)
                              }
                              className="mt-1 h-4 w-4 accent-[var(--primary)]"
                            />
                            <span className="min-w-0 flex-1">
                              <OptionMarkdown value={option} />
                            </span>
                          </label>
                        )
                      })}
                    </div>
                  )}
                  {(paperUploaded || uploadedQuestionIds.has(current.question_id)) && (
                    <p className="mt-3 text-xs text-emerald-700">
                      已上传手写答案，提交试卷后会一起交给系统分析。
                    </p>
                  )}
                </div>
                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border)] bg-[var(--muted)]/40 px-5 py-4">
                  {!adaptive && <button
                    onClick={() => setCurrentIndex(index => Math.max(0, index - 1))}
                    disabled={currentIndex === 0}
                    className="inline-flex h-10 items-center gap-1 rounded-xl border border-[var(--border)] bg-[var(--card)] px-4 text-sm disabled:opacity-40"
                  >
                    <ChevronLeft size={16} />
                    上一题
                  </button>}
                  <span className="text-xs text-[var(--muted-foreground)]">
                    {isComplete(current) ? '本题已作答' : '本题待作答'}
                  </span>
                  {currentIndex < questions.length - 1 ? (
                    <button
                      onClick={() =>
                        setCurrentIndex(index => Math.min(questions.length - 1, index + 1))
                      }
                      className="inline-flex h-10 items-center gap-1 rounded-xl bg-[var(--primary)] px-4 text-sm text-[var(--primary-foreground)]"
                    >
                      下一题
                      <ChevronRight size={16} />
                    </button>
                  ) : (
                    <button
                      onClick={() => void submit()}
                      disabled={busy || Boolean(uploading)}
                      className="inline-flex h-10 items-center gap-2 rounded-xl bg-[var(--primary)] px-5 text-sm text-[var(--primary-foreground)] disabled:opacity-50"
                    >
                      {busy ? (
                        <LoaderCircle className="animate-spin" size={15} />
                      ) : (
                        <Send size={15} />
                      )}
                      {busy ? '正在判卷…' : adaptive ? (adaptive.step === total ? '提交并查看报告' : '提交本题并继续') : '提交整套试卷'}
                    </button>
                  )}
                </div>
              </section>
            ) : (
              <section className={surface + ' mt-8 p-8 text-center'}>
                <CircleHelp className="mx-auto text-amber-500" size={32} />
                <p className="mt-3 text-sm">当前还没有可用的测评题目，请联系校区管理员。</p>
              </section>
            )}
            {!adaptive && questions.length > 0 && (
              <div className="print-hide mt-5 flex flex-wrap items-center justify-center gap-3">
                <label className="inline-flex h-10 cursor-pointer items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--card)] px-4 text-sm hover:border-[var(--primary)] hover:text-[var(--primary)]">
                  <Upload size={15} />
                  {uploading === 'paper'
                    ? '正在上传...'
                    : paperUploaded
                      ? '整卷已上传'
                      : '上传整卷手写答案'}
                  <input
                    hidden
                    type="file"
                    accept="image/jpeg,image/png,image/webp,application/pdf"
                    disabled={Boolean(uploading)}
                    onChange={event => {
                      const file = event.target.files?.[0]
                      if (file) void uploadWork(file)
                      event.currentTarget.value = ''
                    }}
                  />
                </label>
                <span className="text-xs text-[var(--muted-foreground)]">
                  打印后手写，拍照或扫描成 PDF 上传
                </span>
              </div>
            )}
            {!adaptive && <div className="print-hide mt-5 flex flex-wrap items-center justify-center gap-2">
              {questions.map((question, index) => (
                <button
                  key={question.question_id}
                  aria-label={`第${index + 1}题`}
                  onClick={() => setCurrentIndex(index)}
                  className={cn(
                    'h-8 min-w-8 rounded-lg px-2 text-xs',
                    index === currentIndex
                      ? 'bg-[var(--primary)] text-[var(--primary-foreground)]'
                      : isComplete(question)
                        ? 'bg-emerald-500/15 text-emerald-700'
                        : 'bg-[var(--muted)] text-[var(--muted-foreground)]'
                  )}
                >
                  {index + 1}
                </button>
              ))}
            </div>}
          </>
        )}
        {!adaptive && !done && questions.length > 0 && (
          <PrintablePaper
            paperName={paperName || questions[0]?.material_name || '教材测评'}
            questions={questions}
          />
        )}
      </div>
    </main>
  )
}

function PrintablePaper({ paperName, questions }: { paperName: string; questions: Question[] }) {
  return (
    <section className="print-paper mx-auto max-w-4xl bg-white p-3 text-black">
      <header className="border-b-2 border-black pb-4 text-center">
        <h1 className="text-2xl font-bold">{paperName}</h1>
        <p className="mt-2 text-sm">
          姓名：________________　班级：____________　日期：____________
        </p>
        <p className="mt-2 text-xs">请认真作答，简答题写出主要步骤；完成后可拍照或扫描上传。</p>
      </header>
      <div className="mt-3 space-y-3">
        {questions.map((question, index) => (
          <article
            key={question.question_id}
            className={`border-b border-gray-300 pb-2 ${question.type === '简答' || question.type === 'written' || question.type === 'short_answer' ? 'print-long-answer' : ''}`}
          >
            <div className="flex items-start gap-2 text-base font-medium">
              <span>{index + 1}.</span>
              <div className="min-w-0 flex-1">
                {question.type === '填空' ? (
                  <div className="text-sm leading-8">
                    {blankParts(question.stem).parts.map((part, partIndex, parts) => (
                      <span key={`print-part-${partIndex}`}>
                        {part && (
                          <MarkdownRenderer
                            content={part}
                            className="inline"
                            enableMath
                            enableCode
                            allowHtml
                          />
                        )}
                        {partIndex < parts.length - 1 && (
                          <span className="mx-2 inline-block min-w-28 border-b border-black align-baseline">
                            &nbsp;
                          </span>
                        )}
                      </span>
                    ))}
                  </div>
                ) : (
                  <MarkdownRenderer content={question.stem} enableMath enableCode allowHtml />
                )}
              </div>
            </div>
            {question.type !== '填空' &&
              (answerOptions(question).length > 0 ? (
                <div className="print-choice-grid mt-2 grid gap-1 pl-5 text-sm">
                  {answerOptions(question).map((option, optionIndex) => (
                    <div key={`${question.question_id}-option-${optionIndex}`}>
                      <span className="mr-2">{String.fromCharCode(65 + optionIndex)}.</span>
                      <OptionMarkdown value={option} />
                    </div>
                  ))}
                </div>
              ) : (
                <div className="mt-2 min-h-20 rounded border border-gray-300 p-2 text-xs text-gray-500">
                  答题区：
                </div>
              ))}
          </article>
        ))}
      </div>
      <footer className="mt-8 text-center text-xs text-gray-500">试卷结束</footer>
    </section>
  )
}

function HandwrittenUpload({
  questionId,
  uploading,
  uploaded,
  onUpload,
}: {
  questionId: string
  uploading: string
  uploaded: boolean
  onUpload: (file: File) => void
}) {
  return (
    <div className="mt-3 flex flex-wrap items-center gap-3 print-hide">
      <label className="inline-flex h-9 cursor-pointer items-center gap-2 rounded-xl border border-[var(--border)] px-3 text-xs hover:border-[var(--primary)] hover:text-[var(--primary)]">
        <ImageIcon size={14} />
        {uploading === questionId
          ? '正在上传...'
          : uploaded
            ? '已上传手写解题'
            : '上传本题手写照片'}
        <input
          hidden
          type="file"
          accept="image/jpeg,image/png,image/webp"
          disabled={Boolean(uploading)}
          onChange={event => {
            const file = event.target.files?.[0]
            if (file) onUpload(file)
            event.currentTarget.value = ''
          }}
        />
      </label>
      <span className="text-xs text-[var(--muted-foreground)]">适用于不会电脑输入的解题过程</span>
    </div>
  )
}
