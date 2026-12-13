import { AlertTriangle, CheckCircle2, Info, ShieldAlert, XCircle } from 'lucide-react';

export type BadgeTone = 'pass' | 'fail' | 'warn' | 'info' | 'neutral';

interface StatusBadgeProps {
  tone: BadgeTone;
  label: string;
  className?: string;
}

const TONE_STYLES: Record<BadgeTone, string> = {
  pass: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  fail: 'bg-rose-50 text-rose-800 border-rose-200',
  warn: 'bg-amber-50 text-amber-800 border-amber-200',
  info: 'bg-sky-50 text-sky-800 border-sky-200',
  neutral: 'bg-stone-100 text-stone-700 border-stone-200',
};

const TONE_ICON = {
  pass: CheckCircle2,
  fail: XCircle,
  warn: AlertTriangle,
  info: Info,
  neutral: ShieldAlert,
};

export function StatusBadge({ tone, label, className = '' }: StatusBadgeProps) {
  const Icon = TONE_ICON[tone];
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap ${TONE_STYLES[tone]} ${className}`}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
