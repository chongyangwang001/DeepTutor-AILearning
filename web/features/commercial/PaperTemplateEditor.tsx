'use client'

import { Button, cn, control } from './components'

export type PaperTemplate = {
  name: string
  choice: number
  concept: number
  fill_in_blank: number
  short_answer: number
  difficulty: 'balanced' | 'basic' | 'advanced'
  knowledge_point_ids: string[]
  reuse_existing: boolean
}
export const defaultTemplate: PaperTemplate = { name: '标准测评', choice: 8, concept: 2, fill_in_blank: 6, short_answer: 4, difficulty: 'balanced', knowledge_point_ids: [], reuse_existing: true }
export const paperTotal = (value: PaperTemplate) => value.choice + value.concept + value.fill_in_blank + value.short_answer
const kinds = [['choice', '选择题'], ['concept', '判断题'], ['fill_in_blank', '填空题'], ['short_answer', '解答题']] as const

export default function PaperTemplateEditor({ value, presets, points, onChange, onSave, disabled }: {
  value: PaperTemplate; presets: PaperTemplate[]; points: { id: string; name: string; status: string }[]
  onChange: (value: PaperTemplate) => void; onSave: () => void; disabled: boolean
}) {
  const total = paperTotal(value)
  const available = points.filter(point => point.status === 'published')
  return <fieldset disabled={disabled} className="mt-5 min-w-0 rounded-2xl border border-[var(--border)] bg-[var(--background)] p-4 disabled:opacity-60">
    <legend className="px-2 text-sm font-semibold">试卷模板</legend>
    <div className="grid gap-2 sm:grid-cols-3">{presets.map(preset => <button type="button" key={preset.name} onClick={() => onChange({ ...preset, knowledge_point_ids: value.knowledge_point_ids, reuse_existing: value.reuse_existing })} className={cn('rounded-xl border p-3 text-left transition hover:border-[var(--primary)]', value.name === preset.name ? 'border-[var(--primary)] bg-[var(--primary)]/5' : 'border-[var(--border)]')}><b className="text-sm">{preset.name}</b><span className="mt-1 block text-xs text-[var(--muted-foreground)]">{paperTotal(preset)} 道 · 四类题型</span></button>)}</div>
    <div className="mt-4 grid gap-3 sm:grid-cols-2"><label className="grid gap-1.5 text-sm">试卷名称<input className={control} value={value.name} maxLength={80} onChange={e => onChange({ ...value, name: e.target.value })} /></label><label className="grid gap-1.5 text-sm">难度搭配<select className={control} value={value.difficulty} onChange={e => onChange({ ...value, difficulty: e.target.value as PaperTemplate['difficulty'] })}><option value="balanced">基础 / 提高 / 综合搭配</option><option value="basic">基础巩固</option><option value="advanced">综合挑战</option></select></label></div>
    <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">{kinds.map(([key, label]) => <label key={key} className="grid gap-1.5 text-sm">{label}<input type="number" min={0} max={36} step={1} className={control} value={value[key]} onChange={e => onChange({ ...value, [key]: Math.max(0, Math.min(36, Math.floor(Number(e.target.value) || 0))) })} /></label>)}</div>
    <details className="mt-4 rounded-xl border border-[var(--border)] p-3"><summary className="cursor-pointer text-sm">知识点范围 · {value.knowledge_point_ids.length ? `已选 ${value.knowledge_point_ids.length} 个` : '整本教材'}</summary><p className="mt-2 text-xs leading-5 text-[var(--muted-foreground)]">不勾选表示整本教材；题量较少时均匀抽样，未考查的知识点仍保留为未测评。</p><button type="button" className="mt-2 text-xs text-[var(--primary)]" onClick={() => onChange({ ...value, knowledge_point_ids: [] })}>恢复整本教材</button><div className="mt-3 grid max-h-48 gap-2 overflow-y-auto sm:grid-cols-2">{available.map(point => <label key={point.id} className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={value.knowledge_point_ids.includes(point.id)} onChange={e => onChange({ ...value, knowledge_point_ids: e.target.checked ? [...value.knowledge_point_ids, point.id] : value.knowledge_point_ids.filter(id => id !== point.id) })} /><span>{point.name}</span></label>)}</div></details>
    <label className="mt-4 flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={value.reuse_existing} onChange={e => onChange({ ...value, reuse_existing: e.target.checked })} /><span>优先复用已发布题目<small className="mt-1 block text-xs leading-5 text-[var(--muted-foreground)]">按知识点、题型和难度匹配，只生成缺少的题目。取消勾选可生成全新试卷。</small></span></label>
    <div className="mt-4 flex flex-wrap items-center justify-between gap-3"><p className={cn('text-sm', total < 1 || total > 36 ? 'text-red-600' : 'text-[var(--muted-foreground)]')}>合计 {total} 道题 · 每套支持 1–36 道</p><Button variant="secondary" onClick={onSave} disabled={!value.name.trim() || total < 1 || total > 36}>保存模板</Button></div>
  </fieldset>
}
