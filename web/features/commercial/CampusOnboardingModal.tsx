'use client'

import { useState } from 'react'
import { organizationClient } from '@/lib/commercial-api'
import { Button, Field, Modal } from './components'

interface Props {
  campus?: { id: string; name: string }
  close: () => void
  done: () => Promise<void>
}

export default function CampusOnboardingModal({ campus, close, done }: Props) {
  const [form, setForm] = useState({
    name: '', code: '', device_limit: '1', username: '', display_name: '', password: '',
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    const administrator = {
      username: form.username.trim(),
      display_name: form.display_name.trim(),
      password: form.password,
    }
    try {
      await organizationClient(
        campus ? `/campuses/${encodeURIComponent(campus.id)}/admin-account` : '/campuses',
        {
          method: 'POST',
          body: JSON.stringify(campus ? administrator : {
            name: form.name.trim(),
            code: form.code.trim(),
            device_limit: Number(form.device_limit),
            administrator,
          }),
        },
      )
      await done()
    } catch (error) {
      setError(error instanceof Error ? error.message : '创建失败，请重试')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal
      title={campus ? `为 ${campus.name} 创建管理员` : '新增校区'}
      description={campus
        ? '设置首个校区管理员后，即可进入校区管理。'
        : '创建校区并设置首个管理员，完成后即可进入校区创建员工和学生账号。'}
      onClose={() => { if (!busy) close() }}
    >
      <form onSubmit={submit} className="grid gap-4">
        {!campus && <>
          <Field label="校区名称" value={form.name} required maxLength={120}
            onChange={event => setForm({ ...form, name: event.target.value })} />
          <Field label="校区编码" value={form.code} required minLength={2} maxLength={40}
            pattern="[A-Za-z0-9_-]+" hint="使用字母、数字、下划线或横线，例如 CAMPUS_01。"
            onChange={event => setForm({ ...form, code: event.target.value })} />
          <Field label="校区设备上限" type="number" min={1} max={10000} step={1} required
            value={form.device_limit} hint="所有校区的设备上限合计不能超过机构设备总上限。"
            onChange={event => setForm({ ...form, device_limit: event.target.value })} />
        </>}
        <div className="border-t border-[var(--border)] pt-3">
          <h3 className="font-medium">校区管理员账号</h3>
          <p className="mt-1 text-xs text-[var(--muted-foreground)]">使用这个账号登录校区管理中心，管理员可继续添加老师和教务。</p>
        </div>
        <Field label="管理员姓名" value={form.display_name} required maxLength={80}
          onChange={event => setForm({ ...form, display_name: event.target.value })} />
        <Field label="管理员登录账号" value={form.username} required minLength={3} maxLength={64}
          autoComplete="off" hint="至少 3 位，不能与已有校区员工账号重复。"
          onChange={event => setForm({ ...form, username: event.target.value })} />
        <Field label="管理员初始密码" type="password" value={form.password} required minLength={8}
          maxLength={72} autoComplete="new-password" hint="至少 8 位字符。"
          onChange={event => setForm({ ...form, password: event.target.value })} />
        {error && <p role="alert" className="rounded-xl bg-red-500/10 p-3 text-sm text-red-600">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={close} disabled={busy}>取消</Button>
          <Button type="submit" disabled={busy}>
            {busy ? '正在创建...' : campus ? '创建校区管理员' : '创建校区和管理员'}
          </Button>
        </div>
      </form>
    </Modal>
  )
}
