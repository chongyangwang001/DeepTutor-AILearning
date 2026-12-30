import { apiFetch, apiUrl } from '@/lib/api'

export type Json = Record<string, unknown>

function friendlyApiError(data: any, raw: string, status: number) {
  if (typeof data.detail === 'string') return data.detail
  if (typeof data.message === 'string') return data.message

  if (Array.isArray(data.detail)) {
    const item = data.detail.find((entry: any) => entry && typeof entry === 'object')
    if (item) {
      const location = Array.isArray(item.loc) ? item.loc.join('.') : ''
      const type = String(item.type || '')
      if (location.includes('password') && type === 'string_too_short') {
        return '密码至少需要 8 位'
      }
      if (location.includes('username')) {
        return '账号长度或格式不正确'
      }
      if (location.includes('display_name')) {
        return '姓名不能为空'
      }
      if (typeof item.msg === 'string') return item.msg
    }
  }

  return raw.trim() || `请求失败（HTTP ${status}）`
}

async function parse(res: Response) {
  const raw = await res.text()
  let data: any = {}
  try {
    data = raw ? JSON.parse(raw) : {}
  } catch {
    data = {}
  }
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}：${friendlyApiError(data, raw, res.status)}`)
  }
  return data
}

async function requestWithNetworkError(input: RequestInfo | URL, init?: RequestInit) {
  try {
    return await fetch(input, init)
  } catch {
    throw new Error('无法连接服务器，请确认后端正在运行且网络连接正常')
  }
}
export async function commercialAdmin(path: string, init?: RequestInit) {
  return parse(
    await apiFetch(apiUrl(`/api/v1/commercial/admin${path}`), {
      headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
      ...init,
    })
  )
}
export async function commercialAdminUpload(path: string, body: FormData) {
  const response = await requestWithNetworkError(apiUrl(`/api/v1/commercial/admin${path}`), { method: 'POST', credentials: 'include', body })
  return parse(response)
}
export async function commercialAdminAccounts() {
  return commercialAdmin('/organization-accounts')
}
export async function commercialAdminEnterOrganization(id: string) {
  return commercialAdmin(`/organizations/${encodeURIComponent(id)}/enter`, { method: 'POST' })
}
const TOKEN_KEY = 'deeptutor-campus-token'
export const campusToken = {
  get: () => (typeof window !== 'undefined' ? localStorage.getItem(TOKEN_KEY) : null),
  set: (v: string) => localStorage.setItem(TOKEN_KEY, v),
  clear: () => localStorage.removeItem(TOKEN_KEY),
}
export async function commercialClient(path: string, init?: RequestInit) {
  const token = campusToken.get()
  return parse(
    await fetch(apiUrl(`/api/v1/commercial/client${path}`), {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(init?.headers || {}),
      },
    })
  )
}
export async function campusLogin(payload: Json) {
  return parse(
    await fetch(apiUrl('/api/v1/commercial/client/login'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  )
}
const ORGANIZATION_TOKEN_KEY = 'deeptutor-organization-token'
export const organizationToken = {
  get: () => (typeof window !== 'undefined' ? localStorage.getItem(ORGANIZATION_TOKEN_KEY) : null),
  set: (v: string) => localStorage.setItem(ORGANIZATION_TOKEN_KEY, v),
  clear: () => localStorage.removeItem(ORGANIZATION_TOKEN_KEY),
}
export async function organizationLogin(payload: Json) {
  return parse(
    await fetch(apiUrl('/api/v1/commercial/organization/login'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  )
}
export async function organizationClient(path: string, init?: RequestInit) {
  const token = organizationToken.get()
  return parse(
    await fetch(apiUrl(`/api/v1/commercial/organization${path}`), {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(init?.headers || {}),
      },
    })
  )
}
export async function organizationEnterCampus(id: string) {
  return organizationClient(`/campuses/${encodeURIComponent(id)}/enter`, { method: 'POST' })
}

export async function studentLogin(payload: {
  username: string
  password: string
  campus_code?: string
}) {
  const response = await fetch(apiUrl('/api/v1/commercial/student/login'), {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  return parse(response)
}

export async function studentMe() {
  const response = await fetch(apiUrl('/api/v1/commercial/student/me'), {
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
  })
  return parse(response)
}

export async function studentMaterials() {
  return parse(await fetch(apiUrl('/api/v1/commercial/student/materials'), { credentials: 'include' }))
}

export async function selectStudentMaterial(materialId: string, learningStage: 'new' | 'partial' | 'unknown' = 'unknown') {
  return parse(await fetch(apiUrl(`/api/v1/commercial/student/materials/${encodeURIComponent(materialId)}/select`), { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ learning_stage: learningStage }) }))
}

export async function studentMaterialRequests() {
  return parse(await fetch(apiUrl('/api/v1/commercial/student/material-requests'), { credentials: 'include' }))
}

export async function createStudentMaterialRequest(payload: { name: string; subject?: string; note?: string }) {
  return parse(await fetch(apiUrl('/api/v1/commercial/student/material-requests'), { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }))
}

export async function studentLearningOverview() {
  return parse(await fetch(apiUrl('/api/v1/commercial/student/learning-overview'), { credentials: 'include' }))
}

export async function studentPapers() {
  return parse(await apiFetch(apiUrl('/api/v1/commercial/student/papers')))
}
export async function startStudentPaper(id: string, adaptive = false) {
  return parse(await apiFetch(apiUrl(`/api/v1/commercial/student/papers/${encodeURIComponent(id)}/${adaptive ? 'adaptive' : 'start'}`), { method: 'POST' }))
}

export async function startInitialStudentAssessment() {
  return parse(await fetch(apiUrl('/api/v1/commercial/student/assessments/initial/start'), { method: 'POST', credentials: 'include' }))
}

export async function studentAssessmentReport(id: string) {
  return parse(await apiFetch(apiUrl(`/api/v1/commercial/student/assessments/${encodeURIComponent(id)}/report`)))
}

export async function submitStudentAssessment(id: string, answers: Array<{ question_id: string; answer: string }>) {
  return parse(await fetch(apiUrl(`/api/v1/commercial/student/assessments/${encodeURIComponent(id)}/submit`), { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ answers }) }))
}

export async function uploadStudentAssessmentAttachment(assessmentId: string, file: File, questionId = '') {
  const body = new FormData()
  body.append('file', file)
  body.append('question_id', questionId)
  return parse(await fetch(apiUrl(`/api/v1/commercial/student/assessments/${encodeURIComponent(assessmentId)}/attachments`), { method: 'POST', credentials: 'include', body }))
}

export type DailyTask = {
  material_id: string
  knowledge_point_id: string
  task_id: string | null
  name: string
  subject: string
  material_name: string
  kind: 'practice' | 'review' | 'coverage'
  interval: number
  status: 'pending' | 'failed' | 'ready' | 'due' | 'completed'
}

export type StudentPlan = { date: string; next_date: string | null; tasks: DailyTask[] }

export async function studentDailyPlan(): Promise<StudentPlan> {
  return parse(await fetch(apiUrl('/api/v1/commercial/student/daily-plan'), { credentials: 'include', cache: 'no-store' }))
}

export async function startDailyTask(materialId: string, pointId: string): Promise<{ id: string }> {
  const path = `/api/v1/commercial/student/daily-plan/${encodeURIComponent(materialId)}/${encodeURIComponent(pointId)}/start`
  return parse(await apiFetch(apiUrl(path), { method: 'POST', credentials: 'include' }))
}

export type MicroLesson = {
  focus: string
  steps: string[]
  example: string
  options: string[]
  correct_index: number
  hint: string
  explanation: string
}

export async function studentMicroLesson(id: string): Promise<MicroLesson> {
  const path = `/api/v1/commercial/student/followups/${encodeURIComponent(id)}/lesson`
  return parse(await apiFetch(apiUrl(path), { method: 'POST' }))
}

export type StudentMistake = {
  question_id: string
  question_type: string
  material: string
  subject: string
  point: string
  stem: string
  options: string[]
  answer: string
  reference_answer: string
  explanation: string
  completed_at: string
  source: 'assessment' | 'followup'
  mistakes: number
  resolved: boolean
}

export async function studentMistakes(): Promise<StudentMistake[]> {
  return parse(await fetch(apiUrl('/api/v1/commercial/student/mistakes'), { credentials: 'include', cache: 'no-store' }))
}

export async function studentFollowups() {
  return parse(await fetch(apiUrl('/api/v1/commercial/student/followups'), { credentials: 'include' }))
}

export async function submitStudentFollowup(id: string, questionId: string, answer: string, viewedLesson = false) {
  return parse(await fetch(apiUrl(`/api/v1/commercial/student/followups/${encodeURIComponent(id)}/submit`), {
    method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ viewed_lesson: viewedLesson, answers: [{ question_id: questionId, answer }] }),
  }))
}

export async function uploadStudentFollowupAttachment(followupId: string, file: File, questionId = '') {
  const body = new FormData()
  body.append('file', file)
  body.append('question_id', questionId)
  return parse(await fetch(apiUrl(`/api/v1/commercial/student/followups/${encodeURIComponent(followupId)}/attachments`), {
    method: 'POST', credentials: 'include', body,
  }))
}

export async function commercialClientEnterStudent(id: string) {
  return commercialClient(`/students/${encodeURIComponent(id)}/enter`, { method: 'POST' })
}
