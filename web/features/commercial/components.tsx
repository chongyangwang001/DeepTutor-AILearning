"use client";

import { useState } from "react";
import { X } from "lucide-react";

export type RecordItem = Record<string, any>;
export const cn = (...items: Array<string | false | null | undefined>) => items.filter(Boolean).join(" ");
export const surface = "min-w-0 rounded-2xl border border-[var(--border)] bg-[var(--card)] shadow-[0_12px_40px_rgba(28,24,22,0.04)]";
export const control = "h-10 min-w-0 w-full rounded-xl border border-[var(--input)] bg-[var(--background)] px-3 text-sm text-[var(--foreground)] outline-none transition focus:border-[var(--ring)] focus:ring-4 focus:ring-[var(--ring)]/10";

export function Badge({ children, tone="neutral" }: { children: React.ReactNode; tone?: "neutral"|"success"|"warning"|"danger"|"info" }) {
  const colors={neutral:"bg-[var(--muted)] text-[var(--muted-foreground)]",success:"bg-emerald-500/10 text-emerald-600 dark:text-emerald-300",warning:"bg-amber-500/10 text-amber-700 dark:text-amber-300",danger:"bg-red-500/10 text-red-600 dark:text-red-300",info:"bg-blue-500/10 text-blue-600 dark:text-blue-300"};
  return <span className={cn("inline-flex items-center rounded-full px-2.5 py-1 text-xs font-medium",colors[tone])}>{children}</span>;
}

export function Button({ children, variant="primary", ...props }: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary"|"secondary"|"ghost"|"danger" }) {
  const styles={primary:"bg-[var(--primary)] text-[var(--primary-foreground)] hover:opacity-90",secondary:"border border-[var(--border)] bg-[var(--card)] hover:bg-[var(--muted)]",ghost:"hover:bg-[var(--muted)]",danger:"bg-[var(--destructive)] text-[var(--destructive-foreground)] hover:opacity-90"};
  return <button {...props} type={props.type ?? "button"} className={cn("inline-flex h-10 min-w-0 items-center justify-center gap-2 rounded-xl px-4 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50",styles[variant],props.className)}>{children}</button>;
}

export function Field({ label, hint, id, ...props }: React.InputHTMLAttributes<HTMLInputElement> & { label?: string; hint?: string }) {
  const fieldId = id || (label ? `field-${label.replace(/[^a-zA-Z0-9\u4e00-\u9fff]+/g, "-")}` : undefined);
  return <label className="grid gap-1.5 text-sm" htmlFor={fieldId}><span className="font-medium">{label}</span><input {...props} id={fieldId} className={cn(control,props.className)}/>{hint&&<span className="text-xs text-[var(--muted-foreground)]">{hint}</span>}</label>;
}

export function Modal({ title, description, children, onClose, wide=false }: { title:string;description?:string;children:React.ReactNode;onClose:()=>void;wide?:boolean }) {
  return <div className="fixed inset-0 z-50 flex items-end justify-center overscroll-contain bg-[var(--overlay)] p-0 sm:items-center sm:p-6"><div className={cn("max-h-[95dvh] w-full overflow-x-hidden overflow-y-auto rounded-t-3xl bg-[var(--card)] p-5 shadow-2xl sm:rounded-2xl sm:p-6",wide?"max-w-3xl":"max-w-xl")}><div className="mb-5 flex items-start justify-between gap-4"><div><h2 className="text-lg font-semibold">{title}</h2>{description&&<p className="mt-1 text-sm text-[var(--muted-foreground)]">{description}</p>}</div><button onClick={onClose} className="rounded-lg p-2 hover:bg-[var(--muted)]"><X size={18}/></button></div>{children}</div></div>;
}

export function Metric({ label, value, detail, icon:Icon, tone="default" }: { label:string;value:string|number;detail?:string;icon:React.ComponentType<{size?:number}>;tone?:"default"|"positive"|"warning" }) {
  return <div className={surface+" p-4 sm:p-5"}><div className="flex items-center justify-between"><span className="text-sm text-[var(--muted-foreground)]">{label}</span><span className={cn("rounded-xl p-2",tone==="positive"?"bg-emerald-500/10 text-emerald-600":tone==="warning"?"bg-amber-500/10 text-amber-600":"bg-[var(--muted)] text-[var(--primary)]")}><Icon size={17}/></span></div><p className="mt-4 text-2xl font-semibold tracking-tight">{typeof value==="number"?value.toLocaleString():value}</p>{detail&&<p className="mt-1 text-xs text-[var(--muted-foreground)]">{detail}</p>}</div>;
}

export function Empty({ title, description, action }: { title:string;description:string;action?:React.ReactNode }) { return <div className="flex min-h-44 flex-col items-center justify-center rounded-2xl border border-dashed border-[var(--border)] p-8 text-center"><p className="font-medium">{title}</p><p className="mt-1 max-w-sm text-sm text-[var(--muted-foreground)]">{description}</p>{action&&<div className="mt-4">{action}</div>}</div>; }

export function StatusBadge({ status }: { status:string }) { const map:Record<string,[string,"neutral"|"success"|"warning"|"danger"|"info"]>={active:["正常","success"],disabled:["已停用","danger"],suspended:["已暂停","warning"],closed:["已关闭","neutral"]};const [label,tone]=map[status]||[status,"neutral"];return <Badge tone={tone}>{label}</Badge>; }
