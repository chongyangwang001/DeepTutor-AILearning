'use client'

import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  FileUp,
  GitBranch,
  Loader2,
  Maximize2,
  Minus,
  Plus,
  RefreshCw,
  Save,
  Trash2,
  UploadCloud,
  X,
  XCircle,
} from 'lucide-react'
import { commercialAdmin, commercialAdminUpload } from '@/lib/commercial-api'
import { Badge, Button, Empty, Field, cn, control, surface } from './components'
import KnowledgeStarMap from './KnowledgeStarMap'
import MarkdownRenderer from '@/components/common/MarkdownRenderer'
import PaperTemplateEditor, { defaultTemplate, paperTotal, type PaperTemplate } from './PaperTemplateEditor'

type Row = Record<string, any>
type GraphNode = {
  id: string
  name: string
  description?: string
  status?: string
  match_type?: string
  confidence?: number
  x?: number
  y?: number
}
type GraphEdge = {
  id: string
  source: string
  target: string
  type: string
  confidence?: number
  status?: string
}
const GRADE_OPTIONS = [
  '一年级',
  '二年级',
  '三年级',
  '四年级',
  '五年级',
  '六年级',
  '初一',
  '初二',
  '初三',
  '高一',
  '高二',
  '高三',
]
const SUBJECT_OPTIONS = [
  '语文',
  '数学',
  '英语',
  '物理',
  '化学',
  '生物',
  '历史',
  '地理',
  '道德与法治',
  '科学',
  '信息技术',
]
const TERM_OPTIONS = ['上册', '下册']
const QUESTION_TYPE_LABELS: Record<string, string> = {
  choice: '选择题',
  判断: '判断题',
  填空: '填空题',
  简答: '简答题',
  multiple_choice: '多选题',
}
const DIFFICULTY_LABELS: Record<string, string> = { 基础: '基础', 提高: '提高', 综合: '综合' }

function questionTypeLabel(value: string) {
  return QUESTION_TYPE_LABELS[value] || value || '综合题'
}

function difficultyLabel(value: string) {
  return DIFFICULTY_LABELS[value] || value || '提高'
}
function SelectField({
  label,
  value,
  onChange,
  options,
  placeholder = '请选择',
}: {
  label: string
  value: string
  onChange: (value: string) => void
  options: string[]
  placeholder?: string
}) {
  return (
    <label className="grid gap-1.5 text-sm">
      <span className="font-medium">{label}</span>
      <select className={control} value={value} onChange={e => onChange(e.target.value)}>
        <option value="">{placeholder}</option>
        {options.map(option => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
        {value && !options.includes(value) && <option value={value}>{value}</option>}
      </select>
    </label>
  )
}

function statusLabel(status: string) {
  return (
    (
      {
        queued: '排队中',
        extracting: 'AI处理中',
        review: '待审核',
        published: '已发布',
        failed: '处理失败',
        archived: '已归档',
      } as Record<string, string>
    )[status] || status
  )
}
function statusTone(status: string): 'neutral' | 'success' | 'warning' | 'danger' {
  return status === 'published'
    ? 'success'
    : status === 'failed'
      ? 'danger'
      : status === 'review'
        ? 'warning'
        : 'neutral'
}
function edgeLabel(type: string) {
  return (
    (
      {
        prerequisite: '前置',
        progression: '递进',
        application: '应用',
        confusable: '易混淆',
      } as Record<string, string>
    )[type] || type
  )
}

export default function MaterialConsole({ notify }: { notify: (message: string) => void }) {
  const [rows, setRows] = useState<Row[]>([])
  const [selected, setSelected] = useState<Row>()
  const [busy, setBusy] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [uploadProgress, setUploadProgress] = useState(0)
  const [uploadMaterialId, setUploadMaterialId] = useState('')
  const [uploadStage, setUploadStage] = useState('')
  const [uploadDetail, setUploadDetail] = useState('')
  const [editingPoint, setEditingPoint] = useState<Row>()
  const [editingMaterial, setEditingMaterial] = useState(false)
  const [questionSets, setQuestionSets] = useState<Row[]>([])
  const [questionSetDetail, setQuestionSetDetail] = useState<Row>()
  const [questionFilter, setQuestionFilter] = useState('全部')
  const [questionJob, setQuestionJob] = useState<Row>()
  const [generatingQuestions, setGeneratingQuestions] = useState(false)
  const [paperTemplate, setPaperTemplate] = useState<PaperTemplate>(defaultTemplate)
  const [paperPresets, setPaperPresets] = useState<PaperTemplate[]>([])
  const [form, setForm] = useState({
    name: '',
    subject: '',
    grade: '',
    term: '',
    version: '',
    file: null as File | null,
  })
  const load = useCallback(async () => {
    setBusy(true)
    try {
      setRows(await commercialAdmin('/materials'))
    } catch (e) {
      notify(e instanceof Error ? e.message : '教材列表加载失败')
    } finally {
      setBusy(false)
    }
  }, [notify])
  useEffect(() => {
    void load()
  }, [load])
  async function upload(event: React.FormEvent) {
    event.preventDefault()
    if (!form.file) {
      notify('请选择教材文件')
      return
    }
    setUploading(true)
    setUploadMaterialId('')
    setUploadProgress(8)
    setUploadStage('正在上传教材文件...')
    setUploadDetail('正在将文件发送到后端，文件较大时可能需要一点时间。')
    let createdMaterialId = ''
    try {
      const body = new FormData()
      body.append('file', form.file)
      Object.entries(form).forEach(([key, value]) => {
        if (key !== 'file' && value) body.append(key, String(value))
      })
      const result = await commercialAdminUpload('/materials/upload', body)
      createdMaterialId = String(result?.id || '')
      setUploadMaterialId(createdMaterialId)
      setUploadProgress(35)
      setUploadStage('文件上传完成，AI 正在提取知识点...')
      setUploadDetail('文件已保存，后台正在分段分析教材内容。')
      notify(result?.message || '教材已上传，AI正在处理')
      setForm({ name: '', subject: '', grade: '', term: '', version: '', file: null })
      await load()
    } catch (e) {
      const message = e instanceof Error ? e.message : '教材上传失败'
      notify(`教材上传失败：${message}`)
      setUploadProgress(0)
      setUploadStage(`上传失败：${message}`)
      setUploadDetail('请查看启动终端中的后端日志；本次上传没有进入教材处理队列。')
      await load()
    } finally {
      setUploading(false)
      if (!createdMaterialId) {
        setUploadProgress(100)
        setUploadStage('请求已结束，请查看教材处理记录')
      }
    }
  }
  useEffect(() => {
    if (!uploadMaterialId) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      try {
        const latest = (await commercialAdmin('/materials')).find((item: Row) => String(item.id) === uploadMaterialId)
        if (!stopped && latest) {
          const status = String(latest.status || '')
          const graph = String(latest.graph_status || '')
          const job = latest.job_detail || {}
          if (job.stage === 'full_book_extraction') {
            const fallback = job.analysis_mode === 'chapter_fallback'
            setUploadProgress(job.processed_chunk_count ? 90 : 58)
            setUploadStage(job.processed_chunk_count ? '教材分析完成，正在保存知识图谱...' : fallback ? '整本请求超时，正在按章节继续分析...' : '正在完整阅读教材并整理知识体系...')
            setUploadDetail(fallback ? `已切换为按章分析：${job.processed_chunk_count || 0}/${job.chunk_count || 0} 章。` : `${job.page_count || 0} 页，${job.char_count || 0} 字符；正常路径只调用一次整本教材分析。`)
          } else if (job.stage === 'knowledge_extraction' && job.chunk_count) {
            const processed = Number(job.processed_chunk_count || 0)
            const total = Number(job.chunk_count || 0)
            const percent = total ? Math.min(90, 78 + Math.round((processed / total) * 12)) : 82
            setUploadProgress(percent)
            setUploadStage(`正在按章节整理知识点：${processed}/${total} 段`)
            setUploadDetail('模型正在合并重复知识点，并检查前置与递进关系。')
          } else if (status === 'extracting') {
            setUploadProgress(55)
            setUploadStage('正在提取教材知识点...')
            setUploadDetail('正在准备教材目录和页面内容。')
          }
          else if (graph === 'review' || status === 'review') { setUploadProgress(92); setUploadStage('知识图谱已生成，等待管理员审核'); setUploadDetail('教材内容已整理完成，请在查看/编辑中检查后审核发布。') }
          else if (status === 'failed' || graph === 'failed') { setUploadProgress(100); setUploadStage(`处理失败：${latest.job_error || latest.graph_report?.error || '请查看教材记录'}`); setUploadDetail('处理失败的教材仍会保留在列表中，可查看错误原因后重新处理。'); return }
          else if (status === 'published') { setUploadProgress(100); setUploadStage('教材处理完成'); setUploadDetail('教材已发布，学生端可以按年级、学科和上下册选择。'); return }
          setRows(current => current.map(item => String(item.id) === uploadMaterialId ? { ...item, ...latest } : item))
          if (!stopped) timer = setTimeout(poll, 2500)
        }
      } catch (error) {
        if (!stopped) {
          setUploadStage(error instanceof Error ? `状态查询失败：${error.message}` : '状态查询失败，请刷新页面')
          timer = setTimeout(poll, 4000)
        }
      }
    }
    void poll()
    return () => { stopped = true; clearTimeout(timer) }
  }, [uploadMaterialId])
  async function detail(row: Row) {
    try {
      if (!row.id) throw new Error('教材编号缺失，请刷新教材列表后重试')
      // The material editor must remain usable even when an older database has
      // no question-set history or the optional template endpoint is absent.
      const material = await commercialAdmin(`/materials/${row.id}`)
      const [sets, latestJob, blueprint] = await Promise.all([
        commercialAdmin(`/materials/${row.id}/question-sets`).catch(() => []),
        commercialAdmin(`/materials/${row.id}/question-set-jobs/latest`).catch(() => null),
        commercialAdmin(`/materials/${row.id}/paper-template`).catch(() => ({ template: defaultTemplate, presets: [] })),
      ])
      setSelected(material); setQuestionSets(sets || []); setQuestionJob(latestJob || undefined)
      setPaperTemplate(blueprint.template); setPaperPresets(blueprint.presets)
      setQuestionFilter('全部')
    } catch (e) {
      notify(e instanceof Error ? e.message : '读取教材详情失败')
    }
  }
  async function generateQuestionSet() {
    if (!selected) return
    setGeneratingQuestions(true)
    try {
      const started = await commercialAdmin(`/materials/${selected.id}/question-sets/generate`, { method: 'POST', body: JSON.stringify(paperTemplate) })
      if (!started?.job_id) throw new Error('试卷任务未能启动，请重试')
      setQuestionJob({ ...started, id: started.job_id })
      notify('试卷已开始生成，可以离开页面；完成的题目会自动保存。')
    } catch (e) { notify(e instanceof Error ? e.message : '生成失败') } finally { setGeneratingQuestions(false) }
  }
  async function saveTemplate() {
    if (!selected) return
    try { await commercialAdmin(`/materials/${selected.id}/paper-template`, { method: 'PUT', body: JSON.stringify(paperTemplate) }); notify('模板已保存，下次打开会自动使用') }
    catch (e) { notify(e instanceof Error ? e.message : '模板保存失败') }
  }
  async function resumePaper(jobId: string) {
    setGeneratingQuestions(true)
    try {
      const started = await commercialAdmin(`/question-set-jobs/${jobId}/resume`, { method: 'POST' })
      setQuestionJob({ ...started, id: started.job_id })
      notify('正在补齐缺题，已保存的题目会保留')
    } catch (e) { notify(e instanceof Error ? e.message : '继续生成失败') } finally { setGeneratingQuestions(false) }
  }
  useEffect(() => {
    if (!selected?.id || !questionJob?.id || questionJob.status !== 'running') return
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      try {
        const [latest, sets] = await Promise.all([
          commercialAdmin(`/question-set-jobs/${questionJob.id}`),
          commercialAdmin(`/materials/${selected.id}/question-sets`),
        ])
        if (stopped) return
        setQuestionJob(latest); setQuestionSets(sets || [])
        if (latest.status !== 'running') return
      } catch { /* Keep the last saved progress on temporary network failures. */ }
      if (!stopped) timer = setTimeout(poll, 2500)
    }
    void poll()
    return () => { stopped = true; clearTimeout(timer) }
  }, [questionJob?.id, questionJob?.status, selected?.id])

  const detailQuestions: Row[] = useMemo(() => questionSetDetail?.questions || [], [questionSetDetail?.questions])
  const visibleQuestions = useMemo(() => {
    if (questionFilter === '全部') return detailQuestions
    return detailQuestions.filter(question => questionTypeLabel(question.question_type) === questionFilter || difficultyLabel(question.difficulty) === questionFilter)
  }, [detailQuestions, questionFilter])
  const questionTypeSummary = useMemo(() => {
    const counts = new Map<string, number>()
    detailQuestions.forEach(question => {
      const label = questionTypeLabel(question.question_type)
      counts.set(label, (counts.get(label) || 0) + 1)
    })
    return Array.from(counts.entries())
  }, [detailQuestions])
  async function publishQuestionSet(id: string) {
    try { await commercialAdmin(`/question-sets/${id}/review`, { method: 'PUT', body: JSON.stringify({ status: 'published' }) }); setQuestionSets(current => current.map(item => item.id === id ? { ...item, status: 'published' } : item)); notify('首次测评题库已发布，学生可以开始使用') }
    catch (e) { notify(e instanceof Error ? e.message : '题库发布失败') }
  }
  async function showQuestionSet(id: string) {
    try { setQuestionSetDetail(await commercialAdmin(`/question-sets/${id}`)) } catch (e) { notify(e instanceof Error ? e.message : '题库读取失败') }
  }
  async function deleteQuestionSet(item: Row) {
    if (!window.confirm(`确定删除测评题库 V${item.version} 吗？已被学生使用的题库会从列表移除，但会保留不可见的历史测评记录。`)) return
    try {
      const result = await commercialAdmin(`/question-sets/${item.id}`, { method: 'DELETE' })
      setQuestionSets(current => current.filter(row => row.id !== item.id))
      notify(result.message || '题库已删除')
    } catch (e) { notify(e instanceof Error ? e.message : '题库删除失败') }
  }
  async function updateMaterial() {
    if (!selected) return
    try {
      const next = await commercialAdmin(`/materials/${selected.id}`, {
        method: 'PUT',
        body: JSON.stringify({
          name: selected.name,
          subject: selected.subject || '',
          grade: selected.grade || '',
          term: selected.term || '',
          version: selected.version || '',
        }),
      })
      setSelected((current: Row) => ({ ...current, ...next }))
      setEditingMaterial(false)
      await load()
      notify('教材信息已保存')
    } catch (e) {
      notify(e instanceof Error ? e.message : '教材信息保存失败')
    }
  }
  async function updatePoint() {
    if (!selected || !editingPoint) return
    try {
      const next = await commercialAdmin(
        `/materials/${selected.id}/knowledge-points/${editingPoint.id}`,
        {
          method: 'PUT',
          body: JSON.stringify({
            name: editingPoint.name,
            description: editingPoint.description || '',
            status: editingPoint.status || 'draft',
          }),
        }
      )
      setSelected((current: Row) => ({
        ...current,
        knowledge_points: (current.knowledge_points || []).map((point: Row) =>
          point.id === editingPoint.id ? { ...point, ...next } : point
        ),
        graph: {
          ...(current.graph || {}),
          nodes: (current.graph?.nodes || []).map((point: Row) =>
            point.id === editingPoint.id ? { ...point, ...next } : point
          ),
        },
      }))
      setEditingPoint(undefined)
      await load()
      notify('知识点内容已保存')
    } catch (e) {
      notify(e instanceof Error ? e.message : '知识点保存失败')
    }
  }
  async function deletePoint(point: Row) {
    if (!selected || !window.confirm(`确定从“${selected.name}”中删除知识点“${point.name}”吗？`))
      return
    try {
      await commercialAdmin(`/materials/${selected.id}/knowledge-points/${point.id}`, {
        method: 'DELETE',
      })
      const next = await commercialAdmin(`/materials/${selected.id}`)
      setSelected(next)
      notify('知识点已删除')
    } catch (e) {
      notify(e instanceof Error ? e.message : '知识点删除失败')
    }
  }
  async function deleteMaterial() {
    if (
      !selected ||
      !window.confirm(`确定删除教材“${selected.name}”吗？教材文件、AI提取结果和教材关联将被删除。`)
    )
      return
    try {
      await commercialAdmin(`/materials/${selected.id}`, { method: 'DELETE' })
      setSelected(undefined)
      await load()
      notify('教材已删除')
    } catch (e) {
      notify(e instanceof Error ? e.message : '教材删除失败')
    }
  }
  async function review(id: string, status: 'published' | 'archived') {
    try {
      await commercialAdmin(`/materials/${id}/review`, {
        method: 'PUT',
        body: JSON.stringify({ status }),
      })
      notify(status === 'published' ? '教材和知识图谱已发布' : '教材已归档')
      setSelected(undefined)
      await load()
    } catch (e) {
      notify(e instanceof Error ? e.message : '操作失败')
    }
  }
  return (
    <>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="mb-1 text-xs font-semibold uppercase tracking-[0.18em] text-[var(--primary)]">
            内容中心
          </p>
          <h2 className="text-2xl font-semibold tracking-tight">教材与知识图谱</h2>
          <p className="mt-1 text-sm text-[var(--muted-foreground)]">
            上传教材后由 AI 提取知识点，管理员可逐条修改、删除和审核发布。
          </p>
        </div>
        <Button variant="secondary" onClick={() => void load()} disabled={busy}>
          <RefreshCw size={15} className={busy ? 'animate-spin' : ''} />
          刷新
        </Button>
      </div>
      <section className={surface + ' p-5'}>
        <div className="flex items-start gap-3">
          <div className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-blue-500/10 text-blue-600">
            <UploadCloud size={21} />
          </div>
          <div>
            <h3 className="font-semibold">上传教材并开始 AI 梳理</h3>
            <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">
              请完整填写教材范围，AI 将据此提取知识点并建立教材知识图谱。
            </p>
          </div>
        </div>
        <form onSubmit={upload} className="mt-5 grid gap-4">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <Field
              label="教材名称"
              placeholder="例如：人教版数学"
              value={form.name}
              onChange={e => setForm({ ...form, name: e.target.value })}
              required
            />
            <SelectField
              label="年级"
              value={form.grade}
              onChange={grade => setForm({ ...form, grade })}
              options={GRADE_OPTIONS}
            />
            <SelectField
              label="科目"
              value={form.subject}
              onChange={subject => setForm({ ...form, subject })}
              options={SUBJECT_OPTIONS}
            />
            <SelectField
              label="册次"
              value={form.term}
              onChange={term => setForm({ ...form, term })}
              options={TERM_OPTIONS}
            />
            <Field
              label="出版社"
              placeholder="例如：人民教育出版社"
              value={form.version}
              onChange={e => setForm({ ...form, version: e.target.value })}
            />
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <label
              className={cn(
                control,
                'flex h-11 cursor-pointer items-center gap-2 border-dashed px-4 sm:w-auto sm:min-w-72'
              )}
            >
              <FileUp size={16} />
              <span className="truncate">{form.file ? form.file.name : '选择教材文件'}</span>
              <input
                type="file"
                className="hidden"
                accept=".pdf,.docx,.xlsx,.txt,.md,.csv,.json,.xml"
                onChange={e => setForm({ ...form, file: e.target.files?.[0] || null })}
              />
            </label>
            <Button type="submit" disabled={uploading}>
              {uploading ? (
                <Loader2 size={16} className="animate-spin" />
              ) : (
                <UploadCloud size={16} />
              )}
              上传并开始处理
            </Button>
          </div>
          {(uploading || uploadMaterialId || uploadStage) && (
            <div className="rounded-xl border border-[var(--border)] bg-[var(--muted)]/40 p-4" role="status" aria-live="polite">
              <div className="flex items-center justify-between gap-3 text-sm">
                <span className="font-medium">{uploadStage || '正在准备...'}</span>
                <span className="tabular-nums text-xs text-[var(--muted-foreground)]">{uploadProgress}%</span>
              </div>
              <div className="mt-3 h-2 overflow-hidden rounded-full bg-[var(--border)]"><div className="h-full rounded-full bg-[var(--primary)] transition-all duration-500" style={{ width: `${uploadProgress}%` }} /></div>
              <p className="mt-2 text-xs text-[var(--muted-foreground)]">请保持页面打开，处理完成前不要重复上传。</p>
              {uploadDetail && <p className="mt-1 text-xs text-[var(--muted-foreground)]">{uploadDetail}</p>}
            </div>
          )}
        </form>
      </section>
      <section className={surface + ' mt-5 overflow-hidden'}>
        <div className="border-b border-[var(--border)] p-5">
          <h3 className="font-semibold">教材处理记录</h3>
          <p className="mt-1 text-xs text-[var(--muted-foreground)]">
            打开详情可以编辑知识点、查看星图并审核发布。
          </p>
        </div>
        {rows.length ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[950px] text-left text-sm">
              <thead>
                <tr className="border-b border-[var(--border)] text-xs text-[var(--muted-foreground)]">
                  <th className="px-5 py-3">教材</th>
                  <th className="px-5 py-3">识别范围</th>
                  <th className="px-5 py-3">知识点</th>
                  <th className="px-5 py-3">图谱</th>
                  <th className="px-5 py-3">状态</th>
                  <th className="px-5 py-3">操作</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(row => (
                  <tr key={row.id} className="border-t border-[var(--border)]">
                    <td className="px-5 py-4">
                      <b className="block">{row.name}</b>
                      <span className="text-xs text-[var(--muted-foreground)]">{row.filename}</span>
                    </td>
                    <td className="px-5 py-4 text-xs text-[var(--muted-foreground)]">
                      {[row.subject, row.grade, row.term, row.version]
                        .filter(Boolean)
                        .join(' · ') || '未填写'}
                    </td>
                    <td className="px-5 py-4">
                      <span>{row.extracted_count || 0}</span>
                      <span className="ml-2 text-xs text-[var(--muted-foreground)]">
                        匹配 {row.matched_count || 0} / 新增 {row.created_count || 0}
                      </span>
                      {row.graph_report?.chunk_count && (
                        <span className="mt-1 block text-xs text-[var(--muted-foreground)]">
                          已分析 {row.graph_report.processed_chunk_count || 0}/{row.graph_report.chunk_count} 个内容片段
                          {typeof row.graph_report.coverage_percent === 'number' && ` · 覆盖率 ${row.graph_report.coverage_percent}%`}
                          {row.graph_report.page_count ? ` · ${row.graph_report.page_count} 页` : ''}
                          {row.graph_report.empty_page_count ? ` · 空白页 ${row.graph_report.empty_page_count}` : ''}
                        </span>
                      )}
                      {row.job_detail?.stage === 'visual_extraction' && (
                        <span className="mt-1 block text-xs text-blue-700">
                          正在逐页识别图片：{row.job_detail.processed_page_count || 0}/{row.job_detail.page_count || 0} 页
                        </span>
                      )}
                      {row.job_detail?.stage === 'full_book_extraction' && (
                        <span className="mt-1 block text-xs text-blue-700">
                          正在完整分析整本教材（{row.job_detail.page_count || 0} 页）
                        </span>
                      )}
                      {row.job_detail?.stage === 'knowledge_extraction' && row.job_detail.chunk_count && (
                        <span className="mt-1 block text-xs text-blue-700">
                          正在整理核心知识点：{row.job_detail.processed_chunk_count || 0}/{row.job_detail.chunk_count} 段
                        </span>
                      )}
                      {row.graph_report?.partial && (
                        <span className="mt-1 block text-xs leading-5 text-amber-700">
                          部分片段未完成解析，请重新处理后再审核
                        </span>
                      )}
                      {!!row.graph_report?.failed_chunks?.length && (
                        <span className="mt-1 block text-xs text-amber-700">
                          未完成片段：{row.graph_report.failed_chunks.slice(0, 8).map((item: { index?: number }) => item.index).join('、')}
                          {row.graph_report.failed_chunks.length > 8 ? '…' : ''}
                        </span>
                      )}
                    </td>
                    <td className="px-5 py-4">
                      {row.graph_status === 'failed' ? (
                        <Badge tone="danger">检查失败</Badge>
                      ) : row.graph_status === 'published' ? (
                        <Badge tone="success">已发布</Badge>
                      ) : (
                        <Badge tone="warning">待检查/审核</Badge>
                      )}
                    </td>
                    <td className="px-5 py-4">
                      <Badge tone={statusTone(row.status)}>{statusLabel(row.status)}</Badge>
                      {(row.job_error || row.graph_report?.error) && (
                        <p className="mt-2 max-w-xs text-xs leading-5 text-red-600">{row.job_error || row.graph_report.error}</p>
                      )}
                    </td>
                    <td className="px-5 py-4">
                      <div className="flex flex-wrap gap-2">
                        <Button
                          variant="secondary"
                          className="h-9 px-3"
                          onClick={() => void detail(row)}
                        >
                          <BookOpen size={14} />
                          查看/编辑
                        </Button>
                        {row.status === 'review' && (
                          <Button
                            className="h-9 px-3"
                            onClick={() => void review(row.id, 'published')}
                          >
                            <CheckCircle2 size={14} />
                            审核发布
                          </Button>
                        )}
                        {(row.status === 'failed' || row.graph_status === 'failed' || row.graph_report?.partial) && (
                          <Button
                            variant="secondary"
                            className="h-9 px-3"
                            onClick={async () => {
                              try {
                                const result = await commercialAdmin(`/materials/${encodeURIComponent(String(row.id))}/retry`, { method: 'POST' })
                                if (!result?.ok) throw new Error(result?.message || '重新处理接口未成功')
                                notify('教材已重新加入处理队列')
                                await load()
                              } catch (e) {
                                notify(e instanceof Error ? e.message : '重新处理失败')
                              }
                            }}
                          >
                            <RefreshCw size={14} />
                            重新处理
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-6">
            <Empty
              title="还没有教材"
              description="上传第一份教材后，系统会自动提取知识点并创建知识图谱。"
            />
          </div>
        )}
      </section>
      {selected && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-[var(--overlay)] p-0 sm:items-center sm:p-4"
          onClick={() => setSelected(undefined)}
        >
          <div
            className="max-h-[96dvh] w-full max-w-7xl overflow-y-auto rounded-t-3xl bg-[var(--card)] p-4 shadow-2xl sm:rounded-2xl sm:p-6"
            onClick={event => event.stopPropagation()}
          >
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-xl font-semibold">{selected.name}</h2>
                  <Badge tone={statusTone(selected.status)}>{statusLabel(selected.status)}</Badge>
                </div>
                <p className="mt-1 text-sm text-[var(--muted-foreground)]">
                  AI提取结果、知识点内容和知识图谱可在此审核管理。
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button variant="secondary" onClick={() => setEditingMaterial(value => !value)}>
                  <Save size={15} />
                  编辑教材信息
                </Button>
                <Button variant="danger" onClick={() => void deleteMaterial()}>
                  <Trash2 size={15} />
                  删除教材
                </Button>
                <button
                  onClick={() => setSelected(undefined)}
                  className="rounded-xl p-2 hover:bg-[var(--muted)]"
                  aria-label="关闭"
                >
                  <X size={19} />
                </button>
              </div>
            </div>
            {editingMaterial && (
              <div className={surface + ' mt-5 grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-5'}>
                <Field
                  label="教材名称"
                  value={selected.name || ''}
                  onChange={e => setSelected({ ...selected, name: e.target.value })}
                />
                <SelectField
                  label="科目"
                  value={selected.subject || ''}
                  onChange={subject => setSelected({ ...selected, subject })}
                  options={SUBJECT_OPTIONS}
                />
                <SelectField
                  label="年级"
                  value={selected.grade || ''}
                  onChange={grade => setSelected({ ...selected, grade })}
                  options={GRADE_OPTIONS}
                />
                <SelectField
                  label="册次"
                  value={selected.term || ''}
                  onChange={term => setSelected({ ...selected, term })}
                  options={TERM_OPTIONS}
                />
                <Field
                  label="出版社"
                  value={selected.version || ''}
                  onChange={e => setSelected({ ...selected, version: e.target.value })}
                />
                <div className="flex items-end">
                  <Button onClick={() => void updateMaterial()}>
                    <Save size={15} />
                    保存教材信息
                  </Button>
                </div>
              </div>
            )}
            <section className={surface + ' mt-5 p-4'}>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div><h3 className="font-semibold">教材试卷中心</h3><p className="mt-1 text-xs text-[var(--muted-foreground)]">为本教材生成一套可复用题目，审核发布后所有选择该教材的学生共用。</p></div>
                <Button onClick={() => void generateQuestionSet()} disabled={generatingQuestions || questionJob?.status === 'running' || selected.status !== 'published' || !paperTemplate.name.trim() || paperTotal(paperTemplate) < 1 || paperTotal(paperTemplate) > 36}><Loader2 size={15} className={generatingQuestions ? 'animate-spin' : ''} />{generatingQuestions ? '正在生成...' : '按模板生成试卷'}</Button>
              </div>
              <PaperTemplateEditor value={paperTemplate} presets={paperPresets} points={selected.knowledge_points || []} onChange={setPaperTemplate} onSave={() => void saveTemplate()} disabled={generatingQuestions || questionJob?.status === 'running'} />
              {questionJob?.status === 'running' && (
                <div className="mt-4 rounded-2xl border border-blue-200 bg-blue-50/70 p-4 text-sm text-blue-900">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-medium">{questionJob.message || '正在生成题目，请稍候...'}</span>
                    <span className="font-semibold">{questionJob.progress || 0}%</span>
                  </div>
                  <div className="mt-2 h-2 overflow-hidden rounded-full bg-blue-100">
                    <div className="h-full rounded-full bg-blue-600 transition-all" style={{ width: `${Math.min(100, Math.max(0, Number(questionJob.progress) || 0))}%` }} />
                  </div>
                  <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-xs text-blue-800">
                    <span>已生成 {questionJob.generated_questions || 0} 道</span>
                    <span>目标 {questionJob.total_templates || paperTotal(paperTemplate)} 道 · 复用 {questionJob.reused_questions || 0} 道</span><span>模型调用 {questionJob.model_calls || 0} 次 · 已用 {questionJob.elapsed_seconds || 0} 秒</span>
                    <span>系统会自动保留有效题目</span>
                  </div>
                </div>
              )}
              {questionJob?.status === 'failed' && (
                <div className="mt-4 rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-900">
                  <p className="font-medium">本次生成未完成，已保存题目会保留</p>
                  <p className="mt-1 text-xs leading-5 text-red-800">{questionJob.error || '请查看生成原因后重试。'}</p>
                  <p className="mt-2 text-xs text-red-700">已生成的历史题库不会受到影响；处理超时或输出不完整时，可以直接继续补齐。</p>
                </div>
              )}
              {questionJob?.status === 'completed' && (
                <div className={cn('mt-4 rounded-2xl border p-4 text-sm', questionJob.complete_coverage === false ? 'border-amber-200 bg-amber-50 text-amber-900' : 'border-emerald-200 bg-emerald-50 text-emerald-900')}>
                  <p className="font-medium">{questionJob.complete_paper === false ? '部分题目已保存，请补齐后发布' : '试卷草稿已生成，可以开始审核'}</p>
                  <p className="mt-1 text-xs leading-5">共生成 {questionJob.generated_questions || 0} 道题，覆盖 {questionJob.covered_point_count || 0}/{questionJob.point_count || 0} 个知识点。请打开“查看题目”检查答案和解析后再发布。</p>
                  {questionJob.complete_coverage === false && <p className="mt-1 text-xs">本卷未覆盖全部知识点；未考查的知识点不会自动标记为已掌握。</p>}
                </div>
              )}
              {selected.status !== 'published' && <p className="mt-3 text-xs text-amber-700">请先发布教材和知识点，再生成首次测评题库。</p>}
              {Array.isArray(questionJob?.errors) && questionJob.errors.length > 0 && <p className="mt-3 text-xs leading-5 text-amber-700">{questionJob.errors.join('；')}</p>}
              {questionSets.length > 0 && <div className="mt-4 grid gap-3">{questionSets.map(item => {
                const running = item.generation_status === 'running'
                const stale = running && Date.now() - Date.parse(item.job_updated_at) > 9 * 60 * 1000
                const incomplete = item.target_count && item.question_count < item.target_count
                return <div key={item.id} className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[var(--border)] p-4"><div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-2"><b className="text-sm">{item.name}</b><Badge tone={item.status === 'published' ? 'success' : 'warning'}>{item.status === 'published' ? '学生可用' : running ? '生成中' : incomplete ? '待补齐' : '待审核'}</Badge></div><p className="mt-1 text-xs text-[var(--muted-foreground)]">{item.question_count}{item.target_count ? ` / ${item.target_count}` : ''} 道题 · 覆盖 {item.coverage_count || 0} 个知识点</p></div><div className="flex flex-wrap gap-2"><Button variant="secondary" className="h-9 px-3" onClick={() => void showQuestionSet(item.id)}><BookOpen size={14} />预览试卷</Button>{item.status !== 'published' && <>{item.resumable && (incomplete || stale) && (!running || stale) && <Button variant="secondary" disabled={generatingQuestions} onClick={() => void resumePaper(item.job_id)}>继续补齐</Button>}<Button className="h-9 px-3" disabled={running || Boolean(incomplete) || !item.question_count} onClick={() => void publishQuestionSet(item.id)}><CheckCircle2 size={14} />审核发布</Button></>}<Button variant="danger" className="h-9 px-3" disabled={running} onClick={() => void deleteQuestionSet(item)}><Trash2 size={14} />删除</Button></div></div>
              })}</div>}
              {questionSets.length === 0 && <p className="mt-4 text-xs text-[var(--muted-foreground)]">尚未生成题库。</p>}
            </section>
            <div className="mt-5 grid gap-5 xl:grid-cols-[minmax(0,1.5fr)_minmax(300px,.75fr)]">
              <section className={surface + ' min-w-0 overflow-hidden'}>
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border)] p-4">
                  <div>
                    <h3 className="font-semibold">知识图谱星图</h3>
                    <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                      可拖动节点、放大缩小，左下角提供全局预览。
                    </p>
                  </div>
                  <div className="flex items-center gap-2 text-xs text-[var(--muted-foreground)]">
                    <GitBranch size={15} />
                    {(selected.graph?.nodes || selected.knowledge_points || []).length} 节点 ·{' '}
                    {(selected.graph?.edges || selected.relations || []).length} 关系
                  </div>
                </div>
                <KnowledgeStarMap
                  mode="admin"
                  nodes={selected.graph?.nodes || selected.knowledge_points || []}
                  edges={selected.graph?.edges || selected.relations || []}
                />
              </section>
              <section className={surface + ' min-w-0 overflow-hidden'}>
                <div className="border-b border-[var(--border)] p-4">
                  <h3 className="font-semibold">提取知识点</h3>
                  <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                    可修改名称、讲解内容，也可以从本教材删除。
                  </p>
                </div>
                {(selected.knowledge_points || []).length ? (
                  <div className="max-h-[610px] overflow-y-auto">
                    {selected.knowledge_points.map((point: Row, index: number) => (
                      <div
                        key={point.id}
                        className="border-b border-[var(--border)] p-4 last:border-0"
                      >
                        <div className="flex items-start gap-2">
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-medium">
                                {index + 1}. {point.name}
                              </span>
                              <Badge tone={point.match_type === 'new' ? 'warning' : 'success'}>
                                {point.match_type === 'new' ? '本次新增' : '复用已有'}
                              </Badge>
                            </div>
                            <p className="mt-2 line-clamp-3 text-xs leading-5 text-[var(--muted-foreground)]">
                              {point.description || '暂无知识点说明'}
                            </p>
                          </div>
                          <div className="flex shrink-0 gap-1">
                            <button
                              onClick={() => setEditingPoint({ ...point })}
                              className="rounded-lg p-2 text-[var(--primary)] hover:bg-[var(--muted)]"
                              title="编辑"
                            >
                              <Save size={15} />
                            </button>
                            <button
                              onClick={() => void deletePoint(point)}
                              className="rounded-lg p-2 text-red-500 hover:bg-red-500/10"
                              title="删除"
                            >
                              <Trash2 size={15} />
                            </button>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="p-5">
                    <Empty title="暂无知识点" description="AI处理完成后，提取结果会显示在这里。" />
                  </div>
                )}
              </section>
            </div>
            {selected.status === 'review' && (
              <div className="mt-5 flex flex-wrap justify-end gap-2">
                <Button variant="secondary" onClick={() => void review(selected.id, 'archived')}>
                  <XCircle size={15} />
                  归档
                </Button>
                <Button onClick={() => void review(selected.id, 'published')}>
                  <CheckCircle2 size={15} />
                  确认并发布
                </Button>
              </div>
            )}
          </div>
        </div>
      )}
      {editingPoint && (
        <div
          className="fixed inset-0 z-[60] flex items-end justify-center bg-[var(--overlay)] p-0 sm:items-center sm:p-4"
          onClick={() => setEditingPoint(undefined)}
        >
          <div
            className="w-full max-w-xl rounded-t-3xl bg-[var(--card)] p-5 shadow-2xl sm:rounded-2xl sm:p-6"
            onClick={event => event.stopPropagation()}
          >
            <div className="flex items-start justify-between">
              <div>
                <h2 className="text-lg font-semibold">编辑知识点</h2>
                <p className="mt-1 text-sm text-[var(--muted-foreground)]">
                  修改后会同步更新教材映射和星图节点。
                </p>
              </div>
              <button
                onClick={() => setEditingPoint(undefined)}
                className="rounded-lg p-2 hover:bg-[var(--muted)]"
              >
                <X size={18} />
              </button>
            </div>
            <div className="mt-5 grid gap-4">
              <Field
                label="知识点名称"
                value={editingPoint.name || ''}
                onChange={e => setEditingPoint({ ...editingPoint, name: e.target.value })}
              />
              <label className="grid gap-1.5 text-sm">
                <span className="font-medium">知识点内容 / 讲解说明</span>
                <textarea
                  className={cn(control, 'h-36 py-3')}
                  value={editingPoint.description || ''}
                  onChange={e => setEditingPoint({ ...editingPoint, description: e.target.value })}
                />
              </label>
              <div className="flex justify-end gap-2">
                <Button variant="secondary" onClick={() => setEditingPoint(undefined)}>
                  取消
                </Button>
                <Button onClick={() => void updatePoint()}>
                  <Check size={15} />
                  保存修改
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}
      {questionSetDetail && (
        <div className="fixed inset-0 z-[70] flex items-end justify-center bg-[var(--overlay)] p-0 sm:items-center sm:p-4" onClick={() => setQuestionSetDetail(undefined)}>
          <div className="max-h-[94dvh] w-full max-w-4xl overflow-y-auto rounded-t-3xl bg-[var(--card)] p-5 shadow-2xl sm:rounded-2xl sm:p-6" onClick={event => event.stopPropagation()}>
            <div className="flex items-start justify-between gap-3"><div><h2 className="text-lg font-semibold">首次测评题库 · V{questionSetDetail.version}</h2><p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">共 {detailQuestions.length} 题。题库用于判断知识点掌握程度，正式发布前建议抽查答案、解析和题目难度。</p></div><button onClick={() => setQuestionSetDetail(undefined)} className="rounded-lg p-2 hover:bg-[var(--muted)]" title="关闭"><X size={18} /></button></div>
            <div className="mt-5 grid gap-3 sm:grid-cols-3">
              <div className="rounded-2xl bg-[var(--muted)] p-4"><p className="text-xs text-[var(--muted-foreground)]">题目总数</p><p className="mt-2 text-2xl font-semibold">{detailQuestions.length}</p></div>
              <div className="rounded-2xl bg-[var(--muted)] p-4"><p className="text-xs text-[var(--muted-foreground)]">覆盖知识点</p><p className="mt-2 text-2xl font-semibold">{new Set(detailQuestions.flatMap(item => item.knowledge_point_ids || [item.knowledge_point_id])).size}</p></div>
              <div className="rounded-2xl bg-[var(--muted)] p-4"><p className="text-xs text-[var(--muted-foreground)]">题型搭配</p><p className="mt-2 text-sm font-semibold leading-6">{questionTypeSummary.map(([label, count]) => `${label} ${count}`).join(' · ') || '暂无'}</p></div>
            </div>
            <div className="mt-5 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[var(--border)] p-3"><div className="flex flex-wrap gap-2">{['全部', ...questionTypeSummary.map(([label]) => label), '基础', '提高', '综合'].map(filter => <button key={filter} onClick={() => setQuestionFilter(filter)} className={cn('rounded-full px-3 py-1.5 text-xs transition', questionFilter === filter ? 'bg-[var(--primary)] text-[var(--primary-foreground)]' : 'bg-[var(--muted)] text-[var(--muted-foreground)] hover:opacity-80')}>{filter}</button>)}</div><span className="text-xs text-[var(--muted-foreground)]">当前显示 {visibleQuestions.length} 题</span></div>
            <div className="mt-4 grid gap-4">{visibleQuestions.map((question: Row) => { const index = detailQuestions.findIndex(item => item.id === question.id); return <article key={question.id} className="rounded-2xl border border-[var(--border)] p-4 sm:p-5"><div className="flex flex-wrap items-center gap-2"><span className="text-xs font-semibold text-[var(--primary)]">第 {index + 1} 题</span><Badge tone="info">{questionTypeLabel(question.question_type)}</Badge><Badge tone={question.difficulty === '综合' ? 'warning' : 'neutral'}>{difficultyLabel(question.difficulty)}</Badge><span className="text-xs text-[var(--muted-foreground)]">考查：{question.knowledge_point_name}</span></div><div className="mt-3 text-sm leading-7"><MarkdownRenderer content={question.stem} enableMath allowHtml /></div>{question.options?.length > 0 && <div className="mt-3 grid gap-2 sm:grid-cols-2">{question.options.map((option: string, optionIndex: number) => <div key={`${question.id}-${optionIndex}`} className="rounded-xl bg-[var(--muted)] px-3 py-2 text-sm leading-6"><MarkdownRenderer content={option} variant="compact" enableMath allowHtml /></div>)}</div>}<details className="mt-4 rounded-xl border border-[var(--border)] bg-[var(--background)] p-3"><summary className="cursor-pointer text-xs font-medium text-[var(--primary)]">展开答案与解析</summary><div className="mt-3 grid gap-2 text-sm leading-6"><p><span className="font-medium text-emerald-700">参考答案：</span></p><MarkdownRenderer content={question.answer} variant="compact" enableMath allowHtml /><p className="text-[var(--muted-foreground)]"><span className="font-medium text-[var(--foreground)]">解析：</span></p><MarkdownRenderer content={question.explanation || '暂无解析，建议补充后再发布。'} variant="compact" enableMath allowHtml /></div></details></article> })}</div>
          </div>
        </div>
      )}
    </>
  )
}
