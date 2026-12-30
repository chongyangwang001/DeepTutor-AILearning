'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { ArrowLeft, BookOpen, ChevronDown, LoaderCircle, RotateCcw, Search } from 'lucide-react'
import MarkdownRenderer from '@/components/common/MarkdownRenderer'
import { studentMistakes, type StudentMistake } from '@/lib/commercial-api'

function Retry({ item }: { item: StudentMistake }) {
  const [draft, setDraft] = useState('')
  const [choices, setChoices] = useState<string[]>([])
  const [show, setShow] = useState(false)
  const multiple = item.question_type === 'multiple_choice'
  const options = item.options.length ? item.options : item.question_type === '判断' ? ['正确', '错误'] : []
  return <div className="space-y-4 pb-5 text-sm leading-6">
    <MarkdownRenderer content={item.stem} enableMath />
    {options.length ? <fieldset className="grid gap-2" disabled={show}>
      <legend className="sr-only">重新选择答案</legend>
      {options.map((option, index) => <label key={index} className="flex min-h-11 items-center gap-3 rounded-lg border border-slate-200 px-3 py-2 has-[:checked]:border-indigo-500 has-[:checked]:bg-indigo-50">
        <input type={multiple ? 'checkbox' : 'radio'} name={item.question_id} checked={choices.includes(option)}
          onChange={() => setChoices(current => !multiple ? [option] : current.includes(option) ? current.filter(v => v !== option) : [...current, option])} />
        <MarkdownRenderer content={option} enableMath variant="compact" />
      </label>)}
    </fieldset> : <textarea aria-label="重做答案" placeholder="写下这次的答案或思路" value={draft} disabled={show}
      onChange={event => setDraft(event.target.value)} className="min-h-24 w-full rounded-lg border border-slate-300 bg-white p-3" />}
    {show && <div className="space-y-3 border-l-2 border-emerald-500 pl-4" aria-live="polite">
      <p className="whitespace-pre-wrap text-slate-600">上次错答：{item.answer || '无文字答案'}</p>
      {item.reference_answer && <div><b className="text-emerald-800">参考答案</b><MarkdownRenderer content={item.reference_answer} enableMath /></div>}
      {item.explanation && <div><b>解题思路</b><MarkdownRenderer content={item.explanation} enableMath /></div>}
      {!item.reference_answer && !item.explanation && <p>暂无解析，请向老师核对。</p>}
    </div>}
    <div className="flex flex-wrap items-center gap-3">
      {show ? <button className="inline-flex min-h-11 items-center gap-2 text-indigo-700" onClick={() => {
        setChoices([]); setDraft(''); setShow(false)
      }}><RotateCcw size={16} />再做一次</button> : <button onClick={() => setShow(true)} className="min-h-11 rounded-lg bg-indigo-600 px-4 font-medium text-white hover:bg-indigo-700">查看答案与解析</button>}
      <span className="text-xs text-slate-500">自主练习 · 不计入掌握度</span>
    </div>
  </div>
}

export default function MistakesPage() {
  const [items, setItems] = useState<StudentMistake[]>()
  const [error, setError] = useState('')
  const [resolved, setResolved] = useState(false)
  const [subject, setSubject] = useState('')
  const [query, setQuery] = useState('')
  const [opened, setOpened] = useState('')
  const [limit, setLimit] = useState(10)
  useEffect(() => {
    let active = true
    studentMistakes().then(data => {
      if (active) setItems(data)
    }).catch(err => {
      if (active) setError(err instanceof Error ? err.message : '错题加载失败')
    })
    return () => { active = false }
  }, [])

  function resetList() {
    setOpened('')
    setLimit(10)
  }
  const subjects = Array.from(new Set(items?.map(item => item.subject).filter(Boolean)))
  const term = query.trim().toLowerCase()
  const matched = (items ?? []).filter(item => (!subject || subject === item.subject) &&
    [item.point, item.stem, item.material].some(text => text.toLowerCase().includes(term)))
  const visible = matched.filter(item => item.resolved === resolved)

  return <main className="h-dvh overflow-y-auto bg-white text-slate-900">
    <div className="mx-auto max-w-3xl px-4 pb-16 pt-5 sm:px-7">
      <Link href="/student" className="inline-flex min-h-11 items-center gap-2 text-sm text-slate-600"><ArrowLeft size={16} />返回今日学习</Link>
      <h1 className="my-5 flex items-center gap-3 text-2xl font-bold"><BookOpen className="text-indigo-600" />我的错题本</h1>
      {error ? <div role="alert">{error} <button className="text-indigo-700" onClick={() => location.reload()}>重新加载</button></div>
        : !items ? <LoaderCircle className="animate-spin" aria-label="正在加载" /> : <>
          <div className="flex gap-2">
            <label className="flex min-w-0 flex-1 items-center gap-2 rounded-lg border border-slate-300 px-3 focus-within:border-indigo-600">
              <Search size={17} className="shrink-0 text-slate-500" />
              <input type="search" aria-label="搜索错题" placeholder="搜索知识点、题干或教材" className="h-11 min-w-0 flex-1 text-sm outline-none" value={query} onChange={e => { setQuery(e.target.value); resetList() }} />
            </label>
            <select aria-label="学科" className="max-w-[35%] rounded-lg border border-slate-300 bg-white px-2 text-sm" value={subject} onChange={e => { setSubject(e.target.value); resetList() }}>
              <option value="">全部学科</option>
              {subjects.map(value => <option key={value}>{value}</option>)}
            </select>
          </div>
          <div className="mt-4 flex gap-6 border-b border-slate-200 text-sm">
            {[false, true].map(value => <button key={String(value)} aria-pressed={resolved === value} onClick={() => { setResolved(value); resetList() }}
              className={`min-h-11 border-b-2 ${resolved === value ? 'border-indigo-600 font-semibold text-indigo-700' : 'border-transparent text-slate-600'}`}>
              {value ? '已答对' : '待巩固'} {matched.filter(item => item.resolved === value).length}
            </button>)}
          </div>
          {!visible.length && <div className="py-14 text-center text-sm text-slate-600">
            {term || subject ? <><p>没有符合条件的错题</p><button className="mt-3 text-indigo-700" onClick={() => { setQuery(''); setSubject(''); resetList() }}>清空筛选</button></>
              : <><p>{resolved ? '暂无后续答对的错题' : '目前没有可重做的错题'}</p><Link className="mt-3 inline-block text-indigo-700" href="/student/followups">去追踪练习</Link></>}
          </div>}
          {visible.slice(0, limit).map(item => {
            const expanded = opened === item.question_id
            return <article key={item.question_id} className="break-words border-b border-slate-200">
              <button aria-expanded={expanded} className="flex w-full items-center gap-3 py-5 text-left" onClick={() => setOpened(expanded ? '' : item.question_id)}>
                <span className="min-w-0 flex-1">
                  <span className="block text-xs text-slate-500">{item.material} · {item.source === 'assessment' ? '测评' : '追踪练习'} · {new Date(item.completed_at).toLocaleDateString('zh-CN', { timeZone: 'Asia/Shanghai' })}</span>
                  <strong className="mt-1 block">{item.point}</strong>
                  {!expanded && <span className="mt-1 block truncate text-sm text-slate-600">{item.stem}</span>}
                </span>
                <span className="shrink-0 text-xs text-slate-600">错过 {item.mistakes} 次</span>
                <ChevronDown size={17} className={expanded ? 'rotate-180' : ''} />
              </button>
              {expanded && <Retry item={item} />}
            </article>
          })}
          {visible.length > limit && <button onClick={() => setLimit(limit + 10)} className="mt-4 min-h-11 w-full text-sm text-indigo-700">加载更多</button>}
        </>}
    </div>
  </main>
}
