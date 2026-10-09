"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ArrowRight, BookOpen, CheckCircle2, ClipboardList, GraduationCap, LogOut, Map, MessageCircle, RefreshCw, Rocket, Target, X } from "lucide-react";
import { apiFetch, apiUrl } from "@/lib/api";
import { studentLearningOverview, studentMe } from "@/lib/commercial-api";
import { cn } from "@/features/commercial/components";

type Student = { id:string; display_name:string; student_no:string; grade:string; campus:string; organization:string; materials?: Array<{id:string;name:string;subject:string;term:string}>; initial_assessment_required?: boolean };
type NextStep = { title:string; detail:string; href:string; button:string };

// Four big entries only. Children should not have to read long menus.
const entries = [
  { href:"/student/papers", title:"做测评", detail:"做老师安排的试卷", icon:ClipboardList, color:"bg-violet-100 text-violet-700" },
  { href:"/student/followups", title:"练薄弱点", detail:"系统挑好的题目", icon:Target, color:"bg-amber-100 text-amber-700" },
  { href:"/student/knowledge", title:"知识地图", detail:"看看哪些学会了", icon:Map, color:"bg-emerald-100 text-emerald-700" },
  { href:"/student/learn", title:"问 AI 老师", detail:"不会的题直接问", icon:MessageCircle, color:"bg-sky-100 text-sky-700" },
] as const;

function dateText(value:unknown) { if (!value) return ""; const d = new Date(String(value)); return Number.isNaN(d.getTime()) ? "" : d.toLocaleString("zh-CN", { month:"numeric", day:"numeric", hour:"2-digit", minute:"2-digit" }); }

function activityLabel(type:string) {
  if (type === "initial_assessment") return "摸底测评";
  if (type === "followup") return "薄弱点练习";
  return "学习";
}

function pickNextStep(student:Student, overview:any):NextStep {
  if (!student.materials?.length) return { title:"先选好你的教材", detail:"选好教材后，系统才知道给你出哪些题。", href:"/student/materials", button:"去选教材" };
  if (overview?.first_assessment_required || student.initial_assessment_required) return { title:"做一次摸底测评", detail:"做完后系统会找出你还没掌握的知识点。", href:"/student/papers", button:"开始测评" };
  const ready = overview?.followups?.find((f:any) => f.status === "ready");
  if (ready) return { title:`练一练：${ready.knowledge_point_name}`, detail:"系统已经为这个知识点准备好了题目。", href:"/student/followups", button:"开始练习" };
  if (overview?.followups?.some((f:any) => f.status === "pending")) return { title:"题目正在准备中", detail:"系统正在为你出题，稍等一会儿再刷新。", href:"/student/followups", button:"去看看" };
  return { title:"今天学点新内容", detail:"薄弱点都练完了，可以提前学下一个知识点。", href:"/student/preview", button:"提前学" };
}

export default function StudentHomePage() {
  const router = useRouter();
  const [student, setStudent] = useState<Student>();
  const [overview, setOverview] = useState<any>();
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [notice, setNotice] = useState("");
  const [activeSubject, setActiveSubject] = useState("");

  async function load(silent = false) {
    silent ? setRefreshing(true) : setLoading(true);
    try {
      const [me, learning] = await Promise.all([studentMe(), studentLearningOverview().catch(() => null)]);
      setStudent(me); setOverview(learning);
      if (learning?.units?.length) setActiveSubject(current => current || String(learning.units[0].subject || "综合学习"));
    } catch (error) {
      if (!silent) router.replace("/student/login"); else setNotice(error instanceof Error ? error.message : "刷新失败");
    } finally { silent ? setRefreshing(false) : setLoading(false); }
  }
  useEffect(() => { void load(); }, []);

  async function logout() { await apiFetch(apiUrl("/api/v1/auth/logout"), { method:"POST" }); router.replace("/student/login"); }

  if (loading) return <main className="flex min-h-dvh items-center justify-center bg-slate-50 text-slate-500"><RefreshCw size={20} className="mr-2 animate-spin"/>正在打开学习空间…</main>;
  if (!student) return null;
  const name = student.display_name?.trim() || "同学";
  const next = pickNextStep(student, overview);
  const units:any[] = overview?.units || [];
  const subjects = Array.from(new Set(units.map(unit => String(unit.subject || "综合学习"))));
  const selectedSubject = activeSubject || subjects[0] || "";
  const visibleUnits = units.filter(unit => String(unit.subject || "综合学习") === selectedSubject);
  const subjectProgress = visibleUnits.length ? Math.round(visibleUnits.reduce((total, unit) => total + (Number(unit.progress_percent) || 0), 0) / visibleUnits.length) : 0;
  const subjectFocus = Array.from(new Set(visibleUnits.flatMap(unit => Array.isArray(unit.plan?.focus_points) ? unit.plan.focus_points : []))).slice(0, 4);
  const records:any[] = (overview?.records || []).slice(0, 5);

  return <main className="h-dvh overflow-y-auto bg-slate-50 text-slate-900">
    {notice && <div className="fixed right-3 top-3 z-50 flex items-center gap-2 rounded-xl bg-white p-3 text-sm shadow-lg"><span>{notice}</span><button onClick={() => setNotice("")} aria-label="关闭提示"><X size={15}/></button></div>}

    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-5xl items-center gap-3 px-4">
        <span className="grid h-10 w-10 place-items-center rounded-2xl bg-indigo-600 text-white"><GraduationCap size={20}/></span>
        <div className="min-w-0 flex-1"><b className="block truncate">{name}</b><small className="block truncate text-slate-500">{[student.grade, student.campus].filter(Boolean).join(" · ")}</small></div>
        <Link href="/student/materials" className="hidden items-center gap-1 rounded-xl px-3 py-2 text-sm text-slate-600 hover:bg-slate-100 sm:flex"><BookOpen size={16}/>个人资料</Link>
        <button onClick={() => void load(true)} className="rounded-xl p-2 text-slate-500 hover:bg-slate-100" aria-label="刷新"><RefreshCw size={18} className={refreshing ? "animate-spin" : ""}/></button>
        <button onClick={() => void logout()} className="flex items-center gap-1 rounded-xl px-3 py-2 text-sm text-slate-500 hover:bg-slate-100"><LogOut size={16}/>退出</button>
      </div>
    </header>

    <div className="mx-auto max-w-5xl space-y-8 px-4 pb-16 pt-6">
      <section className="rounded-3xl bg-gradient-to-br from-indigo-600 to-violet-600 p-6 text-white shadow-lg sm:p-8">
        <p className="text-sm text-white/80">{name}，你好！今天要做的是：</p>
        <h1 className="mt-2 text-2xl font-bold sm:text-3xl">{next.title}</h1>
        <p className="mt-2 text-white/85">{next.detail}</p>
        <Link href={next.href} className="mt-6 inline-flex h-14 items-center gap-2 rounded-2xl bg-white px-7 text-lg font-semibold text-indigo-700 shadow hover:bg-indigo-50">{next.button}<ArrowRight size={20}/></Link>
      </section>

      <section>
        <h2 className="mb-3 text-lg font-bold">我想要…</h2>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {entries.map(item => { const Icon = item.icon; return <Link key={item.href} href={item.href} className="flex flex-col items-center rounded-3xl bg-white p-5 text-center shadow-sm ring-1 ring-slate-200 transition hover:-translate-y-0.5 hover:shadow-md">
            <span className={cn("grid h-14 w-14 place-items-center rounded-2xl", item.color)}><Icon size={26}/></span>
            <b className="mt-3 text-base">{item.title}</b>
            <small className="mt-1 text-slate-500">{item.detail}</small>
          </Link>; })}
        </div>
        <Link href="/student/preview" className="mt-3 flex items-center justify-center gap-2 rounded-2xl bg-white py-3 text-sm text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100"><Rocket size={16}/>学得快？去提前学新知识</Link>
      </section>

      {units.length > 0 && <section>
        <div className="flex flex-wrap items-end justify-between gap-3"><div><h2 className="text-lg font-bold">各学科学习情况</h2><p className="mt-1 text-sm text-slate-500">选择学科，查看当前年级的知识掌握情况。</p></div><Link href="/student/materials" className="text-sm text-indigo-600 hover:underline">设置学科教材</Link></div>
        <div className="mt-4 flex gap-2 overflow-x-auto pb-1">{subjects.map(subject => <button key={subject} type="button" onClick={() => setActiveSubject(subject)} className={cn("shrink-0 rounded-xl px-4 py-2 text-sm font-medium", selectedSubject === subject ? "bg-indigo-600 text-white" : "bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100")}>{subject}</button>)}</div>
        <div className="grid gap-3">
          <div className="rounded-3xl bg-white p-5 shadow-sm ring-1 ring-slate-200">
            <div className="flex items-center justify-between gap-3"><div className="min-w-0"><span className="rounded-full bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700">{selectedSubject}</span><b className="mt-2 block truncate">当前年级综合掌握情况</b><small className="mt-1 block text-slate-500">{visibleUnits.map(unit => unit.term || unit.name).join(" / ")}</small></div><span className="text-3xl font-bold text-indigo-600">{subjectProgress}<small className="text-base">%</small></span></div>
            <div className="mt-4 h-3 overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-valuenow={subjectProgress} aria-valuemin={0} aria-valuemax={100}><div className="h-full rounded-full bg-gradient-to-r from-indigo-500 to-violet-500" style={{ width:`${subjectProgress}%` }}/></div>
            <p className="mt-3 text-sm text-slate-600">{subjectFocus.length ? <>当前重点：<b className="text-amber-600">{subjectFocus.join("、")}</b></> : subjectProgress ? "继续保持！" : "完成摸底测评后就能看到掌握情况"}</p>
          </div>
        </div>
      </section>}

      {records.length > 0 && <section>
        <h2 className="mb-3 text-lg font-bold">最近学过</h2>
        <div className="divide-y divide-slate-100 overflow-hidden rounded-3xl bg-white shadow-sm ring-1 ring-slate-200">
          {records.map(record => { const score = Number(record.score) || 0; return <div key={record.id} className="flex items-center gap-3 p-4">
            <span className={cn("grid h-10 w-10 shrink-0 place-items-center rounded-xl", score >= 60 ? "bg-emerald-100 text-emerald-700" : "bg-amber-100 text-amber-700")}><CheckCircle2 size={18}/></span>
            <div className="min-w-0 flex-1"><b className="block truncate text-sm">{record.knowledge_point_name || record.material_name || "综合学习"}</b><small className="text-slate-500">{activityLabel(record.activity_type)} · {dateText(record.created_at)}</small></div>
            <b className={cn("text-lg", score >= 60 ? "text-emerald-600" : "text-amber-600")}>{score}分</b>
          </div>; })}
        </div>
      </section>}

      <footer className="pt-2 text-center text-xs text-slate-400">{student.organization} · {student.campus}</footer>
    </div>
  </main>;
}
