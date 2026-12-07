'use client'
import { useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import { Building2, LogIn, LogOut, Plus, RefreshCw, WalletCards } from 'lucide-react'
import CampusOnboardingModal from '@/features/commercial/CampusOnboardingModal'
import {
  campusToken,
  organizationClient,
  organizationEnterCampus,
  organizationLogin,
  organizationToken,
} from '@/lib/commercial-api'
import {
  Badge,
  Button,
  Field,
  Metric,
  cn,
  control,
  surface,
} from '@/features/commercial/components'

type Row = Record<string, any>
function Login({ onLogin }: { onLogin: () => void }) {
  const [v, setV] = useState({ username: '', password: '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const r = await organizationLogin(v)
      organizationToken.set(r.token)
      onLogin()
    } catch (e) {
      setError(e instanceof Error ? e.message : '登录失败')
    } finally {
      setBusy(false)
    }
  }
  return (
    <main className="flex min-h-screen items-center justify-center bg-[var(--background)] p-4">
      <form onSubmit={submit} className={cn(surface, 'w-full max-w-md p-6 sm:p-8')}>
        <div className="grid h-12 w-12 place-items-center rounded-2xl bg-[var(--primary)] text-[var(--primary-foreground)]">
          <Building2 size={23} />
        </div>
        <p className="mt-6 text-xs font-semibold tracking-[.18em] text-[var(--primary)]">
          机构管理中心
        </p>
        <h1 className="mt-2 text-2xl font-semibold">登录机构账号</h1>
        <p className="mt-2 text-sm text-[var(--muted-foreground)]">
          管理校区、点数分配和设备额度。
        </p>
        <div className="mt-7 grid gap-4">
          <Field
            label="机构账号"
            value={v.username}
            onChange={e => setV({ ...v, username: e.target.value })}
            required
          />
          <Field
            label="密码"
            type="password"
            value={v.password}
            onChange={e => setV({ ...v, password: e.target.value })}
            required
          />
          {error && <p className="rounded-xl bg-red-500/10 p-3 text-sm text-red-600">{error}</p>}
          <Button type="submit" disabled={busy}>
            <LogIn size={16} />
            {busy ? '正在登录...' : '进入机构管理'}
          </Button>
        </div>
      </form>
    </main>
  )
}

export default function OrganizationPage() {
  const router = useRouter()
  const [logged, setLogged] = useState(false)
  const [data, setData] = useState<Row>()
  const [ledger, setLedger] = useState<Row[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [editing, setEditing] = useState<Row>()
  const [creatingCampus, setCreatingCampus] = useState(false)
  const [adminCampus, setAdminCampus] = useState<{ id: string; name: string }>()
  useEffect(() => {
    setLogged(Boolean(organizationToken.get()))
  }, [])
  async function load() {
    setBusy(true)
    setError('')
    try {
      const [d, l] = await Promise.all([
        organizationClient('/dashboard'),
        organizationClient('/ledger'),
      ])
      setData(d)
      setLedger(l)
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载失败')
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    if (logged) void load()
  }, [logged])
  if (!logged) return <Login onLogin={() => setLogged(true)} />
  const org = data?.organization || {}
  const camps = data?.campuses || []
  return (
    <main className="min-h-screen bg-[var(--background)] text-[var(--foreground)]">
      <header className="sticky top-0 z-20 border-b border-[var(--border)] bg-[var(--background)]/90 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-7xl items-center gap-3 px-4 sm:px-6 lg:px-8">
          <div className="grid h-9 w-9 place-items-center rounded-xl bg-[var(--primary)] text-[var(--primary-foreground)]">
            <Building2 size={18} />
          </div>
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold">{org.name || '机构管理中心'}</p>
            <p className="truncate text-xs text-[var(--muted-foreground)]">机构客户管理</p>
          </div>
          <div className="ml-auto flex gap-2">
            <Button variant="secondary" onClick={() => void load()} disabled={busy}>
              <RefreshCw size={15} className={busy ? 'animate-spin' : ''} />
              <span className="hidden sm:inline">刷新</span>
            </Button>
            <Button
              variant="ghost"
              onClick={() => {
                organizationToken.clear()
                setLogged(false)
              }}
            >
              <LogOut size={15} />
              <span className="hidden sm:inline">退出</span>
            </Button>
          </div>
        </div>
      </header>
      <div className="mx-auto max-w-7xl p-4 pb-16 sm:p-6 lg:p-8">
        {error && (
          <div className="mb-5 rounded-xl bg-red-500/10 p-3 text-sm text-red-600">{error}</div>
        )}
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Metric
            label="机构可用点数"
            value={Number(org.balance || 0) - Number(org.frozen || 0)}
            detail={`冻结 ${Number(org.frozen || 0).toLocaleString()} 点`}
            icon={WalletCards}
            tone="positive"
          />
          <Metric
            label="校区数量"
            value={camps.length}
            detail="可在下方管理额度"
            icon={Building2}
          />
          <Metric
            label="AI 调用次数"
            value={Number(data?.usage?.requests || 0)}
            detail={`累计消耗 ${Number(data?.usage?.points || 0).toLocaleString()} 点`}
            icon={RefreshCw}
          />
          <Metric
            label="机构状态"
            value={org.status === 'active' ? '正常' : '已暂停'}
            detail="由平台运营中心控制"
            icon={Building2}
          />
        </div>
        <section className={cn(surface, 'mt-6 overflow-hidden')}>
          <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--border)] p-5">
            <div>
              <h2 className="text-lg font-semibold">校区管理</h2>
              <p className="mt-1 text-sm text-[var(--muted-foreground)]">
                创建校区和管理员，为每个校区分配点数、设备数和余额预警线。
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Badge tone="info">机构余额统一管理</Badge>
              <Button onClick={() => setCreatingCampus(true)} disabled={!data || org.status !== 'active'}>
                <Plus size={16} />新增校区
              </Button>
            </div>
          </div>
          {camps.length ? (
            <div className="overflow-auto">
              <table className="w-full min-w-[900px] text-left text-sm">
                <thead className="bg-[var(--muted)]/60 text-xs text-[var(--muted-foreground)]">
                  <tr>
                    {['校区', '状态', '管理员', '点数额度', '设备额度', '已绑定设备', '操作'].map(x => (
                      <th key={x} className="px-5 py-3 font-medium">
                        {x}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {camps.map((row: Row) => (
                    <tr key={row.id} className="border-t border-[var(--border)]">
                      <td className="px-5 py-4">
                        <p className="font-medium">{row.name}</p>
                        <p className="text-xs text-[var(--muted-foreground)]">{row.code}</p>
                      </td>
                      <td className="px-5 py-4">
                        <Badge tone={row.status === 'active' ? 'success' : 'danger'}>
                          {row.status === 'active' ? '正常' : '已停用'}
                        </Badge>
                      </td>
                      <td className="px-5 py-4">
                        <Badge tone={row.has_admin ? 'success' : 'warning'}>
                          {row.has_admin ? '已设置' : '待创建'}
                        </Badge>
                      </td>
                      <td className="px-5 py-4">
                        {Number(row.allocated_points || 0).toLocaleString()} 点
                      </td>
                      <td className="px-5 py-4">
                        {Number(row.allocated_devices || 0).toLocaleString()} 台
                      </td>
                      <td className="px-5 py-4">{row.device_used || 0} 台</td>
                      <td className="px-5 py-4">
                        <Button
                          variant="secondary"
                          className="mr-2 h-8 px-3 text-xs"
                          disabled={row.status !== 'active'}
                          onClick={async () => {
                            if (!row.has_admin) {
                              setAdminCampus({ id: String(row.id), name: String(row.name) })
                              return
                            }
                            try {
                              const result = await organizationEnterCampus(String(row.id))
                              campusToken.set(result.token)
                              router.push('/campus-admin')
                            } catch (e) {
                              setError(e instanceof Error ? e.message : '进入校区失败')
                            }
                          }}
                        >
                          {row.has_admin ? '进入校区' : '创建管理员'}
                        </Button>
                        <Button
                          variant="secondary"
                          className="h-8 px-3 text-xs"
                          onClick={() => setEditing({ ...row })}
                        >
                          调整额度
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="p-8 text-center text-sm text-[var(--muted-foreground)]">
              <p>还没有校区，先新增校区并设置管理员，再进入校区创建员工和学生账号。</p>
            </div>
          )}
        </section>
        <section className={cn(surface, 'mt-6 overflow-hidden')}>
          <div className="border-b border-[var(--border)] p-5">
            <h2 className="font-semibold">机构账单流水</h2>
            <p className="mt-1 text-sm text-[var(--muted-foreground)]">
              充值、调整和 AI 消费记录。
            </p>
          </div>
          <div className="overflow-auto">
            <table className="w-full min-w-[720px] text-left text-sm">
              <thead className="bg-[var(--muted)]/60 text-xs text-[var(--muted-foreground)]">
                <tr>
                  {['时间', '类型', '说明', '变动', '余额'].map(x => (
                    <th key={x} className="px-5 py-3 font-medium">
                      {x}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {ledger.slice(0, 50).map(row => (
                  <tr key={row.id} className="border-t border-[var(--border)]">
                    <td className="px-5 py-4">
                      {new Date(row.created_at).toLocaleString('zh-CN')}
                    </td>
                    <td className="px-5 py-4">{row.type}</td>
                    <td className="px-5 py-4">{row.description || '—'}</td>
                    <td
                      className={cn(
                        'px-5 py-4 font-medium',
                        Number(row.amount) >= 0 ? 'text-emerald-600' : 'text-red-600'
                      )}
                    >
                      {Number(row.amount) >= 0 ? '+' : ''}
                      {row.amount}
                    </td>
                    <td className="px-5 py-4">{row.balance_after}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
      {(creatingCampus || adminCampus) && (
        <CampusOnboardingModal
          campus={adminCampus}
          close={() => { setCreatingCampus(false); setAdminCampus(undefined) }}
          done={async () => {
            setCreatingCampus(false)
            setAdminCampus(undefined)
            await load()
          }}
        />
      )}
      {editing && (
        <AllocationModal
          row={editing}
          close={() => setEditing(undefined)}
          done={async () => {
            setEditing(undefined)
            await load()
          }}
        />
      )}
    </main>
  )
}

function AllocationModal({
  row,
  close,
  done,
}: {
  row: Row
  close: () => void
  done: () => Promise<void>
}) {
  const [v, setV] = useState({
    allocated_points: String(row.allocated_points || 0),
    allocated_devices: String(row.allocated_devices || 0),
    warning_points: String(row.warning_points || 0),
  })
  const [error, setError] = useState('')
  async function save(e: React.FormEvent) {
    e.preventDefault()
    setError('')
    try {
      await organizationClient(`/campuses/${row.id}/allocation`, {
        method: 'PUT',
        body: JSON.stringify({
          allocated_points: Number(v.allocated_points),
          allocated_devices: Number(v.allocated_devices),
          warning_points: Number(v.warning_points),
        }),
      })
      await done()
    } catch (e) {
      setError(e instanceof Error ? e.message : '保存失败')
    }
  }
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/30 p-0 sm:items-center sm:p-5">
      <form
        onSubmit={save}
        className={cn(surface, 'w-full max-w-md rounded-t-3xl p-6 sm:rounded-2xl')}
      >
        <div className="mb-5 flex items-start justify-between">
          <div>
            <h2 className="text-lg font-semibold">调整 {row.name} 额度</h2>
            <p className="mt-1 text-sm text-[var(--muted-foreground)]">
              额度不能超过机构可用资源。
            </p>
          </div>
          <button type="button" onClick={close} className="text-xl">
            ×
          </button>
        </div>
        <div className="grid gap-4">
          <Field
            label="点数额度"
            type="number"
            min="0"
            value={v.allocated_points}
            onChange={e => setV({ ...v, allocated_points: e.target.value })}
          />
          <Field
            label="设备额度"
            type="number"
            min="0"
            value={v.allocated_devices}
            onChange={e => setV({ ...v, allocated_devices: e.target.value })}
          />
          <Field
            label="余额预警线"
            type="number"
            min="0"
            value={v.warning_points}
            onChange={e => setV({ ...v, warning_points: e.target.value })}
          />
          {error && <p className="rounded-xl bg-red-500/10 p-3 text-sm text-red-600">{error}</p>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="secondary" onClick={close}>
              取消
            </Button>
            <Button type="submit">保存分配</Button>
          </div>
        </div>
      </form>
    </div>
  )
}
