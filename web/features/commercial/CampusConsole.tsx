'use client'
import { useEffect, useRef, useState } from 'react'
import { useRouter } from 'next/navigation'
import {
  Activity,
  BookOpen,
  ChevronRight,
  DatabaseBackup,
  FileText,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquare,
  Plus,
  RefreshCw,
  Search,
  Send,
  Settings2,
  Shield,
  Trash2,
  Upload,
  Users,
  UsersRound,
  WalletCards,
  X,
} from 'lucide-react'
import { campusLogin, campusToken, commercialClient, commercialClientEnterStudent } from '@/lib/commercial-api'
import { CampusClass, localCampusDB, Student, uid } from '@/lib/campus-local-db'
import { Badge, Button, Empty, Field, Metric, Modal, cn, control, surface } from './components'

type Page = 'home' | 'students' | 'student-accounts' | 'classes' | 'staff' | 'ai' | 'data'
const GRADE_OPTIONS = ['一年级', '二年级', '三年级', '四年级', '五年级', '六年级', '初一', '初二', '初三', '高一', '高二', '高三']
const GRADE_LABELS: Record<string, string> = { '一年级': '小学一年级', '二年级': '小学二年级', '三年级': '小学三年级', '四年级': '小学四年级', '五年级': '小学五年级', '六年级': '小学六年级', 初一: '初中一年级', 初二: '初中二年级', 初三: '初中三年级', 高一: '高中一年级', 高二: '高中二年级', 高三: '高中三年级' }
function GradeSelect({ value, onChange, id = 'student-grade' }: { value: string; onChange: (value: string) => void; id?: string }) {
  return <label className="grid gap-1.5 text-sm" htmlFor={id}><span className="font-medium">年级</span><select id={id} className={control} value={value} onChange={e => onChange(e.target.value)}><option value="">请选择年级</option>{GRADE_OPTIONS.map(grade => <option key={grade} value={grade}>{GRADE_LABELS[grade]}</option>)}{value && !GRADE_OPTIONS.includes(value) && <option value={value}>{value}</option>}</select></label>
}
const nav = [
  ['home', '工作台', LayoutDashboard],
  ['students', '本地档案', Users],
  ['student-accounts', '学生账号', UsersRound],
  ['classes', '班级课程', BookOpen],
  ['staff', '校区员工', Shield],
  ['data', '数据管理', DatabaseBackup],
] as const
function fmt(value: unknown) {
  return Number(value || 0).toLocaleString()
}
function date(value: unknown) {
  if (!value) return '—'
  try {
    return new Date(String(value)).toLocaleString('zh-CN', {
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return String(value)
  }
}
function Notice({ message, onClose }: { message: string; onClose: () => void }) {
  return message ? (
    <div className="pointer-events-none fixed right-5 top-5 z-[70] flex max-w-sm items-start gap-3 rounded-xl border border-[var(--border)] bg-[var(--card)] p-4 shadow-xl">
      <span className="mt-1 h-2 w-2 rounded-full bg-[var(--primary)]" />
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
function Header({
  title,
  subtitle,
  onRefresh,
  onMenu,
  loading,
}: {
  title: string
  subtitle: string
  onRefresh: () => void
  onMenu: () => void
  loading: boolean
}) {
  return (
    <header className="z-30 flex min-h-16 shrink-0 items-center gap-2 border-b border-[var(--border)] bg-[var(--background)]/90 px-3 py-2 backdrop-blur sm:gap-3 sm:px-5 md:px-8">
      <button
        onClick={onMenu}
        className="rounded-lg p-2 hover:bg-[var(--muted)] lg:hidden"
        aria-label="打开导航"
      >
        <Menu size={18} />
      </button>
      <div className="min-w-0 flex-1">
        <p className="truncate text-[10px] text-[var(--muted-foreground)] sm:text-xs">校区工作台</p>
        <h1 className="truncate text-base font-semibold sm:text-lg">{title}</h1>
      </div>
      <p className="hidden text-xs text-[var(--muted-foreground)] md:block">{subtitle}</p>
      <Button
        variant="secondary"
        onClick={onRefresh}
        disabled={loading}
        className="h-9 px-2.5 sm:px-4"
      >
        <RefreshCw size={15} className={loading ? 'animate-spin' : ''} />
        <span className="hidden sm:inline">刷新</span>
      </Button>
    </header>
  )
}
export default function CampusConsole() {
  const scrollRef = useRef<HTMLElement | null>(null)
  const [hydrated, setHydrated] = useState(false)
  const [logged, setLogged] = useState(false)
  const [mobileViewport, setMobileViewport] = useState(false)
  const [login, setLogin] = useState({
    username: '',
    password: '',
    device_code: 'campus-device-1',
    device_name: '',
  })
  const [page, setPage] = useState<Page>('home')
  const [mobile, setMobile] = useState(false)
  const [notice, setNotice] = useState('')
  const [loading, setLoading] = useState(false)
  const [dashboard, setDashboard] = useState<Record<string, any>>({})
  const [students, setStudents] = useState<Student[]>([])
  const [classes, setClasses] = useState<CampusClass[]>([])
  const [staff, setStaff] = useState<any[]>([])
  const [studentAccounts, setStudentAccounts] = useState<any[]>([])
  const [ledger, setLedger] = useState<any[]>([])
  const [catalog, setCatalog] = useState<Record<string, any>>({ features: [], models: [] })
  const [modal, setModal] = useState<string | null>(null)
  const [selected, setSelected] = useState<any>()
  async function load() {
    if (!campusToken.get()) return
    setLoading(true)
    try {
      const [d, l, s, cat] = await Promise.all([
        commercialClient('/dashboard'),
        commercialClient('/ledger'),
        commercialClient('/staff'),
        commercialClient('/catalog'),
      ])
      const accounts =
        d.user?.role === 'campus_admin' || d.user?.role === 'academic'
          ? await commercialClient('/students')
          : []
      setDashboard(d)
      setLedger(l)
      setStaff(s)
      setStudentAccounts(accounts)
      setCatalog(cat)
      setStudents(await localCampusDB.students())
      setClasses(await localCampusDB.classes())
    } catch (e) {
      setNotice(e instanceof Error ? e.message : '加载失败')
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => {
    setLogged(Boolean(campusToken.get()))
    setHydrated(true)
  }, [])
  useEffect(() => {
    if (hydrated && logged) void load()
  }, [hydrated, logged])
  useEffect(() => {
    const update = () => setMobileViewport(window.innerWidth < 1024)
    update()
    window.addEventListener('resize', update)
    return () => window.removeEventListener('resize', update)
  }, [])
  async function loginSubmit(e: React.FormEvent) {
    e.preventDefault()
    try {
      const result = await campusLogin(login)
      campusToken.set(result.token)
      setLogged(true)
      setNotice('')
    } catch (e) {
      setNotice(e instanceof Error ? e.message : '登录失败')
    }
  }
  useEffect(() => {
    scrollRef.current?.scrollTo({ top: 0, behavior: 'auto' })
  }, [page])
  if (!hydrated)
    return (
      <main className="flex h-dvh items-center justify-center bg-[var(--background)]">
        <div className="h-8 w-8 animate-spin rounded-full border-2 border-[var(--border)] border-t-[var(--primary)]" />
      </main>
    )
  if (!logged)
    return <Login form={login} setForm={setLogin} submit={loginSubmit} message={notice} />
  const title = nav.find(x => x[0] === page)?.[1] || '工作台'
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
        className={cn(
          'fixed inset-y-0 left-0 z-50 flex w-64 flex-col border-r border-[var(--border)] bg-[var(--card)] transition-transform max-lg:pointer-events-none max-lg:-translate-x-full lg:pointer-events-auto',
          mobile && 'max-lg:pointer-events-auto max-lg:translate-x-0'
        )}
        style={{ pointerEvents: mobileViewport && !mobile ? 'none' : 'auto' }}
      >
        <div className="flex h-16 items-center gap-3 border-b border-[var(--border)] px-4">
          <div className="grid h-9 w-9 place-items-center rounded-xl bg-[var(--primary)] text-[var(--primary-foreground)]">
            <BookOpen size={18} />
          </div>
          <div>
            <p className="text-sm font-semibold">{dashboard.campus || '校区'}</p>
            <p className="text-xs text-[var(--muted-foreground)]">
              {dashboard.organization || '机构'}
            </p>
          </div>
          <button onClick={() => setMobile(false)} className="ml-auto rounded-lg p-2 lg:hidden">
            <X size={17} />
          </button>
        </div>
        <div className="flex-1 p-3">
          {nav.map(item => {
            const Icon = item[2]
            return (
              <button
                key={item[0]}
                onClick={() => {
                  setPage(item[0])
                  setMobile(false)
                }}
                className={cn(
                  'mb-1 flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-sm',
                  page === item[0]
                    ? 'bg-[var(--primary)]/10 font-medium text-[var(--primary)]'
                    : 'text-[var(--muted-foreground)] hover:bg-[var(--muted)] hover:text-[var(--foreground)]'
                )}
              >
                <Icon size={17} />
                {item[1]}
              </button>
            )
          })}
        </div>
        <div className="border-t border-[var(--border)] p-3">
          <div className="rounded-xl bg-[var(--muted)] p-3">
            <p className="text-xs font-medium">{dashboard.user?.display_name || '当前员工'}</p>
            <p className="mt-1 text-[10px] text-[var(--muted-foreground)]">
              {dashboard.user?.role || ''}
            </p>
            <button
              onClick={() => {
                campusToken.clear()
                setLogged(false)
              }}
              className="mt-3 flex items-center gap-2 text-xs text-[var(--muted-foreground)] hover:text-[var(--foreground)]"
            >
              <LogOut size={14} />
              退出登录
            </button>
          </div>
        </div>
      </aside>
      <div className="flex h-dvh min-w-0 flex-col overflow-hidden lg:pl-64">
        <Header
          title={title}
          subtitle={`可用余额 ${fmt(dashboard.available)} 点`}
          onRefresh={() => void load()}
          onMenu={() => setMobile(true)}
          loading={loading}
        />
        <main ref={scrollRef} className="min-h-0 min-w-0 flex-1 overflow-y-auto overscroll-contain">
          <div className="mx-auto min-w-0 max-w-[1500px] p-3 pb-20 sm:p-5 sm:pb-20 md:p-8 md:pb-20">
            {page === 'home' && (
              <Home
                dashboard={dashboard}
                students={students}
                classes={classes}
                ledger={ledger}
                go={setPage}
                createStudent={() => {
                  setSelected(undefined)
                  setModal('student')
                }}
              />
            )}
            {page === 'student-accounts' && (
              <StudentAccounts
                rows={studentAccounts}
                canManage={
                  dashboard.user?.role === 'campus_admin' || dashboard.user?.role === 'academic'
                }
                create={() => { setSelected(undefined); setModal('student-account') }}
                edit={row => { setSelected(row); setModal('student-account') }}
                remove={async row => {
                  if (!window.confirm(`确认彻底删除学生账号“${row.display_name}”？该学生的学习记录、测评结果和教材选择会一并删除，且无法恢复。`)) return
                  try { const result = await commercialClient(`/students/${row.id}`, { method: 'DELETE' }); setNotice(result.message || '学生账号已删除'); await load() }
                  catch (e) { setNotice(e instanceof Error ? e.message : '删除失败') }
                }}
                refresh={load}
              />
            )}{' '}
            {page === 'students' && (
              <Students
                rows={students}
                classes={classes}
                create={() => {
                  setSelected(undefined)
                  setModal('student')
                }}
                edit={row => {
                  setSelected(row)
                  setModal('student')
                }}
                remove={async id => {
                  if (!window.confirm('确认删除这名学生的本地档案？此操作无法撤销。')) return
                  await localCampusDB.deleteStudent(id)
                  await load()
                }}
              />
            )}
            {page === 'classes' && (
              <Classes
                rows={classes}
                create={() => {
                  setSelected(undefined)
                  setModal('class')
                }}
                edit={row => {
                  setSelected(row)
                  setModal('class')
                }}
                remove={async id => {
                  if (!window.confirm('确认删除这个班级？学生档案不会被删除。')) return
                  await localCampusDB.deleteClass(id)
                  await load()
                }}
              />
            )}
            {page === 'staff' && (
              <Staff
                rows={staff}
                canManage={
                  dashboard.user?.role === 'campus_admin' || dashboard.user?.role === 'academic'
                }
                onCreate={() => setModal('staff')}
                remove={async id => {
                  if (!window.confirm('确认停用这个员工账号？')) return
                  try {
                    await commercialClient(`/staff/${id}`, { method: 'DELETE' })
                    await load()
                  } catch (e) {
                    setNotice(e instanceof Error ? e.message : '停用失败')
                  }
                }}
              />
            )}{' '}
            {page === 'ai' && (
              <AI
                students={students}
                catalog={catalog}
                balance={dashboard.available}
                onUsage={load}
                notify={setNotice}
              />
            )}{' '}
            {page === 'data' && <DataPage reload={load} notify={setNotice} />}
          </div>
        </main>
      </div>
      {modal === 'student' && (
        <StudentModal
          data={selected}
          classes={classes}
          close={() => setModal(null)}
          save={async row => {
            await localCampusDB.saveStudent(row)
            setModal(null)
            await load()
          }}
        />
      )}
      {modal === 'class' && (
        <ClassModal
          data={selected}
          close={() => setModal(null)}
          save={async row => {
            await localCampusDB.saveClass(row)
            setModal(null)
            await load()
          }}
        />
      )}
      {modal === 'student-account' && (
        <StudentAccountModal
          data={selected}
          close={() => setModal(null)}
          save={async body => {
            try {
              await commercialClient(selected ? `/students/${selected.id}` : '/students', {
                method: selected ? 'PUT' : 'POST',
                body: JSON.stringify({
                  ...body,
                  campus_id: dashboard.campus_id,
                  daily_limit: Number(body.daily_limit),
                }),
              })
              setModal(null)
              setSelected(undefined)
              await load()
              setNotice(selected ? '学生资料已修改' : '学生账号已创建')
            } catch (e) {
              setNotice(e instanceof Error ? e.message : '创建失败')
            }
          }}
        />
      )}{' '}
      {modal === 'staff' && (
        <StaffModal
          close={() => setModal(null)}
          save={async body => {
            try {
              await commercialClient('/staff', {
                method: 'POST',
                body: JSON.stringify({
                  ...body,
                  campus_id: dashboard.campus_id,
                  daily_limit: Number(body.daily_limit),
                }),
              })
              setModal(null)
              await load()
            } catch (e) {
              setNotice(e instanceof Error ? e.message : '创建失败')
            }
          }}
        />
      )}
    </div>
  )
}
function Login({
  form,
  setForm,
  submit,
  message,
}: {
  form: any
  setForm: (v: any) => void
  submit: (e: React.FormEvent) => void
  message: string
}) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-[var(--background)] p-5">
      <div className="grid w-full max-w-4xl overflow-hidden rounded-3xl border border-[var(--border)] bg-[var(--card)] shadow-2xl md:grid-cols-[1.1fr_.9fr]">
        <div className="hidden bg-[var(--primary)] p-10 text-[var(--primary-foreground)] md:block">
          <div className="flex h-full flex-col justify-between">
            <div>
              <div className="grid h-12 w-12 place-items-center rounded-2xl bg-white/15">
                <BookOpen size={23} />
              </div>
              <p className="mt-8 text-sm opacity-75">ailearning Campus</p>
              <h1 className="mt-3 text-3xl font-semibold leading-tight">
                让门店老师，把更多时间用在学生身上。
              </h1>
              <p className="mt-4 max-w-sm text-sm leading-6 opacity-75">
                学生和班级资料保存在本地，AI 服务按校区点数统一管理。
              </p>
            </div>
            <p className="text-xs opacity-60">请使用平台创建的校区员工账号登录。</p>
          </div>
        </div>
        <form onSubmit={submit} className="p-7 md:p-10">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[var(--primary)]">
            校区客户端
          </p>
          <h2 className="mt-2 text-2xl font-semibold">登录工作台</h2>
          <p className="mt-2 text-sm text-[var(--muted-foreground)]">
            第一次登录需要绑定当前设备。
          </p>
          <div className="mt-7 grid gap-4">
            <Field
              label="员工账号"
              value={form.username}
              onChange={e => setForm({ ...form, username: e.target.value })}
              required
            />
            <Field
              label="密码"
              type="password"
              value={form.password}
              onChange={e => setForm({ ...form, password: e.target.value })}
              required
            />
            <Field
              label="设备编号"
              hint="同一台电脑请保持编号不变。"
              value={form.device_code}
              onChange={e => setForm({ ...form, device_code: e.target.value })}
              required
            />
            <Field
              label="设备名称"
              placeholder="例如：前台电脑"
              value={form.device_name}
              onChange={e => setForm({ ...form, device_name: e.target.value })}
            />
            <Button type="submit">进入校区工作台</Button>
            {message && <p className="text-sm text-red-500">{message}</p>}
          </div>
        </form>
      </div>
    </main>
  )
}
function Home({
  dashboard,
  students,
  classes,
  ledger,
  go,
  createStudent,
}: {
  dashboard: any
  students: Student[]
  classes: CampusClass[]
  ledger: any[]
  go: (p: Page) => void
  createStudent: () => void
}) {
  return (
    <>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm text-[var(--muted-foreground)]">
            {new Date().toLocaleDateString('zh-CN', {
              weekday: 'long',
              month: 'long',
              day: 'numeric',
            })}
          </p>
          <h2 className="mt-1 text-2xl font-semibold">
            早上好，{dashboard.user?.display_name || '老师'}
          </h2>
          <p className="mt-1 text-sm text-[var(--muted-foreground)]">今天继续管理学生和课程吧。</p>
        </div>
        <Button onClick={createStudent}>
          <Plus size={16} />
          登记学生
        </Button>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Metric
          label="可用点数"
          value={fmt(dashboard.available)}
          detail={`总余额 ${fmt(dashboard.balance)} 点`}
          icon={WalletCards}
          tone="positive"
        />
        <Metric label="本地学生" value={students.length} detail="保存在当前设备" icon={Users} />
        <Metric label="班级课程" value={classes.length} detail="当前校区数据" icon={BookOpen} />
        <Metric
          label="今日消耗"
          value={fmt(dashboard.today?.points)}
          detail={`${dashboard.today?.requests || 0} 次 AI 调用`}
          icon={Activity}
        />
      </div>
      <div className="mt-6 grid gap-5 xl:grid-cols-[1.3fr_1fr]">
        <section className={surface + ' p-5'}>
          <div className="mb-5 flex items-center justify-between">
            <div>
              <h3 className="font-semibold">开始工作</h3>
              <p className="mt-1 text-xs text-[var(--muted-foreground)]">常用操作</p>
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <Quick
              icon={Users}
              title="登记学生"
              description="建立本地学生档案"
              onClick={createStudent}
            />
            <Quick
              icon={UsersRound}
              title="管理学生账号"
              description="创建学生登录和分配额度"
              onClick={() => go('student-accounts')}
            />
            <Quick
              icon={BookOpen}
              title="管理班级"
              description="维护课程和授课老师"
              onClick={() => go('classes')}
            />
            <Quick
              icon={DatabaseBackup}
              title="备份数据"
              description="导出当前校区资料"
              onClick={() => go('data')}
            />
          </div>
        </section>
        <section className={surface + ' p-5'}>
          <div className="flex items-center justify-between">
            <div>
              <h3 className="font-semibold">最近消费</h3>
              <p className="mt-1 text-xs text-[var(--muted-foreground)]">机构钱包流水</p>
            </div>
            <button onClick={() => go('data')} className="text-sm text-[var(--primary)]">
              查看
            </button>
          </div>
          {ledger.length ? (
            <div className="mt-4 space-y-1">
              {ledger.slice(0, 5).map(x => (
                <div
                  key={x.id}
                  className="flex items-center gap-3 rounded-xl px-2 py-3 hover:bg-[var(--muted)]"
                >
                  <div className="grid h-8 w-8 place-items-center rounded-lg bg-blue-500/10 text-blue-600">
                    <WalletCards size={15} />
                  </div>
                  <div className="flex-1">
                    <p className="text-sm">{x.description || x.type}</p>
                    <p className="text-xs text-[var(--muted-foreground)]">{date(x.created_at)}</p>
                  </div>
                  <b className="text-sm">{fmt(x.amount)}</b>
                </div>
              ))}
            </div>
          ) : (
            <p className="mt-6 text-sm text-[var(--muted-foreground)]">还没有消费记录。</p>
          )}
        </section>
      </div>
    </>
  )
}
function Quick({
  icon: Icon,
  title,
  description,
  onClick,
}: {
  icon: React.ComponentType<{ size?: number }>
  title: string
  description: string
  onClick: () => void
}) {
  return (
    <button
      onClick={onClick}
      className="flex items-center gap-3 rounded-2xl border border-[var(--border)] p-4 text-left transition hover:-translate-y-0.5 hover:border-[var(--primary)] hover:shadow-md"
    >
      <span className="grid h-10 w-10 place-items-center rounded-xl bg-[var(--primary)]/10 text-[var(--primary)]">
        <Icon size={18} />
      </span>
      <span>
        <b className="block text-sm">{title}</b>
        <small className="mt-1 block text-xs text-[var(--muted-foreground)]">{description}</small>
      </span>
    </button>
  )
}
function Students({
  rows,
  classes,
  create,
  edit,
  remove,
}: {
  rows: Student[]
  classes: CampusClass[]
  create: () => void
  edit: (row: Student) => void
  remove: (id: string) => Promise<void>
}) {
  const [q, setQ] = useState('')
  const [grade, setGrade] = useState('')
  const list = rows.filter(
    x =>
      (!q ||
        [x.name, x.studentNo, x.school, x.teacher]
          .join(' ')
          .toLowerCase()
          .includes(q.toLowerCase())) &&
      (!grade || x.grade === grade)
  )
  const grades = Array.from(new Set(rows.map(x => x.grade).filter(Boolean)))
  return (
    <>
      <Head
        eyebrow="学生管理"
        title="学生档案"
        description="学生资料保存在本地设备，按校区自行管理。"
        action={
          <Button onClick={create}>
            <Plus size={16} />
            登记学生
          </Button>
        }
      />
      <section className={surface + ' overflow-hidden'}>
        <div className="flex flex-wrap items-center gap-3 border-b border-[var(--border)] p-4">
          <div className="w-full max-w-sm">
            <SearchBox value={q} onChange={setQ} placeholder="搜索姓名、学号、学校或老师" />
          </div>
          <select
            className={cn(control, 'w-auto')}
            value={grade}
            onChange={e => setGrade(e.target.value)}
          >
            <option value="">全部年级</option>
            {grades.map(x => (
              <option key={x}>{x}</option>
            ))}
          </select>
          <Badge tone="info">{list.length} 名学生</Badge>
        </div>
        {list.length ? (
          <div className="overflow-auto">
            <table className="w-full min-w-[920px] text-left text-sm">
              <thead className="bg-[var(--muted)]/60 text-xs text-[var(--muted-foreground)]">
                <tr>
                  {['学生', '年级/学校', '负责老师', '班级', '联系方式', '操作'].map(x => (
                    <th key={x} className="px-5 py-3 font-medium">
                      {x}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {list.map(x => (
                  <tr
                    key={x.id}
                    className="border-t border-[var(--border)] hover:bg-[var(--muted)]/40"
                  >
                    <td className="px-5 py-4">
                      <p className="font-medium">{x.name}</p>
                      <p className="text-xs text-[var(--muted-foreground)]">
                        {x.studentNo || '未填写学号'}
                      </p>
                    </td>
                    <td className="px-5 py-4">
                      {x.grade || '—'}
                      <p className="text-xs text-[var(--muted-foreground)]">{x.school || '—'}</p>
                    </td>
                    <td className="px-5 py-4">{x.teacher || '—'}</td>
                    <td className="px-5 py-4">
                      {classes.find(c => c.id === x.classId)?.name || '未分班'}
                    </td>
                    <td className="px-5 py-4">{x.phone || '—'}</td>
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
                          className="h-8 px-2 text-xs text-red-500"
                          onClick={() => void remove(x.id)}
                        >
                          删除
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
              title="还没有学生档案"
              description="登记学生后，可以分配班级、老师并用于 AI 学习服务。"
              action={
                <Button onClick={create}>
                  <Plus size={15} />
                  登记学生
                </Button>
              }
            />
          </div>
        )}
      </section>
    </>
  )
}
function Classes({
  rows,
  create,
  edit,
  remove,
}: {
  rows: CampusClass[]
  create: () => void
  edit: (row: CampusClass) => void
  remove: (id: string) => Promise<void>
}) {
  return (
    <>
      <Head
        eyebrow="课程管理"
        title="班级与课程"
        description="把学生组织到班级，方便老师后续使用 AI。"
        action={
          <Button onClick={create}>
            <Plus size={16} />
            新增班级
          </Button>
        }
      />
      {rows.length ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {rows.map(x => (
            <article key={x.id} className={surface + ' p-5'}>
              <div className="flex items-start justify-between">
                <div>
                  <Badge tone="info">{x.grade || '未设置年级'}</Badge>
                  <h3 className="mt-3 text-lg font-semibold">{x.name}</h3>
                </div>
                <BookOpen size={19} className="text-[var(--primary)]" />
              </div>
              <dl className="mt-5 space-y-2 text-sm">
                <div className="flex justify-between">
                  <dt className="text-[var(--muted-foreground)]">科目</dt>
                  <dd>{x.subject || '—'}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-[var(--muted-foreground)]">授课老师</dt>
                  <dd>{x.teacher || '—'}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-[var(--muted-foreground)]">上课时间</dt>
                  <dd>{x.schedule || '—'}</dd>
                </div>
              </dl>
              <div className="mt-5 flex gap-2 border-t border-[var(--border)] pt-4">
                <Button variant="secondary" className="h-8 flex-1 text-xs" onClick={() => edit(x)}>
                  编辑班级
                </Button>
                <Button
                  variant="ghost"
                  className="h-8 px-2 text-xs text-red-500"
                  onClick={() => void remove(x.id)}
                >
                  删除
                </Button>
              </div>
            </article>
          ))}
        </div>
      ) : (
        <div className={surface + ' p-6'}>
          <Empty
            title="还没有班级"
            description="先创建班级，再把学生分配进去。"
            action={
              <Button onClick={create}>
                <Plus size={15} />
                新增班级
              </Button>
            }
          />
        </div>
      )}
    </>
  )
}
function Staff({
  rows,
  canManage,
  onCreate,
  remove,
}: {
  rows: any[]
  canManage: boolean
  onCreate: () => void
  remove: (id: string) => Promise<void>
}) {
  return (
    <>
      <Head
        eyebrow="校区管理"
        title="校区员工"
        description="老师和教务使用独立账号登录，权限由校区管理员维护。"
        action={
          canManage ? (
            <Button onClick={onCreate}>
              <Plus size={16} />
              添加员工
            </Button>
          ) : undefined
        }
      />
      <section className={surface + ' overflow-hidden'}>
        {rows.length ? (
          <div className="overflow-auto">
            <table className="w-full min-w-[750px] text-left text-sm">
              <thead className="bg-[var(--muted)]/60 text-xs text-[var(--muted-foreground)]">
                <tr>
                  {['姓名', '登录账号', '角色', '每日上限', '状态', '操作'].map(x => (
                    <th key={x} className="px-5 py-3 font-medium">
                      {x}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map(x => (
                  <tr key={x.id} className="border-t border-[var(--border)]">
                    <td className="px-5 py-4 font-medium">{x.display_name}</td>
                    <td className="px-5 py-4">{x.username}</td>
                    <td className="px-5 py-4">
                      <Badge>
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
                      <Badge tone={x.status === 'active' ? 'success' : 'danger'}>
                        {x.status === 'active' ? '正常' : '已停用'}
                      </Badge>
                    </td>
                    <td className="px-5 py-4">
                      {canManage && x.status === 'active' && (
                        <Button
                          variant="ghost"
                          className="h-8 px-2 text-xs text-red-500"
                          onClick={() => void remove(x.id)}
                        >
                          停用
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-6">
            <Empty
              title="还没有员工"
              description="校区管理员可以添加老师和教务账号。"
              action={
                canManage && (
                  <Button onClick={onCreate}>
                    <Plus size={15} />
                    添加员工
                  </Button>
                )
              }
            />
          </div>
        )}
      </section>
    </>
  )
}
function AI({
  students,
  catalog,
  balance,
  onUsage,
  notify,
}: {
  students: Student[]
  catalog: Record<string, any>
  balance: unknown
  onUsage: () => Promise<void>
  notify: (message: string) => void
}) {
  const availableFeatures: any[] = (catalog.features || []).filter((item: any) => item.available)
  const limits: any[] = (catalog.ai_feature_limits || []).filter((item: any) => item.enabled)
  const [feature, setFeature] = useState('chat')
  const [studentId, setStudentId] = useState('')
  const [prompt, setPrompt] = useState('')
  const [messages, setMessages] = useState<any[]>([])
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (availableFeatures.length && !availableFeatures.some(item => item.code === feature))
      setFeature(availableFeatures[0].code)
  }, [catalog, feature])
  const current = availableFeatures.find(item => item.code === feature)
  const hints: Record<string, string> = {
    chat: '直接描述你想解决的问题',
    essay_review: '粘贴学生作文并说明年级',
    exam_analysis: '粘贴题目或错题内容',
    learning_report: '生成学生阶段性学习建议',
  }
  async function ask() {
    if (!prompt.trim() || busy) return
    if (!current?.model) {
      notify('管理员尚未给该功能指定模型')
      return
    }
    setBusy(true)
    const text = prompt.trim()
    const context = studentId ? students.find(x => x.id === studentId) : undefined
    const next = [...messages, { role: 'user', content: text }]
    setPrompt('')
    setMessages(next)
    try {
      const result = await commercialClient('/ai/chat', {
        method: 'POST',
        body: JSON.stringify({
          request_id: crypto.randomUUID(),
          model: current.model,
          feature_code: feature,
          messages: [
            ...(context
              ? [
                  {
                    role: 'system',
                    content: `当前学生：${context.name}，年级：${context.grade}，负责老师：${context.teacher}`,
                  },
                ]
              : []),
            ...next,
          ],
          max_tokens: 2048,
        }),
      })
      setMessages([
        ...next,
        {
          role: 'assistant',
          content: result.choices?.[0]?.message?.content || '没有返回内容',
          usage: result.usage,
          model: result.model,
        },
      ])
      await onUsage()
    } catch (e) {
      notify(e instanceof Error ? e.message : 'AI 调用失败')
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <Head
        eyebrow="AI 服务"
        title="AI 工作台"
        description="模型由平台管理员统一指定，老师只需要选择业务功能和学生。"
      />
      <section className={surface + ' mb-5 overflow-hidden'}>
        <div className="border-b border-[var(--border)] p-5">
          <h3 className="font-semibold">AI 功能消耗参考</h3>
          <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">
            此表用于机构分配学生额度和内部核算，学生端不会看到点数。实际消耗以平台结算记录为准。
          </p>
        </div>
        {limits.length ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[680px] text-left text-sm">
              <thead>
                <tr className="text-xs text-[var(--muted-foreground)]">
                  <th className="px-5 py-3">功能</th>
                  <th className="px-5 py-3">最小消耗</th>
                  <th className="px-5 py-3">最大消耗</th>
                  <th className="px-5 py-3">使用说明</th>
                </tr>
              </thead>
              <tbody>
                {limits.map(item => (
                  <tr key={item.code} className="border-t border-[var(--border)]">
                    <td className="px-5 py-3 font-medium">{item.name}</td>
                    <td className="px-5 py-3">{item.min_points} 点</td>
                    <td className="px-5 py-3">{item.max_points} 点</td>
                    <td className="px-5 py-3 text-xs text-[var(--muted-foreground)]">
                      {item.note || '按实际输入和输出长度结算'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-5 text-sm text-[var(--muted-foreground)]">
            平台暂未发布 AI 功能消耗标准。
          </div>
        )}
      </section>
      {availableFeatures.length ? (
        <div className="grid min-w-0 gap-5 xl:grid-cols-[280px_minmax(0,1fr)]">
          <aside className={surface + ' min-w-0 p-4'}>
            <h3 className="font-semibold">选择服务</h3>
            <div className="mt-4 space-y-2">
              {availableFeatures.map(item => (
                <button
                  key={item.code}
                  onClick={() => setFeature(item.code)}
                  className={cn(
                    'w-full min-w-0 rounded-xl p-3 text-left',
                    feature === item.code
                      ? 'bg-[var(--primary)]/10 text-[var(--primary)]'
                      : 'hover:bg-[var(--muted)]'
                  )}
                >
                  <b className="block truncate text-sm">{item.name}</b>
                  <span className="mt-1 block text-xs leading-5 text-[var(--muted-foreground)]">
                    {hints[item.code] || '使用平台配置的 AI 服务'}
                  </span>
                  <span
                    className="mt-2 block truncate text-[10px] text-[var(--muted-foreground)]"
                    title={item.model}
                  >
                    模型：{item.model}
                  </span>
                </button>
              ))}
            </div>
            <div className="mt-5 border-t border-[var(--border)] pt-5">
              <label className="grid gap-1.5 text-xs font-medium">
                关联学生
                <select
                  className={control}
                  value={studentId}
                  onChange={e => setStudentId(e.target.value)}
                >
                  <option value="">不关联</option>
                  {students.map(x => (
                    <option key={x.id} value={x.id}>
                      {x.name} · {x.grade}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </aside>
          <section
            className={
              surface + ' flex min-h-[520px] min-w-0 flex-col overflow-hidden sm:min-h-[580px]'
            }
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] px-4 py-3 sm:px-5 sm:py-4">
              <div className="min-w-0">
                <h3 className="truncate font-semibold">{current?.name}</h3>
                <p className="truncate text-xs text-[var(--muted-foreground)]">
                  关联：{students.find(x => x.id === studentId)?.name || '未选择学生'}
                </p>
              </div>
              <div className="flex max-w-full flex-wrap gap-2">
                <Badge tone="info">余额 {fmt(balance)} 点</Badge>
                <Badge>{current?.model}</Badge>
              </div>
            </div>
            <div className="flex-1 space-y-4 overflow-y-auto overflow-x-hidden p-3 sm:p-5">
              {messages.length ? (
                messages.map((m, i) => (
                  <div
                    key={i}
                    className={cn(
                      'max-w-[94%] overflow-hidden rounded-2xl p-3 text-sm leading-6 sm:max-w-[88%] sm:p-4',
                      m.role === 'user' ? 'ml-auto bg-[var(--primary)]/10' : 'bg-[var(--muted)]'
                    )}
                  >
                    <p className="whitespace-pre-wrap break-words">{m.content}</p>
                    {m.usage && (
                      <p className="mt-3 border-t border-[var(--border)] pt-2 text-xs text-[var(--muted-foreground)]">
                        模型 {m.model || current?.model} · 消耗 {m.usage.points} 点 · 剩余{' '}
                        {m.usage.balance} 点
                      </p>
                    )}
                  </div>
                ))
              ) : (
                <div className="flex h-full min-h-[300px] flex-col items-center justify-center px-4 text-center">
                  <div className="grid h-14 w-14 place-items-center rounded-2xl bg-[var(--primary)]/10 text-[var(--primary)]">
                    <MessageSquare size={24} />
                  </div>
                  <h3 className="mt-4 font-semibold">准备开始</h3>
                  <p className="mt-1 max-w-sm text-sm text-[var(--muted-foreground)]">
                    选择业务功能和学生后输入内容，平台会自动使用管理员指定的模型。
                  </p>
                </div>
              )}
            </div>
            <div className="border-t border-[var(--border)] p-3 sm:p-4">
              <div className="flex flex-col gap-2 sm:flex-row sm:gap-3">
                <textarea
                  className={cn(control, 'min-h-20 min-w-0 flex-1 resize-none py-3 sm:min-h-14')}
                  placeholder="输入内容，Enter 发送，Shift+Enter 换行"
                  value={prompt}
                  onChange={e => setPrompt(e.target.value)}
                  onKeyDown={e => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault()
                      void ask()
                    }
                  }}
                />
                <Button
                  onClick={() => void ask()}
                  disabled={busy || !prompt.trim()}
                  className="h-11 w-full px-5 sm:h-14 sm:w-auto"
                >
                  <Send size={17} />
                  {busy ? '处理中' : '发送'}
                </Button>
              </div>
            </div>
          </section>
        </div>
      ) : (
        <section className={surface + ' p-6'}>
          <Empty
            title="暂无可用 AI 功能"
            description="请联系平台管理员同步模型、启用模型并给业务功能指定模型。"
          />
        </section>
      )}
    </>
  )
}
function DataPage({
  reload,
  notify,
}: {
  reload: () => Promise<void>
  notify: (message: string) => void
}) {
  async function backup() {
    const data = await localCampusDB.backup()
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
    )
    const a = document.createElement('a')
    a.href = url
    a.download = `校区数据备份-${new Date().toISOString().slice(0, 10)}.json`
    a.click()
    URL.revokeObjectURL(url)
    notify('备份文件已导出')
  }
  async function restore(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    if (!file) return
    try {
      const data = JSON.parse(await file.text())
      await localCampusDB.restore(data)
      await reload()
      notify('数据导入完成')
    } catch {
      notify('备份文件格式不正确')
    }
    e.target.value = ''
  }
  return (
    <>
      <Head
        eyebrow="本地数据"
        title="数据管理"
        description="学生和班级资料保存在当前设备，请建立固定备份制度。"
      />
      <div className="grid gap-5 md:grid-cols-2">
        <section className={surface + ' p-6'}>
          <div className="grid h-11 w-11 place-items-center rounded-xl bg-blue-500/10 text-blue-600">
            <DatabaseBackup size={20} />
          </div>
          <h3 className="mt-5 text-lg font-semibold">导出完整备份</h3>
          <p className="mt-2 text-sm leading-6 text-[var(--muted-foreground)]">
            导出当前设备上的学生和班级资料。建议每天营业结束后备份到独立磁盘或网盘。
          </p>
          <Button className="mt-5" onClick={() => void backup()}>
            <DatabaseBackup size={16} />
            导出 JSON 备份
          </Button>
        </section>
        <section className={surface + ' p-6'}>
          <div className="grid h-11 w-11 place-items-center rounded-xl bg-emerald-500/10 text-emerald-600">
            <Upload size={20} />
          </div>
          <h3 className="mt-5 text-lg font-semibold">恢复数据</h3>
          <p className="mt-2 text-sm leading-6 text-[var(--muted-foreground)]">
            从其他电脑迁移或系统重装后，可以导入此前导出的完整备份。
          </p>
          <label className="mt-5 inline-flex h-10 cursor-pointer items-center gap-2 rounded-xl bg-[var(--primary)] px-4 text-sm font-medium text-[var(--primary-foreground)]">
            <Upload size={16} />
            选择备份文件
            <input type="file" accept=".json" className="hidden" onChange={restore} />
          </label>
        </section>
      </div>
      <section className={surface + ' mt-5 p-6'}>
        <h3 className="font-semibold">数据安全提醒</h3>
        <div className="mt-4 grid gap-3 md:grid-cols-3">
          <Tip title="不要清理站点数据" text="浏览器清理缓存时不要删除本系统的站点数据。" />
          <Tip title="固定使用同一域名" text="更换域名或端口可能会产生新的本地数据空间。" />
          <Tip title="定期检查备份" text="至少每周测试一次备份文件能否正常恢复。" />
        </div>
      </section>
    </>
  )
}
function Tip({ title, text }: { title: string; text: string }) {
  return (
    <div className="rounded-xl bg-[var(--muted)] p-4">
      <b className="text-sm">{title}</b>
      <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">{text}</p>
    </div>
  )
}
function StudentModal({
  data,
  classes,
  close,
  save,
}: {
  data?: Student
  classes: CampusClass[]
  close: () => void
  save: (row: Student) => Promise<void>
}) {
  const now = new Date().toISOString()
  const [v, setV] = useState<Partial<Student>>(data || {})
  async function submit(e: React.FormEvent) {
    e.preventDefault()
    await save({
      id: v.id || uid('student'),
      studentNo: v.studentNo || '',
      name: v.name || '',
      gender: v.gender || '',
      grade: v.grade || '',
      school: v.school || '',
      phone: v.phone || '',
      guardian: v.guardian || '',
      guardianPhone: v.guardianPhone || '',
      classId: v.classId || '',
      teacher: v.teacher || '',
      tags: v.tags || '',
      notes: v.notes || '',
      createdAt: v.createdAt || now,
      updatedAt: now,
    })
  }
  return (
    <Modal
      title={data ? '编辑学生档案' : '登记学生'}
      description="学生信息只保存在当前设备。"
      onClose={close}
      wide
    >
      <form className="grid gap-4" onSubmit={submit}>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field
            label="学生姓名"
            value={v.name || ''}
            onChange={e => setV({ ...v, name: e.target.value })}
            required
          />
          <Field
            label="学号"
            value={v.studentNo || ''}
            onChange={e => setV({ ...v, studentNo: e.target.value })}
          />
          <GradeSelect value={v.grade || ''} onChange={grade => setV({ ...v, grade })} id="local-student-grade" />
        </div>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field
            label="学校"
            value={v.school || ''}
            onChange={e => setV({ ...v, school: e.target.value })}
          />
          <Field
            label="学生电话"
            value={v.phone || ''}
            onChange={e => setV({ ...v, phone: e.target.value })}
          />
          <Field
            label="负责老师"
            value={v.teacher || ''}
            onChange={e => setV({ ...v, teacher: e.target.value })}
          />
        </div>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field
            label="监护人"
            value={v.guardian || ''}
            onChange={e => setV({ ...v, guardian: e.target.value })}
          />
          <Field
            label="监护人电话"
            value={v.guardianPhone || ''}
            onChange={e => setV({ ...v, guardianPhone: e.target.value })}
          />
          <label className="grid gap-1.5 text-sm">
            <b>所属班级</b>
            <select
              className={control}
              value={v.classId || ''}
              onChange={e => setV({ ...v, classId: e.target.value })}
            >
              <option value="">暂不分班</option>
              {classes.map(x => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <Field
          label="标签"
          placeholder="基础薄弱、重点跟进"
          value={v.tags || ''}
          onChange={e => setV({ ...v, tags: e.target.value })}
        />
        <label className="grid gap-1.5 text-sm">
          <b>备注</b>
          <textarea
            className={cn(control, 'h-24 py-2')}
            value={v.notes || ''}
            onChange={e => setV({ ...v, notes: e.target.value })}
          />
        </label>
        <Actions close={close} label={data ? '保存修改' : '登记学生'} />
      </form>
    </Modal>
  )
}
function ClassModal({
  data,
  close,
  save,
}: {
  data?: CampusClass
  close: () => void
  save: (row: CampusClass) => Promise<void>
}) {
  const now = new Date().toISOString()
  const [v, setV] = useState<Partial<CampusClass>>(data || {})
  async function submit(e: React.FormEvent) {
    e.preventDefault()
    await save({
      id: v.id || uid('class'),
      name: v.name || '',
      grade: v.grade || '',
      subject: v.subject || '',
      teacher: v.teacher || '',
      schedule: v.schedule || '',
      status: v.status || 'active',
      createdAt: v.createdAt || now,
      updatedAt: now,
    })
  }
  return (
    <Modal
      title={data ? '编辑班级' : '新增班级'}
      description="维护年级、科目、老师和上课时间。"
      onClose={close}
    >
      <form className="grid gap-4" onSubmit={submit}>
        <Field
          label="班级名称"
          value={v.name || ''}
          onChange={e => setV({ ...v, name: e.target.value })}
          required
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="年级"
            value={v.grade || ''}
            onChange={e => setV({ ...v, grade: e.target.value })}
          />
          <Field
            label="科目"
            value={v.subject || ''}
            onChange={e => setV({ ...v, subject: e.target.value })}
          />
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="授课老师"
            value={v.teacher || ''}
            onChange={e => setV({ ...v, teacher: e.target.value })}
          />
          <Field
            label="上课时间"
            value={v.schedule || ''}
            onChange={e => setV({ ...v, schedule: e.target.value })}
          />
        </div>
        <Actions close={close} label={data ? '保存修改' : '创建班级'} />
      </form>
    </Modal>
  )
}
function StaffModal({ close, save }: { close: () => void; save: (body: any) => Promise<void> }) {
  const [v, setV] = useState({
    username: '',
    password: '',
    display_name: '',
    role: 'teacher',
    daily_limit: '0',
  })
  return (
    <Modal title="添加校区员工" description="账号创建后可以立即登录当前校区。" onClose={close}>
      <form
        className="grid gap-4"
        onSubmit={e => {
          e.preventDefault()
          void save(v)
        }}
      >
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
              <option value="academic">教务</option>
              <option value="finance">财务</option>
              <option value="campus_admin">校区管理员</option>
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
        <Actions close={close} label="创建账号" />
      </form>
    </Modal>
  )
}
function Actions({ close, label }: { close: () => void; label: string }) {
  return (
    <div className="flex justify-end gap-2 pt-2">
      <Button type="button" variant="secondary" onClick={close}>
        取消
      </Button>
      <Button type="submit">{label}</Button>
    </div>
  )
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

function StudentAccounts({
  rows,
  canManage,
  create,
  edit,
  remove,
  refresh,
}: {
  rows: any[]
  canManage: boolean
  create: () => void
  edit: (row: any) => void
  remove: (row: any) => Promise<void>
  refresh: () => Promise<void>
}) {
  const router = useRouter()
  return (
    <>
      <Head
        eyebrow="学生账号"
        title="学生登录账号"
        description="学生使用这些账号进入学习空间。删除账号会同时清除该学生的学习档案，并释放登录账号和学号。"
        action={
          <div className="flex flex-wrap items-center gap-2">
            {canManage && (
              <Button onClick={create}>
                <Plus size={16} />
                创建学生账号
              </Button>
            )}
            <Badge tone={canManage ? 'success' : 'warning'}>
              {canManage ? '可管理学生账号' : '仅查看权限'}
            </Badge>
          </div>
        }
      />
      <section className={surface + ' overflow-hidden'}>
        {rows.length ? (
          <div className="overflow-auto">
            <table className="w-full min-w-[850px] text-left text-sm">
              <thead className="bg-[var(--muted)]/60 text-xs text-[var(--muted-foreground)]">
                <tr>
                  {['学生', '登录账号', '学号/年级', '每日额度', '状态', '操作'].map(x => (
                    <th key={x} className="px-5 py-3 font-medium">
                      {x}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map(row => (
                  <tr key={row.id} className="border-t border-[var(--border)]">
                    <td className="px-5 py-4">
                      <p className="font-medium">{row.display_name}</p>
                      <p className="text-xs text-[var(--muted-foreground)]">
                        创建于 {date(row.created_at)}
                      </p>
                    </td>
                    <td className="px-5 py-4">{row.username}</td>
                    <td className="px-5 py-4">
                      {row.student_no || '—'}
                      <p className="text-xs text-[var(--muted-foreground)]">{row.grade || '—'}</p>
                    </td>
                    <td className="px-5 py-4">
                      {row.daily_limit ? fmt(row.daily_limit) + ' 点' : '不限'}
                    </td>
                    <td className="px-5 py-4">
                      <Badge tone={row.status === 'active' ? 'success' : 'danger'}>
                        {row.status === 'active' ? '正常' : '已停用'}
                      </Badge>
                    </td>
                    <td className="px-5 py-4">
                      {canManage && row.status === 'active' && <Button variant="ghost" className="mr-2 h-8 px-2 text-xs" onClick={() => edit(row)}>编辑资料</Button>}
                      {canManage && row.status === 'active' && (
                        <Button
                          variant="secondary"
                          className="mr-2 h-8 px-2 text-xs"
                          onClick={async () => {
                            try {
                              await commercialClientEnterStudent(String(row.id))
                              router.push('/student')
                            } catch (e) {
                              window.alert(e instanceof Error ? e.message : '进入学生空间失败')
                            }
                          }}
                        >
                          进入学习
                        </Button>
                      )}
                      {canManage && row.status === 'active' && (
                        <Button
                          variant="ghost"
                          className="h-8 px-2 text-xs text-red-500"
                          onClick={async () => {
                            await remove(row)
                          }}
                        >
                          删除账号
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-6">
            <Empty
              title="还没有学生登录账号"
              description={
                canManage
                  ? '创建账号后，学生可以从学生登录页进入自己的学习空间。'
                  : '当前账号没有创建权限，请让校区管理员或教务登录后创建学生账号。'
              }
              action={
                canManage && (
                  <Button onClick={create}>
                    <Plus size={15} />
                    创建学生账号
                  </Button>
                )
              }
            />
          </div>
        )}
      </section>
    </>
  )
}

function StudentAccountModal({
  data,
  close,
  save,
}: {
  data?: any
  close: () => void
  save: (body: any) => Promise<void>
}) {
  const [v, setV] = useState({ username: data?.username || '', password: '', display_name: data?.display_name || '', student_no: data?.student_no || '', grade: data?.grade || '', daily_limit: String(data?.daily_limit || 0) })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (busy) return
    setError('')
    if (!v.display_name.trim()) {
      setError('请填写学生姓名')
      return
    }
    if (!v.username.trim()) {
      setError('请填写登录账号')
      return
    }
    if (!data && v.password.length < 8) {
      setError('初始密码至少 8 位')
      return
    }
    setBusy(true)
    try {
      const body = {
        ...v,
        username: v.username.trim(),
        display_name: v.display_name.trim(),
        daily_limit: Number(v.daily_limit) || 0,
      }
      if (data && !v.password) delete (body as { password?: string }).password
      await save(body)
    } catch (e) {
      setError(e instanceof Error ? e.message : '创建失败')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal
      title={data ? '编辑学生资料' : '创建学生登录账号'}
      description={data ? '修改学生资料和每日点数上限；如需改密码可填写新密码。' : '学生登录后进入 ailearning 学习空间。'}
      onClose={busy ? () => {} : close}
    >
      <form className="grid gap-4" onSubmit={submit} noValidate>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            id="student-display-name"
            label="学生姓名"
            autoFocus
            value={v.display_name}
            onChange={e => setV({ ...v, display_name: e.target.value })}
            required={!data}
          />
          <Field
            id="student-number"
            label="学生学号"
            hint="留空时系统自动生成；也可填写校区已有学号。"
            value={v.student_no}
            onChange={e => setV({ ...v, student_no: e.target.value })}
          />
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            id="student-username"
            label="登录账号"
            hint="建议使用学号或姓名拼音。"
            value={v.username}
            onChange={e => setV({ ...v, username: e.target.value })}
            readOnly={Boolean(data)}
            required={!data}
          />
          <GradeSelect value={v.grade} onChange={grade => setV({ ...v, grade })} />
        </div>
        <Field
          id="student-password"
          label="初始密码"
          type="password"
          autoComplete="new-password"
          hint="至少 8 位，交给学生首次登录使用。"
          value={v.password}
          onChange={e => setV({ ...v, password: e.target.value })}
          required={!data}
        />
        <Field
          id="student-daily-limit"
          label="每日点数上限"
          hint="0 表示不限，仍受校区预算和机构余额约束。"
          type="number"
          min="0"
          value={v.daily_limit}
          onChange={e => setV({ ...v, daily_limit: e.target.value })}
        />
        {error && (
          <div role="alert" className="rounded-xl bg-red-500/10 p-3 text-sm text-red-600">
            {error}
          </div>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={close} disabled={busy}>
            取消
          </Button>
          <Button type="submit" disabled={busy}>
            {busy ? '正在保存...' : data ? '保存修改' : '创建学生账号'}
          </Button>
        </div>
      </form>
    </Modal>
  )
}
