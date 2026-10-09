'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { ArrowLeft, BookOpen, CheckCircle2, Clock3, Send, Sparkles } from 'lucide-react'
import { createStudentMaterialRequest, selectStudentMaterial, studentMaterialRequests, studentMaterials } from '@/lib/commercial-api'
import { Button, Field, surface } from '@/features/commercial/components'

type Material = { id: string; name: string; subject: string; grade: string; term: string; version: string; selected: number; learning_stage: 'new' | 'partial' | 'unknown' }
type Request = { id: string; name: string; subject: string; grade: string; status: string }

const stageLabel = { new: '从未系统学过', partial: '学过一部分', unknown: '还不确定' } as const
const stageDescription = {
  new: '系统会先检查基础和前置知识，再安排当前教材测评。',
  partial: '系统会重点检查当前教材知识点，再追查薄弱的前置内容。',
  unknown: '选择最接近的情况，系统会根据答题结果继续判断。',
} as const
const status: Record<string, string> = { pending: '审核中', approved: '已通过', rejected: '未通过' }

export default function StudentMaterialsPage() {
  const [materials, setMaterials] = useState<Material[]>([])
  const [requests, setRequests] = useState<Request[]>([])
  const [stage, setStage] = useState<'new' | 'partial' | 'unknown'>('unknown')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [subjectFilter, setSubjectFilter] = useState('全部')
  const [form, setForm] = useState({ name: '', subject: '', note: '' })

  async function load() {
    try {
      const [available, applied] = await Promise.all([studentMaterials(), studentMaterialRequests()])
      setMaterials(available)
      setRequests(applied)
      const current = available.find((item: Material) => Boolean(item.selected))
      if (current && current.learning_stage !== 'unknown') setStage(current.learning_stage)
    } catch (error) { setNotice(error instanceof Error ? error.message : '教材加载失败') }
  }
  useEffect(() => { void load() }, [])

  async function select(material: Material) {
    setBusy(true); setNotice('')
    try {
      const result = await selectStudentMaterial(material.id, stage)
      setNotice(result?.message || `已选择《${material.name}》`)
      await load()
    }
    catch (error) { setNotice(error instanceof Error ? error.message : '教材选择失败') }
    finally { setBusy(false) }
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault(); if (!form.name.trim()) return
    setBusy(true)
    try { await createStudentMaterialRequest(form); setForm({ name: '', subject: '', note: '' }); setNotice('教材申请已提交，等待管理员审核'); await load() }
    catch (error) { setNotice(error instanceof Error ? error.message : '提交失败') }
    finally { setBusy(false) }
  }

  return <main className="min-h-dvh overflow-y-auto bg-[var(--background)] p-4 text-[var(--foreground)] sm:p-8"><div className="mx-auto max-w-5xl">
    <Link href="/student" className="inline-flex items-center gap-2 text-sm text-[var(--muted-foreground)]"><ArrowLeft size={16} />返回学生主页</Link>
    <header className="mt-6"><p className="flex items-center gap-2 text-xs font-semibold tracking-[0.15em] text-[var(--primary)]"><BookOpen size={15} />学生资料</p><h1 className="mt-2 text-3xl font-semibold">学科教材设置</h1><p className="mt-2 max-w-2xl text-sm leading-6 text-[var(--muted-foreground)]">学校通常会固定使用一个出版社版本。请在每个学科中确定教材版本，系统会自动关联当前年级的上下册，日常学习时直接从学科进入。</p></header>
    {notice && <p role="status" className="mt-5 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 text-sm">{notice}</p>}
    <section className={surface + ' mt-6 p-5 sm:p-7'}><div className="flex items-start gap-3"><span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-[var(--primary)]/10 text-[var(--primary)]"><Sparkles size={18} /></span><div><h2 className="font-semibold">你对这本教材的学习情况</h2><p className="mt-1 text-sm text-[var(--muted-foreground)]">不用担心选错，系统还会根据试卷和后续答题继续判断。</p></div></div><div className="mt-5 grid gap-3 md:grid-cols-3">{(['new', 'partial', 'unknown'] as const).map(value => <button key={value} type="button" onClick={() => setStage(value)} className={`min-h-24 rounded-2xl border p-4 text-left transition ${stage === value ? 'border-[var(--primary)] bg-[var(--primary)]/10' : 'border-[var(--border)] hover:bg-[var(--muted)]'}`}><span className="flex items-center justify-between gap-2 text-sm font-semibold">{stageLabel[value]}{stage === value && <CheckCircle2 size={17} className="text-[var(--primary)]" />}</span><span className="mt-2 block text-xs leading-5 text-[var(--muted-foreground)]">{stageDescription[value]}</span></button>)}</div></section>
    <section className="mt-6"><div className="mb-4 flex items-end justify-between gap-3"><div><h2 className="text-xl font-semibold">当前年级学科教材</h2><p className="mt-1 text-sm text-[var(--muted-foreground)]">先点学科，再确定该学科使用的出版社版本。</p></div><span className="text-xs text-[var(--muted-foreground)]">{materials.length} 册</span></div>{materials.length ? <><div className="mb-4 flex gap-2 overflow-x-auto pb-1">{['全部', ...Array.from(new Set(materials.map(item => item.subject || '综合学习')))].map(subject => <button key={subject} type="button" onClick={() => setSubjectFilter(subject)} className={`shrink-0 rounded-xl px-4 py-2 text-sm ${subjectFilter === subject ? 'bg-[var(--primary)] text-[var(--primary-foreground)]' : 'bg-[var(--muted)] text-[var(--muted-foreground)]'}`}>{subject}</button>)}</div><div className="grid gap-4 md:grid-cols-2">{materials.filter(material => subjectFilter === '全部' || (material.subject || '综合学习') === subjectFilter).map(material => <article key={material.id} className={`${surface} p-5 sm:p-6`}><div className="flex items-start justify-between gap-3"><div className="min-w-0"><p className="text-xs text-[var(--primary)]">{material.subject || '综合学习'} · {material.grade}</p><h3 className="mt-2 break-words text-lg font-semibold">{material.name}</h3><p className="mt-1 text-xs text-[var(--muted-foreground)]">{[material.term, material.version].filter(Boolean).join(' · ') || '教材信息'}</p></div>{material.selected ? <span className="shrink-0 rounded-full bg-emerald-500/10 px-3 py-1 text-xs text-emerald-700">当前版本</span> : null}</div><div className="mt-5 flex flex-wrap items-center justify-between gap-3"><span className="text-xs text-[var(--muted-foreground)]">{material.selected && material.learning_stage !== 'unknown' ? `已记录：${stageLabel[material.learning_stage]}` : '选择后会自动关联同版本上下册'}</span><div className="flex flex-wrap gap-2">{material.selected && <Link href="/student/papers" className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-[var(--border)] px-3 py-2 text-sm hover:border-[var(--primary)] hover:text-[var(--primary)]">查看测评</Link>}<Button onClick={() => void select(material)} disabled={busy}>{material.selected ? '修改学习情况' : '确定此版本'}</Button></div></div></article>)}</div></> : <section className={surface + ' p-8 text-center'}><BookOpen size={34} className="mx-auto text-[var(--muted-foreground)]" /><p className="mt-3 text-sm text-[var(--muted-foreground)]">当前年级暂无已发布教材，请提交教材申请。</p></section>}</section>
    <section className={surface + ' mt-6 p-5 sm:p-7'}><h2 className="text-lg font-semibold">没有找到需要的教材？</h2><p className="mt-1 text-sm text-[var(--muted-foreground)]">提交教材名称后，由平台管理员审核上传。</p><form onSubmit={submit} className="mt-5 grid gap-3 sm:grid-cols-2"><Field label="教材名称" value={form.name} onChange={event => setForm({ ...form, name: event.target.value })} required /><Field label="科目（可选）" value={form.subject} onChange={event => setForm({ ...form, subject: event.target.value })} /><Field label="备注（可选）" className="sm:col-span-2" value={form.note} onChange={event => setForm({ ...form, note: event.target.value })} /><Button type="submit" disabled={busy}><Send size={15} />提交教材申请</Button></form>{requests.length > 0 && <div className="mt-6 border-t border-[var(--border)] pt-5"><h3 className="font-medium">申请记录</h3><div className="mt-3 grid gap-2">{requests.map(item => <div key={item.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-[var(--muted)] px-4 py-3 text-sm"><span><b>{item.name}</b><small className="ml-2 text-[var(--muted-foreground)]">{item.grade}</small></span><span className="inline-flex items-center gap-1 text-xs text-[var(--muted-foreground)]"><Clock3 size={13} />{status[item.status] || item.status}</span></div>)}</div></div>}</section>
  </div></main>
}
