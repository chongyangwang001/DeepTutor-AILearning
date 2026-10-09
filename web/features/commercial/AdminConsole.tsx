'use client'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useRouter } from 'next/navigation'
import { fetchAuthStatus } from '@/lib/auth'
import {
  Activity,
  AlertTriangle,
  BarChart3,
  BookOpen,
  Building2,
  ChevronRight,
  CircleDollarSign,
  CreditCard,
  Gauge,
  KeyRound,
  LayoutDashboard,
  MapPin,
  Menu,
  Plus,
  RefreshCw,
  Search,
  Settings2,
  ShieldCheck,
  SlidersHorizontal,
  TabletSmartphone,
  Users,
  WalletCards,
  X,
} from 'lucide-react'
import {
  commercialAdmin,
  commercialAdminAccounts,
  commercialAdminEnterOrganization,
  organizationToken,
} from '@/lib/commercial-api'
import {
  Badge,
  Button,
  Empty,
  Field,
  Metric,
  Modal,
  RecordItem,
  StatusBadge,
  cn,
  control,
  surface,
} from './components'
import MaterialConsole from './MaterialConsole'

type Page =
  | 'overview'
  | 'organizations'
  | 'campuses'
  | 'staff'
  | 'finance'
  | 'pricing'
  | 'materials'
  | 'api'
  | 'devices'
  | 'requests'
  | 'audit'
  | 'admin-users'
const nav = [
  ['overview', '运营总览', '工作台', LayoutDashboard],
  ['organizations', '机构用户', '客户运营', Building2],
  ['finance', '充值与账单', '财务中心', WalletCards],
  ['pricing', '计费策略', '财务中心', SlidersHorizontal],
  ['materials', '教材与知识图谱', '内容中心', BookOpen],
  ['api', 'API 与模型', '平台设置', KeyRound],
  ['devices', '设备管理', '平台设置', TabletSmartphone],
  ['requests', '调用记录', '平台设置', Activity],
  ['audit', '安全审计', '平台设置', ShieldCheck],
  ['admin-users', '平台账号与权限', '平台设置', Users],
] as const
function fmt(v: unknown) {
  return Number(v || 0).toLocaleString()
}
function dt(v: unknown) {
  if (!v) return '—'
  try {
    return new Date(String(v)).toLocaleString('zh-CN', {
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return String(v)
  }
}
function Notice({ message, onClose }: { message: string; onClose: () => void }) {
  return message ? (
    <div className="pointer-events-none fixed right-5 top-5 z-[70] flex max-w-sm items-start gap-3 rounded-xl border border-[var(--border)] bg-[var(--card)] p-4 shadow-xl">
      <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-emerald-500" />
      <p className="text-sm">{message}</p>
      <button
        onClick={onClose}
        className="pointer-events-auto ml-auto text-[var(--muted-foreground)]"
      >
        <X size={15} />
      </button>
    </div>
  ) : null
}
function Head({
  eyebrow,
  title,
  description,
  action,
}: {
  eyebrow?: string
  title: string
  description?: string
  action?: React.ReactNode
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        {eyebrow && (
          <p className="mb-1 text-xs font-semibold uppercase tracking-[0.18em] text-[var(--primary)]">
            {eyebrow}
          </p>
        )}
        <h2 className="text-2xl font-semibold tracking-tight">{title}</h2>
        {description && (
          <p className="mt-1 text-sm text-[var(--muted-foreground)]">{description}</p>
        )}
      </div>
      {action}
    </div>
  )
}
function SearchBox({
  value,
  onChange,
  placeholder,
}: {
  value: string
  onChange: (v: string) => void
  placeholder: string
}) {
  return (
    <div className="relative">
      <Search
        size={15}
        className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]"
      />
      <input
        className={cn(control, 'pl-9')}
        value={value}
        onChange={e => onChange(e.target.value)}
        placeholder={placeholder}
      />
    </div>
  )
}

export default function AdminConsole() {
  const router = useRouter()
  const scrollRef = useRef<HTMLElement | null>(null)
  const [page, setPage] = useState<Page>('overview')
  const [collapsed, setCollapsed] = useState(false)
  const [mobile, setMobile] = useState(false)
  const [mobileViewport, setMobileViewport] = useState(false)
  const [modal, setModal] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  const [loading, setLoading] = useState(false)
  const [selected, setSelected] = useState<RecordItem>()
  const [dashboard, setDashboard] = useState<RecordItem>({})
  const [orgs, setOrgs] = useState<RecordItem[]>([])
  const [campuses, setCampuses] = useState<RecordItem[]>([])
  const [staff, setStaff] = useState<RecordItem[]>([])
  const [ledger, setLedger] = useState<RecordItem[]>([])
  const [pricing, setPricing] = useState<RecordItem>()
  const [api, setApi] = useState<RecordItem>()
  const [modelPolicy, setModelPolicy] = useState<RecordItem>()
  const [devices, setDevices] = useState<RecordItem[]>([])
  const [requests, setRequests] = useState<RecordItem[]>([])
  const [audit, setAudit] = useState<RecordItem[]>([])
  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [d, o, c, s, l, p, a, mp, dev, r, au] = await Promise.all([
        commercialAdmin('/dashboard'),
        commercialAdmin('/organizations'),
        commercialAdmin('/campuses'),
        commercialAdmin('/staff'),
        commercialAdmin('/ledger'),
        commercialAdmin('/pricing'),
        commercialAdmin('/new-api-settings'),
        commercialAdmin('/model-policy'),
        commercialAdmin('/devices'),
        commercialAdmin('/requests'),
        commercialAdmin('/audit'),
      ])
      setDashboard(d)
      setOrgs(o)
      setCampuses(c)
      setStaff(s)
      setLedger(l)
      setPricing(p)
      setApi(a)
      setModelPolicy(mp)
      setDevices(dev)
      setRequests(r)
      setAudit(au)
    } catch (e) {
      setNotice(e instanceof Error ? e.message : '加载失败')
    } finally {
      setLoading(false)
    }
  }, [])
  useEffect(() => {
    fetchAuthStatus().then(status => {
      if (!status?.authenticated || status.role !== 'admin') {
        router.replace('/login')
        return
      }
      void load()
    })
  }, [load, router])
  async function act(
    path: string,
    method: 'POST' | 'PUT' | 'DELETE',
    body?: RecordItem,
    message = '操作成功'
  ) {
    try {
      await commercialAdmin(path, { method, body: body ? JSON.stringify(body) : undefined })
      setModal(null)
      setNotice(message)
      await load()
    } catch (e) {
      setNotice(e instanceof Error ? e.message : '操作失败')
    }
  }
  useEffect(() => {
    scrollRef.current?.scrollTo({ top: 0, behavior: 'auto' })
  }, [page])
  useEffect(() => {
    const update = () => setMobileViewport(window.innerWidth < 1024)
    update()
    window.addEventListener('resize', update)
    return () => window.removeEventListener('resize', update)
  }, [])
  const current = nav.find(item => item[0] === page) || nav[0]
  const render = () => {
    if (page === 'overview')
      return (
        <Overview
          d={dashboard}
          orgs={orgs}
          ledger={ledger}
          api={api}
          go={setPage}
          create={() => setModal('org')}
        />
      )
    if (page === 'organizations')
      return (
        <Organizations
          rows={orgs}
          create={() => {
            setSelected(undefined)
            setModal('org')
          }}
          edit={r => {
            setSelected(r)
            setModal('org-edit')
          }}
          enter={async r => {
            try {
              const result = await commercialAdminEnterOrganization(String(r.id))
              organizationToken.set(result.token)
              router.push('/organization')
            } catch (e) {
              setNotice(e instanceof Error ? e.message : '进入机构失败')
            }
          }}
          status={r => {
            if (window.confirm(`${r.status === 'active' ? '停用' : '启用'}机构“${r.name}”？`))
              void act(
                `/organizations/${r.id}/status`,
                'PUT',
                { status: r.status === 'active' ? 'disabled' : 'active' },
                '机构状态已更新'
              )
          }}
        />
      )
    if (page === 'campuses')
      return (
        <Campuses
          rows={campuses}
          create={() => {
            setSelected(undefined)
            setModal('campus')
          }}
          edit={r => {
            setSelected(r)
            setModal('campus-edit')
          }}
          status={r => {
            if (window.confirm(`${r.status === 'active' ? '停用' : '启用'}校区“${r.name}”？`))
              void act(
                `/campuses/${r.id}/status`,
                'PUT',
                { status: r.status === 'active' ? 'disabled' : 'active' },
                '校区状态已更新'
              )
          }}
        />
      )
    if (page === 'staff')
      return (
        <Staff
          rows={staff}
          create={() => {
            setSelected(undefined)
            setModal('staff')
          }}
          edit={r => {
            setSelected(r)
            setModal('staff-edit')
          }}
          status={r => {
            if (
              window.confirm(`${r.status === 'active' ? '停用' : '启用'}员工“${r.display_name}”？`)
            )
              void act(
                `/staff/${r.id}/status`,
                'PUT',
                { status: r.status === 'active' ? 'disabled' : 'active' },
                '员工状态已更新'
              )
          }}
        />
      )
    if (page === 'finance')
      return (
        <Finance
          orgs={orgs}
          ledger={ledger}
          recharge={() => setModal('recharge')}
          adjust={() => setModal('adjust')}
        />
      )
    if (page === 'pricing')
      return (
        <Pricing
          key={`${pricing?.id || 'pricing'}-${(pricing?.models || []).length}-${(pricing?.ai_feature_limits || []).length}`}
          data={pricing}
          save={body => void act('/pricing', 'POST', body, '计费策略已发布')}
        />
      )
    if (page === 'materials') return <MaterialConsole notify={setNotice} />
    if (page === 'api')
      return (
        <ApiSettings
          data={api}
          policy={modelPolicy}
          save={async body => {
            await act('/new-api-settings', 'PUT', body, 'API 配置已保存')
          }}
          test={async () => {
            try {
              const r = await commercialAdmin('/new-api-settings/test', { method: 'POST' })
              setNotice(`${r.message}，检测到 ${r.model_count} 个模型`)
            } catch (e) {
              setNotice(e instanceof Error ? e.message : '连接失败')
            }
          }}
          sync={async () => {
            try {
              const r = await commercialAdmin('/model-policy/sync', { method: 'POST' })
              const refreshedPricing = await commercialAdmin('/pricing')
              setModelPolicy(r)
              setPricing(refreshedPricing)
              setNotice(
                r.pricing_sync?.error
                  ? `模型已同步，但价格同步失败：${r.pricing_sync.error}`
                  : `模型同步完成：${r.available_models?.length || 0} 个模型，新增 ${r.pricing_added || 0} 个价格行，上游价格更新 ${r.pricing_sync?.updated || 0} 个`
              )
            } catch (e) {
              setNotice(e instanceof Error ? e.message : '模型同步失败')
            }
          }}
          savePolicy={async body => {
            await act('/model-policy', 'PUT', body, '模型分配已保存')
          }}
        />
      )
    if (page === 'devices')
      return (
        <Records
          title="设备管理"
          description="查看各校区客户端设备的在线状态。"
          rows={devices}
          cols={[
            'device_code',
            'name',
            'organization_name',
            'campus_name',
            'status',
            'last_seen_at',
          ]}
          labels={{
            device_code: '设备编号',
            name: '名称',
            organization_name: '机构',
            campus_name: '校区',
            status: '状态',
            last_seen_at: '最后在线',
          }}
        />
      )
    if (page === 'requests')
      return (
        <Records
          title="调用记录"
          description="追踪模型调用、实际用量和客户消费。"
          rows={requests}
          cols={[
            'created_at',
            'organization_name',
            'campus_name',
            'staff_name',
            'feature_code',
            'model',
            'status',
            'actual_points',
          ]}
          labels={{
            created_at: '时间',
            organization_name: '机构',
            campus_name: '校区',
            staff_name: '员工',
            feature_code: '功能',
            model: '模型',
            status: '状态',
            actual_points: '消费点数',
          }}
        />
      )
    if (page === 'admin-users')
      return (
        <div className={surface + ' p-6'}>
          <Head
            eyebrow="平台设置"
            title="平台账号与权限"
            description="平台运营人员账号请在系统用户管理中维护。"
            action={<Button onClick={() => router.push('/admin/users')}>打开账号管理</Button>}
          />
          <p className="text-sm text-[var(--muted-foreground)]">
            机构、校区和学生账号不在这里管理，分别由机构端和校区端负责。
          </p>
        </div>
      )
    return (
      <Records
        title="安全审计"
        description="钱包、账号、配置和状态变更记录。"
        rows={audit}
        cols={['created_at', 'actor', 'action', 'target_type', 'target_id']}
        labels={{
          created_at: '时间',
          actor: '操作人',
          action: '操作',
          target_type: '对象',
          target_id: '对象编号',
        }}
      />
    )
  }
  return (
    <div className="h-dvh overflow-hidden bg-[var(--background)] text-[var(--foreground)]">
      <Notice message={notice} onClose={() => setNotice('')} />
      {mobile && (
        <button
          aria-label="关闭导航"
          className="fixed inset-0 z-40 bg-black/35 lg:hidden"
          onClick={() => setMobile(false)}
        />
      )}
      <aside
        aria-label="平台运营中心导航"
        className={cn(
          'fixed inset-y-0 left-0 z-50 flex w-64 flex-col border-r border-[var(--border)] bg-[var(--card)] transition-all max-lg:pointer-events-none max-lg:-translate-x-full lg:pointer-events-auto',
          mobile && 'max-lg:pointer-events-auto max-lg:translate-x-0',
          collapsed && 'lg:w-[76px]'
        )}
        style={{ pointerEvents: mobileViewport && !mobile ? 'none' : 'auto' }}
      >
        <div className="flex h-16 items-center gap-3 border-b border-[var(--border)] px-4">
          <div className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-[var(--primary)] text-[var(--primary-foreground)]">
            <Gauge size={18} />
          </div>
          {!collapsed && (
            <div>
              <p className="text-sm font-semibold">ailearning</p>
              <p className="text-xs text-[var(--muted-foreground)]">平台运营中心</p>
            </div>
          )}
          <button
            aria-label={collapsed ? '展开导航' : '收起导航'}
            onClick={() => setCollapsed(!collapsed)}
            className="ml-auto rounded-lg p-2 text-[var(--muted-foreground)] hover:bg-[var(--muted)]"
          >
            <ChevronRight
              size={16}
              className={cn('transition-transform', !collapsed && 'rotate-180')}
            />
          </button>
        </div>
        <nav className="flex-1 overflow-y-auto p-3">
          {['工作台', '客户运营', '财务中心', '内容中心', '平台设置'].map(group => (
            <div key={group} className="mb-5">
              <p
                className={cn(
                  'mb-2 px-3 text-[10px] font-semibold tracking-[0.16em] text-[var(--muted-foreground)]',
                  collapsed && 'text-center px-0'
                )}
              >
                {collapsed ? '·' : group}
              </p>
              {nav
                .filter(x => x[2] === group)
                .map(item => {
                  const Icon = item[3]
                  return (
                    <button
                      key={item[0]}
                      aria-current={page === item[0] ? 'page' : undefined}
                      onClick={() => {
                        setPage(item[0])
                        setMobile(false)
                      }}
                      title={collapsed ? item[1] : undefined}
                      className={cn(
                        'mb-1 flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-sm',
                        page === item[0]
                          ? 'bg-[var(--primary)]/10 font-medium text-[var(--primary)]'
                          : 'text-[var(--muted-foreground)] hover:bg-[var(--muted)] hover:text-[var(--foreground)]',
                        collapsed && 'justify-center px-0'
                      )}
                    >
                      <Icon size={17} />
                      {!collapsed && item[1]}
                    </button>
                  )
                })}
            </div>
          ))}
        </nav>
        <div className="border-t border-[var(--border)] p-3">
          <div
            className={cn(
              'rounded-xl bg-[var(--muted)] p-3 text-xs',
              collapsed && 'p-2 text-center'
            )}
          >
            <span className="font-medium">{collapsed ? '管' : '平台管理员'}</span>
            {!collapsed && <p className="mt-1 text-[var(--muted-foreground)]">运营权限已启用</p>}
          </div>
        </div>
      </aside>
      <div
        className={cn(
          'flex h-dvh min-w-0 flex-col overflow-hidden transition-all',
          collapsed ? 'lg:pl-[76px]' : 'lg:pl-64'
        )}
      >
        <header className="z-30 flex min-h-16 shrink-0 items-center gap-2 border-b border-[var(--border)] bg-[var(--background)]/90 px-3 py-2 backdrop-blur sm:gap-3 sm:px-5 md:px-8">
          <button
            aria-label="打开导航"
            onClick={() => {
              setCollapsed(false)
              setMobile(true)
            }}
            className="rounded-lg p-2 hover:bg-[var(--muted)] lg:hidden"
          >
            <Menu size={19} />
          </button>
          <div className="flex-1">
            <p className="text-xs text-[var(--muted-foreground)]">{current[2]}</p>
            <h1 className="truncate text-base font-semibold sm:text-lg">{current[1]}</h1>
          </div>
          <Button
            variant="secondary"
            onClick={() => void load()}
            disabled={loading}
            className="h-9 px-2.5 sm:px-4"
          >
            <RefreshCw size={15} className={loading ? 'animate-spin' : ''} />
            <span className="hidden sm:inline">刷新</span>
          </Button>
        </header>
        <main ref={scrollRef} className="min-h-0 min-w-0 flex-1 overflow-y-auto overscroll-contain">
          <div className="mx-auto min-w-0 max-w-[1600px] p-3 pb-20 sm:p-5 sm:pb-20 md:p-8 md:pb-20">
            {render()}
          </div>
        </main>
      </div>
      {modal === 'org' && (
        <OrgModal
          close={() => setModal(null)}
          submit={body => void act('/organizations', 'POST', body, '机构已创建')}
        />
      )}{' '}
      {modal === 'org-edit' && (
        <OrgModal
          data={selected}
          close={() => setModal(null)}
          submit={body => void act(`/organizations/${selected?.id}`, 'PUT', body, '机构资料已更新')}
        />
      )}{' '}
      {modal === 'campus' && (
        <CampusModal
          orgs={orgs}
          close={() => setModal(null)}
          submit={body => void act('/campuses', 'POST', body, '校区已创建')}
        />
      )}{' '}
      {modal === 'campus-edit' && (
        <CampusModal
          data={selected}
          orgs={orgs}
          close={() => setModal(null)}
          submit={body => void act(`/campuses/${selected?.id}`, 'PUT', body, '校区资料已更新')}
        />
      )}{' '}
      {modal === 'staff' && (
        <StaffModal
          data={selected}
          campuses={campuses}
          close={() => setModal(null)}
          submit={body => void act(`/staff/${selected?.id}`, 'PUT', body, '员工账号已更新')}
        />
      )}{' '}
      {modal === 'recharge' && (
        <RechargeModal
          orgs={orgs}
          close={() => setModal(null)}
          submit={body => void act('/recharges', 'POST', body, '充值已入账')}
        />
      )}{' '}
      {modal === 'adjust' && (
        <AdjustModal
          orgs={orgs}
          close={() => setModal(null)}
          submit={body => void act('/adjustments', 'POST', body, '余额调整已完成')}
        />
      )}
    </div>
  )
}
function Overview({
  d,
  orgs,
  ledger,
  api,
  go,
  create,
}: {
  d: RecordItem
  orgs: RecordItem[]
  ledger: RecordItem[]
  api?: RecordItem
  go: (p: Page) => void
  create: () => void
}) {
  const low = orgs.filter(x => x.status === 'active' && Number(x.balance || 0) < 1000)
  return (
    <>
      <Head
        eyebrow="今日运营"
        title="平台运营总览"
        description="掌握客户、资金和 AI 服务健康度。"
        action={
          <Button onClick={create}>
            <Plus size={16} />
            新增机构
          </Button>
        }
      />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Metric
          label="机构客户"
          value={d.organizations || 0}
          detail={`${d.active_campuses || 0} 个活跃校区`}
          icon={Building2}
        />
        <Metric
          label="可用点数"
          value={fmt(d.wallet_balance)}
          detail={`冻结 ${fmt(d.wallet_frozen)} 点`}
          icon={WalletCards}
          tone="positive"
        />
        <Metric
          label="今日调用"
          value={fmt(d.today?.requests)}
          detail={`消耗 ${fmt(d.today?.points)} 点`}
          icon={Activity}
        />
        <Metric
          label="今日成本"
          value={`¥${Number(d.today?.cost || 0).toFixed(2)}`}
          detail="New API 用量估算"
          icon={CircleDollarSign}
        />
      </div>
      <div className="mt-6 grid gap-5 xl:grid-cols-[1.4fr_1fr]">
        <section className={surface + ' p-5'}>
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h3 className="font-semibold">最近资金流水</h3>
              <p className="mt-1 text-xs text-[var(--muted-foreground)]">充值和 AI 消费实时记录</p>
            </div>
            <button onClick={() => go('finance')} className="text-sm text-[var(--primary)]">
              查看全部
            </button>
          </div>
          {ledger.length ? (
            <div className="space-y-1">
              {ledger.slice(0, 7).map(x => (
                <div
                  key={x.id}
                  className="flex items-center gap-3 rounded-xl px-2 py-3 hover:bg-[var(--muted)]"
                >
                  <div className="grid h-9 w-9 place-items-center rounded-xl bg-[var(--primary)]/10 text-[var(--primary)]">
                    <WalletCards size={16} />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{x.description || x.type}</p>
                    <p className="text-xs text-[var(--muted-foreground)]">
                      {x.organization_name} · {dt(x.created_at)}
                    </p>
                  </div>
                  <b className={Number(x.amount) > 0 ? 'text-emerald-600' : ''}>
                    {Number(x.amount) > 0 ? '+' : ''}
                    {fmt(x.amount)}
                  </b>
                </div>
              ))}
            </div>
          ) : (
            <Empty title="还没有流水" description="登记第一笔充值后，这里会显示运营流水。" />
          )}
        </section>
        <section className={surface + ' p-5'}>
          <h3 className="font-semibold">需要关注</h3>
          <p className="mt-1 text-xs text-[var(--muted-foreground)]">
            优先处理影响客户使用的问题。
          </p>
          <div className="mt-5 space-y-3">
            {!api?.configured && (
              <button
                onClick={() => go('api')}
                className="flex w-full gap-3 rounded-xl border border-amber-500/20 bg-amber-500/5 p-3 text-left"
              >
                <AlertTriangle size={17} className="mt-0.5 text-amber-600" />
                <span>
                  <b className="text-sm">尚未配置 New API</b>
                  <span className="mt-1 block text-xs text-[var(--muted-foreground)]">
                    校区暂时无法使用 AI。
                  </span>
                </span>
              </button>
            )}
            {low.length > 0 && (
              <button
                onClick={() => go('organizations')}
                className="flex w-full gap-3 rounded-xl border border-blue-500/20 bg-blue-500/5 p-3 text-left"
              >
                <WalletCards size={17} className="mt-0.5 text-blue-600" />
                <span>
                  <b className="text-sm">{low.length} 个机构余额偏低</b>
                  <span className="mt-1 block text-xs text-[var(--muted-foreground)]">
                    建议联系客户安排充值。
                  </span>
                </span>
              </button>
            )}
            {api?.configured && low.length === 0 && (
              <div className="rounded-xl bg-emerald-500/5 p-4 text-sm text-emerald-600">
                <ShieldCheck size={17} className="mr-2 inline" />
                当前没有待处理风险
              </div>
            )}
          </div>
        </section>
      </div>
    </>
  )
}
function TableHead({ children }: { children: React.ReactNode }) {
  return (
    <thead className="bg-[var(--muted)]/60 text-xs text-[var(--muted-foreground)]">
      <tr>{children}</tr>
    </thead>
  )
}
function Organizations({
  rows,
  create,
  edit,
  enter,
  status,
}: {
  rows: RecordItem[]
  create: () => void
  edit: (r: RecordItem) => void
  enter: (r: RecordItem) => void
  status: (r: RecordItem) => void
}) {
  const [q, setQ] = useState('')
  const [accounts, setAccounts] = useState<RecordItem[]>([])
  const [accountOrg, setAccountOrg] = useState('')
  const [accountForm, setAccountForm] = useState({ username: '', password: '', display_name: '' })
  const [message, setMessage] = useState('')
  const list = rows.filter(x =>
    [x.name, x.code, x.contact_name, x.phone].join(' ').toLowerCase().includes(q.toLowerCase())
  )
  async function createAccount(e: React.FormEvent) {
    e.preventDefault()
    if (accountForm.password.length < 8) {
      setMessage('初始密码至少需要 8 位')
      return
    }
    try {
      await commercialAdmin('/organization-accounts', {
        method: 'POST',
        body: JSON.stringify({ ...accountForm, organization_id: accountOrg }),
      })
      setMessage('机构管理员账号已创建')
      setAccountForm({ username: '', password: '', display_name: '' })
      const next = await commercialAdminAccounts()
      setAccounts(next)
    } catch (e) {
      setMessage(e instanceof Error ? e.message : '创建失败')
    }
  }
  return (
    <>
      <Head
        eyebrow="客户运营"
        title="机构客户"
        description="机构是签约与付款主体，平台只管理机构客户账号。"
        action={
          <Button onClick={create}>
            <Plus size={16} />
            新增机构
          </Button>
        }
      />
      <section className={surface + ' overflow-hidden'}>
        <div className="flex flex-wrap items-center gap-3 border-b border-[var(--border)] p-4">
          <div className="w-full max-w-sm">
            <SearchBox value={q} onChange={setQ} placeholder="搜索机构、编码或联系人" />
          </div>
          <Badge tone="info">{list.length} 家机构</Badge>
        </div>
        {list.length ? (
          <div className="overflow-auto">
            <table className="w-full min-w-[980px] text-left text-sm">
              <TableHead>
                {['机构', '联系人', '校区', '钱包余额', '有效期', '设备上限', '状态', '操作'].map(
                  x => (
                    <th key={x} className="px-5 py-3 font-medium">
                      {x}
                    </th>
                  )
                )}
              </TableHead>
              <tbody>
                {list.map(x => (
                  <tr
                    key={x.id}
                    className="border-t border-[var(--border)] hover:bg-[var(--muted)]/40"
                  >
                    <td className="px-5 py-4">
                      <p className="font-medium">{x.name}</p>
                      <p className="text-xs text-[var(--muted-foreground)]">{x.code}</p>
                    </td>
                    <td className="px-5 py-4">
                      {x.contact_name || '—'}
                      <p className="text-xs text-[var(--muted-foreground)]">{x.phone}</p>
                    </td>
                    <td className="px-5 py-4">{x.campus_count || 0} 个</td>
                    <td className="px-5 py-4 font-semibold">{fmt(x.balance)} 点</td>
                    <td className="px-5 py-4">{x.expires_at || '长期'}</td>
                    <td className="px-5 py-4">{x.device_limit || '不限制'}</td>
                    <td className="px-5 py-4">
                      <StatusBadge status={x.status} />
                    </td>
                    <td className="px-5 py-4">
                      <div className="flex gap-1">
                        <Button
                          variant="ghost"
                          className="h-8 px-2 text-xs"
                          onClick={() => edit(x)}
                        >
                          编辑
                        </Button>
                        <Button variant="secondary" className="h-8 px-2 text-xs" onClick={() => enter(x)}>
                          进入机构
                        </Button>
                        <Button
                          variant="ghost"
                          className="h-8 px-2 text-xs"
                          onClick={() => {
                            setAccountOrg(x.id)
                            void commercialAdminAccounts().then(setAccounts)
                          }}
                        >
                          {accounts.some(a => a.organization_id === x.id) ? '查看账号' : '创建账号'}
                        </Button>
                        <Button
                          variant="ghost"
                          className="h-8 px-2 text-xs"
                          onClick={() => status(x)}
                        >
                          {x.status === 'active' ? '停用' : '启用'}
                        </Button>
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
              title="没有匹配的机构"
              description="调整搜索条件，或者创建新的机构客户。"
              action={
                <Button onClick={create}>
                  <Plus size={15} />
                  新增机构
                </Button>
              }
            />
          </div>
        )}
      </section>
      {accountOrg && (
        <Modal
          title="机构管理员账号"
          description="该账号进入机构管理中心，不属于校区员工账号。"
          onClose={() => setAccountOrg('')}
        >
          <div className="space-y-3">
            {accounts
              .filter(x => x.organization_id === accountOrg)
              .map(x => (
                <div key={x.id} className="rounded-xl bg-[var(--muted)] p-3 text-sm">
                  <b>{x.display_name}</b>
                  <span className="ml-3 text-[var(--muted-foreground)]">{x.username}</span>
                  <span className="float-right">
                    <StatusBadge status={x.status} />
                  </span>
                </div>
              ))}
            <form
              onSubmit={createAccount}
              className="grid gap-3 border-t border-[var(--border)] pt-4"
            >
              <Field
                label="账号"
                value={accountForm.username}
                onChange={e => setAccountForm({ ...accountForm, username: e.target.value })}
                required
              />
              <Field
                label="姓名"
                value={accountForm.display_name}
                onChange={e => setAccountForm({ ...accountForm, display_name: e.target.value })}
                required
              />
              <Field
                label="初始密码"
                type="password"
                value={accountForm.password}
                onChange={e => setAccountForm({ ...accountForm, password: e.target.value })}
                minLength={8}
                hint="至少 8 位字符"
                required
              />
              <Button type="submit">创建机构管理员</Button>
              {message && <p className="text-sm text-red-500">{message}</p>}
            </form>
          </div>
        </Modal>
      )}
    </>
  )
}
function Campuses({
  rows,
  create,
  edit,
  status,
}: {
  rows: RecordItem[]
  create: () => void
  edit: (r: RecordItem) => void
  status: (r: RecordItem) => void
}) {
  const [q, setQ] = useState('')
  const list = rows.filter(x =>
    [x.name, x.code, x.organization_name].join(' ').toLowerCase().includes(q.toLowerCase())
  )
  return (
    <>
      <Head
        eyebrow="客户运营"
        title="校区管理"
        description="门店的预算、设备和消费都在校区层面控制。"
        action={
          <Button onClick={create}>
            <Plus size={16} />
            新增校区
          </Button>
        }
      />
      <div className="mb-5 grid gap-4 sm:grid-cols-3">
        <Metric label="校区总数" value={rows.length} icon={MapPin} />
        <Metric
          label="活跃校区"
          value={rows.filter(x => x.status === 'active').length}
          icon={Activity}
          tone="positive"
        />
        <Metric
          label="本月已消耗"
          value={fmt(rows.reduce((s, x) => s + Number(x.monthly_used || 0), 0))}
          detail="点数"
          icon={BarChart3}
        />
      </div>
      <section className={surface + ' overflow-hidden'}>
        <div className="border-b border-[var(--border)] p-4">
          <div className="max-w-sm">
            <SearchBox value={q} onChange={setQ} placeholder="搜索校区或所属机构" />
          </div>
        </div>
        {list.length ? (
          <div className="overflow-auto">
            <table className="w-full min-w-[900px] text-left text-sm">
              <TableHead>
                {['校区', '所属机构', '月预算', '已消耗', '设备上限', '状态', '操作'].map(x => (
                  <th key={x} className="px-5 py-3 font-medium">
                    {x}
                  </th>
                ))}
              </TableHead>
              <tbody>
                {list.map(x => {
                  const used = Number(x.monthly_used || 0),
                    budget = Number(x.monthly_budget || 0)
                  return (
                    <tr
                      key={x.id}
                      className="border-t border-[var(--border)] hover:bg-[var(--muted)]/40"
                    >
                      <td className="px-5 py-4">
                        <p className="font-medium">{x.name}</p>
                        <p className="text-xs text-[var(--muted-foreground)]">{x.code}</p>
                      </td>
                      <td className="px-5 py-4">{x.organization_name}</td>
                      <td className="px-5 py-4">{budget ? fmt(budget) : '不限'}</td>
                      <td className="px-5 py-4">
                        <p>{fmt(used)}</p>
                        {budget > 0 && (
                          <div className="mt-1 h-1.5 w-28 rounded-full bg-[var(--muted)]">
                            <div
                              className={cn(
                                'h-full rounded-full',
                                used / budget > 0.8 ? 'bg-amber-500' : 'bg-emerald-500'
                              )}
                              style={{ width: `${Math.min(100, (used / budget) * 100)}%` }}
                            />
                          </div>
                        )}
                      </td>
                      <td className="px-5 py-4">{x.device_limit} 台</td>
                      <td className="px-5 py-4">
                        <StatusBadge status={x.status} />
                      </td>
                      <td className="px-5 py-4">
                        <div className="flex gap-1">
                          <Button
                            variant="ghost"
                            className="h-8 px-2 text-xs"
                            onClick={() => edit(x)}
                          >
                            编辑
                          </Button>
                          <Button
                            variant="ghost"
                            className="h-8 px-2 text-xs"
                            onClick={() => status(x)}
                          >
                            {x.status === 'active' ? '停用' : '启用'}
                          </Button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-6">
            <Empty
              title="还没有校区"
              description="为机构创建第一个校区后，这里会显示预算和使用情况。"
              action={
                <Button onClick={create}>
                  <Plus size={15} />
                  新增校区
                </Button>
              }
            />
          </div>
        )}
      </section>
    </>
  )
}
function Staff({
  rows,
  create,
  edit,
  status,
}: {
  rows: RecordItem[]
  create: () => void
  edit: (r: RecordItem) => void
  status: (r: RecordItem) => void
}) {
  const [q, setQ] = useState('')
  const list = rows.filter(x =>
    [x.username, x.display_name, x.campus_name, x.organization_name]
      .join(' ')
      .toLowerCase()
      .includes(q.toLowerCase())
  )
  return (
    <>
      <Head
        eyebrow="客户运营"
        title="账号与权限"
        description="员工只能通过所属校区登录，停用后立即失去使用权限。"
        action={
          <Button onClick={create}>
            <Plus size={16} />
            新增员工
          </Button>
        }
      />
      <section className={surface + ' overflow-hidden'}>
        <div className="flex items-center gap-3 border-b border-[var(--border)] p-4">
          <div className="max-w-sm flex-1">
            <SearchBox value={q} onChange={setQ} placeholder="搜索姓名、账号或校区" />
          </div>
          <Badge>{list.length} 个账号</Badge>
        </div>
        {list.length ? (
          <div className="overflow-auto">
            <table className="w-full min-w-[850px] text-left text-sm">
              <TableHead>
                {['员工', '所属校区', '角色', '每日上限', '状态', '操作'].map(x => (
                  <th key={x} className="px-5 py-3 font-medium">
                    {x}
                  </th>
                ))}
              </TableHead>
              <tbody>
                {list.map(x => (
                  <tr
                    key={x.id}
                    className="border-t border-[var(--border)] hover:bg-[var(--muted)]/40"
                  >
                    <td className="px-5 py-4">
                      <p className="font-medium">{x.display_name}</p>
                      <p className="text-xs text-[var(--muted-foreground)]">{x.username}</p>
                    </td>
                    <td className="px-5 py-4">
                      <p>{x.campus_name}</p>
                      <p className="text-xs text-[var(--muted-foreground)]">
                        {x.organization_name}
                      </p>
                    </td>
                    <td className="px-5 py-4">
                      <Badge tone={x.role === 'campus_admin' ? 'info' : 'neutral'}>
                        {(
                          {
                            campus_admin: '校区管理员',
                            teacher: '老师',
                            academic: '教务',
                            finance: '财务',
                          } as Record<string, string>
                        )[x.role] || x.role}
                      </Badge>
                    </td>
                    <td className="px-5 py-4">
                      {x.daily_limit ? fmt(x.daily_limit) + ' 点' : '不限'}
                    </td>
                    <td className="px-5 py-4">
                      <StatusBadge status={x.status} />
                    </td>
                    <td className="px-5 py-4">
                      <div className="flex gap-1">
                        <Button
                          variant="ghost"
                          className="h-8 px-2 text-xs"
                          onClick={() => edit(x)}
                        >
                          编辑
                        </Button>
                        <Button
                          variant="ghost"
                          className="h-8 px-2 text-xs"
                          onClick={() => status(x)}
                        >
                          {x.status === 'active' ? '停用' : '启用'}
                        </Button>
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
              title="还没有员工账号"
              description="创建校区管理员和老师账号后，门店才能登录客户端。"
              action={
                <Button onClick={create}>
                  <Plus size={15} />
                  新增员工
                </Button>
              }
            />
          </div>
        )}
      </section>
    </>
  )
}
function Finance({
  orgs,
  ledger,
  recharge,
  adjust,
}: {
  orgs: RecordItem[]
  ledger: RecordItem[]
  recharge: () => void
  adjust: () => void
}) {
  function exportLedger() {
    const header = ['时间', '机构', '类型', '说明', '变动点数', '变动前余额', '变动后余额']
    const rows = ledger.map(x => [
      x.created_at,
      x.organization_name,
      x.type,
      x.description,
      x.amount,
      x.balance_before,
      x.balance_after,
    ])
    const csv = [header, ...rows]
      .map(row => row.map(value => `"${String(value ?? '').replaceAll('"', '""')}"`).join(','))
      .join('\r\n')
    const url = URL.createObjectURL(new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `钱包流水-${new Date().toISOString().slice(0, 10)}.csv`
    a.click()
    URL.revokeObjectURL(url)
  }
  return (
    <>
      <Head
        eyebrow="财务中心"
        title="充值与账单"
        description="充值进入机构总钱包，AI 调用自动生成消费流水。"
        action={
          <div className="flex gap-2">
            <Button variant="secondary" onClick={adjust}>
              <SlidersHorizontal size={15} />
              人工调账
            </Button>
            <Button onClick={recharge}>
              <Plus size={16} />
              登记充值
            </Button>
          </div>
        }
      />
      <div className="mb-5 grid gap-4 sm:grid-cols-3">
        <Metric
          label="机构总余额"
          value={fmt(orgs.reduce((s, x) => s + Number(x.balance || 0), 0))}
          icon={WalletCards}
          tone="positive"
        />
        <Metric
          label="冻结点数"
          value={fmt(orgs.reduce((s, x) => s + Number(x.frozen || 0), 0))}
          icon={Gauge}
        />
        <Metric label="客户机构" value={orgs.length} icon={Building2} />
      </div>
      <section className={surface + ' overflow-hidden'}>
        <div className="flex items-center justify-between border-b border-[var(--border)] p-5">
          <div>
            <h3 className="font-semibold">资金流水</h3>
            <p className="mt-1 text-xs text-[var(--muted-foreground)]">流水只追加，不直接删除。</p>
          </div>
          <button onClick={exportLedger} className="text-sm text-[var(--primary)]">
            导出账单
          </button>
        </div>
        {ledger.length ? (
          <div className="overflow-auto">
            <table className="w-full min-w-[900px] text-left text-sm">
              <TableHead>
                {['时间', '机构', '类型', '说明', '变动', '余额'].map(x => (
                  <th key={x} className="px-5 py-3 font-medium">
                    {x}
                  </th>
                ))}
              </TableHead>
              <tbody>
                {ledger.map(x => (
                  <tr key={x.id} className="border-t border-[var(--border)]">
                    <td className="px-5 py-4 text-[var(--muted-foreground)]">{dt(x.created_at)}</td>
                    <td className="px-5 py-4">{x.organization_name}</td>
                    <td className="px-5 py-4">
                      <Badge tone={Number(x.amount) > 0 ? 'success' : 'info'}>
                        {x.type === 'recharge' ? '充值' : x.type === 'consume' ? 'AI 消费' : '调账'}
                      </Badge>
                    </td>
                    <td className="px-5 py-4">{x.description || '—'}</td>
                    <td
                      className={cn(
                        'px-5 py-4 font-semibold',
                        Number(x.amount) > 0 && 'text-emerald-600'
                      )}
                    >
                      {Number(x.amount) > 0 ? '+' : ''}
                      {fmt(x.amount)}
                    </td>
                    <td className="px-5 py-4">{fmt(x.balance_after)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-6">
            <Empty
              title="还没有账务流水"
              description="登记第一笔充值后，账务记录会显示在这里。"
              action={<Button onClick={recharge}>登记充值</Button>}
            />
          </div>
        )}
      </section>
    </>
  )
}
function Records({
  title,
  description,
  rows,
  cols,
  labels,
}: {
  title: string
  description: string
  rows: RecordItem[]
  cols: string[]
  labels: RecordItem
}) {
  const [q, setQ] = useState('')
  const list = rows.filter(x =>
    cols.some(c =>
      String(x[c] ?? '')
        .toLowerCase()
        .includes(q.toLowerCase())
    )
  )
  return (
    <>
      <Head eyebrow="平台设置" title={title} description={description} />
      <section className={surface + ' overflow-hidden'}>
        <div className="border-b border-[var(--border)] p-4">
          <div className="max-w-sm">
            <SearchBox value={q} onChange={setQ} placeholder="搜索记录" />
          </div>
        </div>
        {list.length ? (
          <div className="overflow-auto">
            <table className="w-full min-w-[900px] text-left text-sm">
              <TableHead>
                {cols.map(c => (
                  <th key={c} className="whitespace-nowrap px-5 py-3 font-medium">
                    {labels[c] || c}
                  </th>
                ))}
              </TableHead>
              <tbody>
                {list.map((x, i) => (
                  <tr key={x.id || i} className="border-t border-[var(--border)]">
                    {cols.map(c => (
                      <td key={c} className="whitespace-nowrap px-5 py-4">
                        {c === 'status' ? (
                          <StatusBadge status={String(x[c] || '')} />
                        ) : c.includes('created') || c.includes('seen') ? (
                          dt(x[c])
                        ) : c.includes('points') ||
                          c.includes('amount') ||
                          c === 'balance_after' ? (
                          fmt(x[c])
                        ) : (
                          String(x[c] ?? '—')
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-6">
            <Empty title="暂无记录" description="有数据后会自动显示在这里。" />
          </div>
        )}
      </section>
    </>
  )
}
function Pricing({ data, save }: { data?: RecordItem; save: (body: RecordItem) => void }) {
  const [points, setPoints] = useState(String(data?.points_per_yuan ?? 1000))
  const [global, setGlobal] = useState(String(data?.global_multiplier ?? 3))
  const [models, setModels] = useState<RecordItem[]>(data?.models || [])
  const [features, setFeatures] = useState<RecordItem[]>(data?.features || [])
  const [limits, setLimits] = useState<RecordItem[]>(data?.ai_feature_limits || [])

  const edit = (
    setter: React.Dispatch<React.SetStateAction<RecordItem[]>>,
    id: string,
    key: string,
    value: string
  ) =>
    setter(rows =>
      rows.map(row =>
        row.id === id || row.code === id
          ? {
              ...row,
              [key]: ['model', 'name', 'code', 'note'].includes(key) ? value : Number(value),
            }
          : row
      )
    )
  async function saveLimit(row: RecordItem) {
    try {
      const res = await commercialAdmin(`/ai-feature-limits/${row.code}`, {
        method: 'PUT',
        body: JSON.stringify({
          name: row.name,
          min_points: Number(row.min_points),
          max_points: Number(row.max_points),
          enabled: Boolean(row.enabled),
          note: row.note || '',
        }),
      })
      setLimits(rows => rows.map(x => (x.code === row.code ? res : x)))
    } catch (e) {
      window.alert(e instanceof Error ? e.message : '保存失败')
    }
  }
  return (
    <>
      <Head
        eyebrow="财务中心"
        title="计费策略"
        description="配置模型成本、平台销售倍率，以及机构可查看的 AI 功能消耗区间。"
        action={
          <Button
            onClick={() =>
              save({
                name: `价格版本 ${new Date().toLocaleString()}`,
                points_per_yuan: Number(points),
                global_multiplier: Number(global),
                minimum_points: 1,
                models: models.map(({ id, pricing_version_id, ...x }) => x),
                features: features.map(({ id, pricing_version_id, ...x }) => x),
              })
            }
          >
            <Settings2 size={15} />
            发布新版本
          </Button>
        }
      />
      <div className="grid gap-4 md:grid-cols-2">
        <section className={surface + ' p-5'}>
          <h3 className="font-semibold">客户点数换算</h3>
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <Field
              label="每 1 元成本对应点数"
              type="number"
              value={points}
              onChange={e => setPoints(e.target.value)}
            />
            <Field
              label="全局销售倍率"
              type="number"
              step="0.01"
              value={global}
              onChange={e => setGlobal(e.target.value)}
            />
          </div>
          <div className="mt-4 rounded-xl bg-[var(--muted)] p-4 text-sm leading-6">
            <b>最终扣点 =</b>
            <br />
            上游成本 × 换算点数 × 全局倍率 × 模型倍率 × 功能倍率 × 机构系数 + 固定点数
          </div>
        </section>
        <section className={surface + ' p-5'}>
          <h3 className="font-semibold">当前价格版本</h3>
          <p className="mt-4 text-xl font-semibold">{data?.name || '默认价格'}</p>
          <p className="mt-1 text-sm text-[var(--muted-foreground)]">
            生效时间：{dt(data?.effective_at)}
          </p>
          <p className="mt-4 text-xs leading-5 text-[var(--muted-foreground)]">
            发布新版本不会改动历史账单，每次消费保存当时的完整价格快照。
          </p>
        </section>
      </div>
      <section className={surface + ' mt-5 overflow-hidden'}>
        <div className="border-b border-[var(--border)] p-5">
          <h3 className="font-semibold">模型价格</h3>
          <p className="mt-1 text-xs text-[var(--muted-foreground)]">
            输入和输出按每百万 Token 计价。
          </p>
        </div>
        {models.length ? (
          <div className="overflow-auto">
            <table className="w-full min-w-[700px] text-left text-sm">
              <TableHead>
                <th className="px-5 py-3">模型</th>
                <th className="px-5 py-3">输入 / 百万</th>
                <th className="px-5 py-3">输出 / 百万</th>
                <th className="px-5 py-3">固定 / 次</th>
                <th className="px-5 py-3">模型倍率</th>
              </TableHead>
              <tbody>
                {models.map(x => (
                  <tr key={x.id} className="border-t border-[var(--border)]">
                    <td className="px-5 py-3">
                      <div className="flex min-w-0 flex-wrap items-center gap-2">
                        <span className="break-all font-medium">{x.model}</span>
                        {Number(x.input_yuan_per_million || 0) <= 0 &&
                          Number(x.output_yuan_per_million || 0) <= 0 &&
                          Number(x.fixed_yuan || 0) <= 0 && (
                            <Badge tone="warning">待配置价格</Badge>
                          )}
                      </div>
                    </td>
                    {[
                      'input_yuan_per_million',
                      'output_yuan_per_million',
                      'fixed_yuan',
                      'model_multiplier',
                    ].map(k => (
                      <td key={k} className="px-5 py-3">
                        <input
                          className={control}
                          type="number"
                          step="0.01"
                          value={x[k]}
                          onChange={e => edit(setModels, x.id, k, e.target.value)}
                        />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-6">
            <Empty title="没有模型价格" description="请先在 New API 配置模型，或初始化默认价格。" />
          </div>
        )}
      </section>
      <section className={surface + ' mt-5 overflow-hidden'}>
        <div className="border-b border-[var(--border)] p-5">
          <h3 className="font-semibold">业务功能价格</h3>
          <p className="mt-1 text-xs text-[var(--muted-foreground)]">
            功能倍率用于体现不同业务的成本和价值。
          </p>
        </div>
        {features.length ? (
          <div className="overflow-auto">
            <table className="w-full min-w-[700px] text-left text-sm">
              <TableHead>
                <th className="px-5 py-3">功能</th>
                <th className="px-5 py-3">功能倍率</th>
                <th className="px-5 py-3">固定点数</th>
                <th className="px-5 py-3">最低点数</th>
              </TableHead>
              <tbody>
                {features.map(x => (
                  <tr key={x.id} className="border-t border-[var(--border)]">
                    <td className="px-5 py-3">
                      <b>{x.name}</b>
                      <p className="text-xs text-[var(--muted-foreground)]">{x.code}</p>
                    </td>
                    {['multiplier', 'fixed_points', 'minimum_points'].map(k => (
                      <td key={k} className="px-5 py-3">
                        <input
                          className={control}
                          type="number"
                          step="0.01"
                          value={x[k]}
                          onChange={e => edit(setFeatures, x.id, k, e.target.value)}
                        />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-6">
            <Empty
              title="没有业务功能价格"
              description="初始化默认价格后，这里会显示可编辑的业务功能。"
            />
          </div>
        )}
      </section>
      <section className={surface + ' mt-5 overflow-hidden'}>
        <div className="border-b border-[var(--border)] p-5">
          <h3 className="font-semibold">机构 AI 功能消耗标准</h3>
          <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">
            学生端不显示费用。机构和老师使用此表分配额度、估算成本；实际结算仍按真实 Token
            和价格版本计算。
          </p>
        </div>
        {limits.length ? (
          <div className="overflow-auto">
            <table className="w-full min-w-[920px] text-left text-sm">
              <TableHead>
                <th className="px-5 py-3">AI 功能</th>
                <th className="px-5 py-3">最小点数</th>
                <th className="px-5 py-3">最大点数</th>
                <th className="px-5 py-3">说明</th>
                <th className="px-5 py-3">操作</th>
              </TableHead>
              <tbody>
                {limits.map(x => (
                  <tr key={x.code} className="border-t border-[var(--border)]">
                    <td className="px-5 py-3">
                      <b>{x.name}</b>
                      <p className="text-xs text-[var(--muted-foreground)]">{x.code}</p>
                    </td>
                    <td className="px-5 py-3">
                      <input
                        className={control}
                        type="number"
                        min="0"
                        value={x.min_points}
                        onChange={e => edit(setLimits, x.code, 'min_points', e.target.value)}
                      />
                    </td>
                    <td className="px-5 py-3">
                      <input
                        className={control}
                        type="number"
                        min="0"
                        value={x.max_points}
                        onChange={e => edit(setLimits, x.code, 'max_points', e.target.value)}
                      />
                    </td>
                    <td className="px-5 py-3">
                      <input
                        className={control}
                        value={x.note || ''}
                        onChange={e => edit(setLimits, x.code, 'note', e.target.value)}
                      />
                    </td>
                    <td className="px-5 py-3">
                      <Button
                        variant="secondary"
                        className="h-9 px-3"
                        onClick={() => void saveLimit(x)}
                      >
                        保存
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-6">
            <Empty
              title="暂无AI功能标准"
              description="数据库初始化后会生成默认的最小/最大消耗点数。"
            />
          </div>
        )}
      </section>
    </>
  )
}

function ApiSettings({
  data,
  policy,
  save,
  test,
  sync,
  savePolicy,
}: {
  data?: RecordItem
  policy?: RecordItem
  save: (body: RecordItem) => Promise<void>
  test: () => Promise<void>
  sync: () => Promise<void>
  savePolicy: (body: RecordItem) => Promise<void>
}) {
  const [base, setBase] = useState(String(data?.base_url || ''))
  const [key, setKey] = useState('')
  const [timeout, setTimeoutValue] = useState(String(data?.timeout_seconds || 180))
  const [usdToCny, setUsdToCny] = useState(String(data?.usd_to_cny || 7.2))
  const [busy, setBusy] = useState(false)
  const [enabled, setEnabled] = useState<string[]>(policy?.enabled_models || [])
  const [defaultModel, setDefaultModel] = useState(String(policy?.default_model || ''))
  const [assignments, setAssignments] = useState<Record<string, string>>(
    policy?.feature_models || {}
  )
  useEffect(() => {
    setBase(String(data?.base_url || ''))
    setTimeoutValue(String(data?.timeout_seconds || 180))
    setUsdToCny(String(data?.usd_to_cny || 7.2))
  }, [data])
  useEffect(() => {
    setEnabled(policy?.enabled_models || [])
    setDefaultModel(String(policy?.default_model || ''))
    setAssignments(policy?.feature_models || {})
  }, [policy])
  async function submit() {
    setBusy(true)
    try {
      await save({
        base_url: base,
        api_key: key || null,
        timeout_seconds: Number(timeout),
        usd_to_cny: Number(usdToCny),
      })
      setKey('')
    } finally {
      setBusy(false)
    }
  }
  function toggle(model: string) {
    setEnabled(items =>
      items.includes(model) ? items.filter(x => x !== model) : [...items, model]
    )
  }
  const available: RecordItem[] = policy?.available_models || []
  const priced = new Set<string>(policy?.priced_models || [])
  return (
    <>
      <Head
        eyebrow="平台设置"
        title="API 与模型"
        description="管理员决定平台启用哪些模型，以及每个业务功能实际调用哪个模型。"
      />
      <div className="grid gap-5 xl:grid-cols-[1.4fr_1fr]">
        <section className={surface + ' min-w-0 p-5 sm:p-6'}>
          <div className="mb-5 flex items-center gap-3">
            <div className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-[var(--primary)]/10 text-[var(--primary)]">
              <KeyRound size={19} />
            </div>
            <div className="min-w-0">
              <h3 className="font-semibold">New API 中转站</h3>
              <p className="truncate text-xs text-[var(--muted-foreground)]">
                所有校区请求统一经过平台服务端。
              </p>
            </div>
          </div>
          <div className="grid gap-4">
            <Field
              label="New API 地址"
              placeholder="https://newapi.example.com"
              value={base}
              onChange={e => setBase(e.target.value)}
            />
            <Field
              label="服务端专用 Key"
              type="password"
              placeholder={
                data?.configured ? `已配置 ${data.api_key_masked}，留空表示不更换` : '输入 Key'
              }
              value={key}
              onChange={e => setKey(e.target.value)}
            />
            <Field
              label="请求超时（秒）"
              type="number"
              min="5"
              max="1800"
              value={timeout}
              onChange={e => setTimeoutValue(e.target.value)}
            />
            <Field
              label="美元兑人民币"
              hint="同步 New API 上游价格时换算为人民币，之后仍可在计费策略中手动修改。"
              type="number"
              min="0.1"
              step="0.01"
              value={usdToCny}
              onChange={e => setUsdToCny(e.target.value)}
            />
            <div className="grid gap-2 sm:flex sm:flex-wrap">
              <Button onClick={() => void submit()} disabled={busy}>
                <Settings2 size={15} />
                保存配置
              </Button>
              <Button variant="secondary" onClick={() => void test()} disabled={!data?.configured}>
                测试连接
              </Button>
            </div>
          </div>
        </section>
        <section className={surface + ' min-w-0 p-5 sm:p-6'}>
          <h3 className="font-semibold">连接状态</h3>
          <div className="mt-5 rounded-2xl bg-[var(--muted)] p-4 sm:p-5">
            <div className="flex items-center gap-2">
              {data?.configured ? (
                <>
                  <i className="h-2.5 w-2.5 rounded-full bg-emerald-500" />
                  <b className="text-emerald-600">已配置</b>
                </>
              ) : (
                <>
                  <i className="h-2.5 w-2.5 rounded-full bg-amber-500" />
                  <b className="text-amber-600">待配置</b>
                </>
              )}
            </div>
            <dl className="mt-5 space-y-4 text-sm">
              <div>
                <dt className="text-xs text-[var(--muted-foreground)]">地址</dt>
                <dd className="mt-1 break-all">{data?.base_url || '—'}</dd>
              </div>
              <div>
                <dt className="text-xs text-[var(--muted-foreground)]">Key</dt>
                <dd className="mt-1 break-all">{data?.api_key_masked || '—'}</dd>
              </div>
              <div>
                <dt className="text-xs text-[var(--muted-foreground)]">来源</dt>
                <dd className="mt-1">
                  {data?.source === 'environment' ? '服务器环境变量' : '运营后台加密配置'}
                </dd>
              </div>
            </dl>
          </div>
        </section>
      </div>
      <section className={surface + ' mt-5 overflow-hidden'}>
        <div className="flex flex-col gap-3 border-b border-[var(--border)] p-4 sm:flex-row sm:items-center sm:justify-between sm:p-5">
          <div>
            <h3 className="font-semibold">可用模型</h3>
            <p className="mt-1 text-xs text-[var(--muted-foreground)]">
              先从 New API 同步模型，再启用允许校区业务使用的模型。
            </p>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:flex">
            <Button variant="secondary" onClick={() => void sync()} disabled={!data?.configured}>
              <RefreshCw size={15} />
              同步模型
            </Button>
            <Button
              onClick={() =>
                void savePolicy({
                  enabled_models: enabled,
                  default_model: defaultModel,
                  feature_models: assignments,
                })
              }
              disabled={!enabled.length}
            >
              <Settings2 size={15} />
              保存分配
            </Button>
          </div>
        </div>
        {available.length ? (
          <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 sm:p-5">
            {available.map(item => {
              const id = String(item.id)
              const checked = enabled.includes(id)
              return (
                <label
                  key={id}
                  className={cn(
                    'flex min-w-0 cursor-pointer items-start gap-3 rounded-xl border p-3 transition',
                    checked
                      ? 'border-[var(--primary)] bg-[var(--primary)]/5'
                      : 'border-[var(--border)] hover:bg-[var(--muted)]'
                  )}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggle(id)}
                    className="mt-1"
                  />
                  <span className="min-w-0 flex-1">
                    <b className="block truncate text-sm" title={id}>
                      {item.name || id}
                    </b>
                    <span
                      className="mt-1 block truncate text-xs text-[var(--muted-foreground)]"
                      title={id}
                    >
                      {id}
                    </span>
                    <span className="mt-2 flex flex-wrap gap-1">
                      <Badge tone={priced.has(id) ? 'success' : 'warning'}>
                        {priced.has(id) ? '已配置计费' : '未配置计费'}
                      </Badge>
                      {item.owned_by && <Badge>{item.owned_by}</Badge>}
                    </span>
                  </span>
                </label>
              )
            })}
          </div>
        ) : (
          <div className="p-5">
            <Empty
              title="还没有同步模型"
              description="保存 New API 配置并测试成功后，点击“同步模型”。"
            />
          </div>
        )}
      </section>
      <section className={surface + ' mt-5 p-4 sm:p-5'}>
        <div className="mb-5">
          <h3 className="font-semibold">业务功能模型分配</h3>
          <p className="mt-1 text-xs text-[var(--muted-foreground)]">
            校区老师不会看到模型选择器，服务端按这里的设置调用模型。
          </p>
        </div>
        <label className="grid gap-1.5 text-sm sm:max-w-md">
          <b>默认模型</b>
          <select
            className={control}
            value={defaultModel}
            onChange={e => setDefaultModel(e.target.value)}
          >
            <option value="">请选择默认模型</option>
            {enabled.map(model => (
              <option key={model} value={model}>
                {model}
              </option>
            ))}
          </select>
        </label>
        <div className="mt-5 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {(policy?.features || []).map((feature: RecordItem) => (
            <label
              key={feature.code}
              className="grid min-w-0 gap-2 rounded-xl border border-[var(--border)] p-4"
            >
              <span>
                <b className="block text-sm">{feature.name}</b>
                <small className="text-[var(--muted-foreground)]">{feature.code}</small>
              </span>
              <select
                className={control}
                value={assignments[feature.code] || defaultModel}
                onChange={e =>
                  setAssignments(items => ({ ...items, [feature.code]: e.target.value }))
                }
              >
                <option value="">暂不开放</option>
                {enabled.map(model => (
                  <option key={model} value={model}>
                    {model}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
        {enabled.some(model => !priced.has(model)) && (
          <div className="mt-5 flex items-start gap-2 rounded-xl border border-amber-500/20 bg-amber-500/5 p-4 text-sm">
            <AlertTriangle size={17} className="mt-0.5 shrink-0 text-amber-600" />
            <p>
              存在已启用但尚未配置计费价格的模型。请前往“计费策略”补充价格，否则对应功能调用时会被拒绝。
            </p>
          </div>
        )}
      </section>
    </>
  )
}
function OrgModal({
  data,
  close,
  submit,
}: {
  data?: RecordItem
  close: () => void
  submit: (body: RecordItem) => void
}) {
  const [v, setV] = useState({
    name: data?.name || '',
    code: data?.code || '',
    contact_name: data?.contact_name || '',
    phone: data?.phone || '',
    price_multiplier: String(data?.price_multiplier ?? 1),
  })
  return (
    <Modal
      title={data ? '编辑机构资料' : '新增机构客户'}
      description="先建立签约主体，再为它创建校区和员工。"
      onClose={close}
    >
      <form
        className="grid gap-4"
        onSubmit={e => {
          e.preventDefault()
          submit({ ...v, price_multiplier: Number(v.price_multiplier) })
        }}
      >
        <Field
          label="机构名称"
          placeholder="未来教育集团"
          value={v.name}
          onChange={e => setV({ ...v, name: e.target.value })}
          required
        />
        <Field
          label="机构编码"
          placeholder="FUTURE"
          value={v.code}
          onChange={e => setV({ ...v, code: e.target.value })}
          required
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="联系人"
            value={v.contact_name}
            onChange={e => setV({ ...v, contact_name: e.target.value })}
          />
          <Field
            label="联系电话"
            value={v.phone}
            onChange={e => setV({ ...v, phone: e.target.value })}
          />
        </div>
        <Field
          label="客户价格系数"
          hint="1.0 标准价，0.9 九折。"
          type="number"
          step="0.01"
          value={v.price_multiplier}
          onChange={e => setV({ ...v, price_multiplier: e.target.value })}
        />
        <FormActions close={close} label="创建机构" />
      </form>
    </Modal>
  )
}
function CampusModal({
  data,
  orgs,
  close,
  submit,
}: {
  data?: RecordItem
  orgs: RecordItem[]
  close: () => void
  submit: (body: RecordItem) => void
}) {
  const [v, setV] = useState({
    organization_id: data?.organization_id || '',
    name: data?.name || '',
    code: data?.code || '',
    monthly_budget: String(data?.monthly_budget ?? 0),
    device_limit: String(data?.device_limit ?? 10),
  })
  return (
    <Modal
      title={data ? '编辑校区' : '新增校区'}
      description="校区是门店实际登录、管理学生和消费的单位。"
      onClose={close}
    >
      <form
        className="grid gap-4"
        onSubmit={e => {
          e.preventDefault()
          submit({
            ...v,
            monthly_budget: Number(v.monthly_budget),
            device_limit: Number(v.device_limit),
          })
        }}
      >
        <label className="grid gap-1.5 text-sm">
          <b>所属机构</b>
          <select
            className={control}
            value={v.organization_id}
            onChange={e => setV({ ...v, organization_id: e.target.value })}
            required
          >
            <option value="">请选择机构</option>
            {orgs.map(x => (
              <option key={x.id} value={x.id}>
                {x.name}
              </option>
            ))}
          </select>
        </label>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="校区名称"
            placeholder="中心校区"
            value={v.name}
            onChange={e => setV({ ...v, name: e.target.value })}
            required
          />
          <Field
            label="校区编码"
            placeholder="CENTER"
            value={v.code}
            onChange={e => setV({ ...v, code: e.target.value })}
            required
          />
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="月预算点数"
            hint="0 表示不限。"
            type="number"
            value={v.monthly_budget}
            onChange={e => setV({ ...v, monthly_budget: e.target.value })}
          />
          <Field
            label="设备上限"
            type="number"
            value={v.device_limit}
            onChange={e => setV({ ...v, device_limit: e.target.value })}
          />
        </div>
        <FormActions close={close} label="创建校区" />
      </form>
    </Modal>
  )
}
function StaffModal({
  data,
  campuses,
  close,
  submit,
}: {
  data?: RecordItem
  campuses: RecordItem[]
  close: () => void
  submit: (body: RecordItem) => void
}) {
  const [v, setV] = useState({
    campus_id: data?.campus_id || '',
    username: data?.username || '',
    password: '',
    display_name: data?.display_name || '',
    role: data?.role || 'teacher',
    daily_limit: String(data?.daily_limit ?? 0),
  })
  return (
    <Modal
      title={data ? '编辑员工账号' : '新增员工账号'}
      description="创建后员工可从所属校区客户端登录。"
      onClose={close}
    >
      <form
        className="grid gap-4"
        onSubmit={e => {
          e.preventDefault()
          submit({ ...v, daily_limit: Number(v.daily_limit) })
        }}
      >
        <label className="grid gap-1.5 text-sm">
          <b>所属校区</b>
          <select
            className={control}
            value={v.campus_id}
            onChange={e => setV({ ...v, campus_id: e.target.value })}
            required
          >
            <option value="">请选择校区</option>
            {campuses.map(x => (
              <option key={x.id} value={x.id}>
                {x.organization_name} / {x.name}
              </option>
            ))}
          </select>
        </label>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="登录账号"
            value={v.username}
            onChange={e => setV({ ...v, username: e.target.value })}
            required
          />
          <Field
            label="姓名"
            value={v.display_name}
            onChange={e => setV({ ...v, display_name: e.target.value })}
            required
          />
        </div>
        <Field
          label="初始密码"
          type="password"
          hint="至少 8 位。"
          value={v.password}
          onChange={e => setV({ ...v, password: e.target.value })}
          required
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="grid gap-1.5 text-sm">
            <b>角色</b>
            <select
              className={control}
              value={v.role}
              onChange={e => setV({ ...v, role: e.target.value })}
            >
              <option value="teacher">老师</option>
              <option value="campus_admin">校区管理员</option>
              <option value="academic">教务</option>
              <option value="finance">财务</option>
            </select>
          </label>
          <Field
            label="每日点数上限"
            hint="0 表示不限。"
            type="number"
            value={v.daily_limit}
            onChange={e => setV({ ...v, daily_limit: e.target.value })}
          />
        </div>
        <FormActions close={close} label="创建账号" />
      </form>
    </Modal>
  )
}
function RechargeModal({
  orgs,
  close,
  submit,
}: {
  orgs: RecordItem[]
  close: () => void
  submit: (body: RecordItem) => void
}) {
  const [v, setV] = useState({
    organization_id: '',
    amount_yuan: '',
    points: '',
    bonus_points: '0',
    note: '',
  })
  return (
    <Modal
      title="登记充值"
      description="充值会进入机构总钱包，并保留完整财务流水。"
      onClose={close}
    >
      <form
        className="grid gap-4"
        onSubmit={e => {
          e.preventDefault()
          submit({
            ...v,
            amount_yuan: Number(v.amount_yuan),
            points: Number(v.points),
            bonus_points: Number(v.bonus_points),
            payment_method: 'manual',
          })
        }}
      >
        <label className="grid gap-1.5 text-sm">
          <b>充值机构</b>
          <select
            className={control}
            value={v.organization_id}
            onChange={e => setV({ ...v, organization_id: e.target.value })}
            required
          >
            <option value="">请选择机构</option>
            {orgs.map(x => (
              <option key={x.id} value={x.id}>
                {x.name}
              </option>
            ))}
          </select>
        </label>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="实付金额（元）"
            type="number"
            step="0.01"
            value={v.amount_yuan}
            onChange={e => setV({ ...v, amount_yuan: e.target.value })}
            required
          />
          <Field
            label="到账点数"
            type="number"
            value={v.points}
            onChange={e => setV({ ...v, points: e.target.value })}
            required
          />
        </div>
        <Field
          label="赠送点数"
          type="number"
          value={v.bonus_points}
          onChange={e => setV({ ...v, bonus_points: e.target.value })}
        />
        <Field
          label="备注"
          placeholder="年度套餐首充"
          value={v.note}
          onChange={e => setV({ ...v, note: e.target.value })}
        />
        <FormActions close={close} label="确认入账" />
      </form>
    </Modal>
  )
}
function AdjustModal({
  orgs,
  close,
  submit,
}: {
  orgs: RecordItem[]
  close: () => void
  submit: (body: RecordItem) => void
}) {
  const [v, setV] = useState({ organization_id: '', points: '', reason: '' })
  return (
    <Modal
      title="人工调账"
      description="增加填正数，扣减填负数；操作会写入审计和财务流水。"
      onClose={close}
    >
      <form
        className="grid gap-4"
        onSubmit={e => {
          e.preventDefault()
          submit({ ...v, points: Number(v.points) })
        }}
      >
        <label className="grid gap-1.5 text-sm">
          <b>机构</b>
          <select
            className={control}
            value={v.organization_id}
            onChange={e => setV({ ...v, organization_id: e.target.value })}
            required
          >
            <option value="">请选择机构</option>
            {orgs.map(x => (
              <option key={x.id} value={x.id}>
                {x.name}
              </option>
            ))}
          </select>
        </label>
        <Field
          label="调整点数"
          type="number"
          value={v.points}
          onChange={e => setV({ ...v, points: e.target.value })}
          required
        />
        <label className="grid gap-1.5 text-sm">
          <b>调整原因</b>
          <textarea
            className={cn(control, 'h-24 py-2')}
            value={v.reason}
            onChange={e => setV({ ...v, reason: e.target.value })}
            required
          />
        </label>
        <FormActions close={close} label="确认调账" danger />
      </form>
    </Modal>
  )
}
function FormActions({
  close,
  label,
  danger = false,
}: {
  close: () => void
  label: string
  danger?: boolean
}) {
  return (
    <div className="flex justify-end gap-2 pt-2">
      <Button type="button" variant="secondary" onClick={close}>
        取消
      </Button>
      <Button type="submit" variant={danger ? 'danger' : 'primary'}>
        {label}
      </Button>
    </div>
  )
}
