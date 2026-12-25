import type { Check } from "@/lib/api";
import { cloverLabel } from "@/lib/words";

// 공모전 버전 clover.svg의 잎 하나. 뾰족한 끝이 가운데(32, 31)를 향한다.
const LEAF =
  "M32 30C26.5 26.4 21.4 21.6 21.4 16.1c0-4.3 3.3-7.2 6.8-7.2 1.9 0 3.1.8 3.8 2.1.7-1.3 1.9-2.1 3.8-2.1 3.5 0 6.8 2.9 6.8 7.2 0 5.5-5.1 10.3-10.6 13.9Z";

const VEIN = "M32 27V14.5M32 22.5l-4.5-5M32 22.5l4.5-5";

const STYLE = {
  yes: { fill: "var(--leaf)", stroke: "var(--leaf)" },
  no: { fill: "none", stroke: "var(--mute)" },
  unknown: { fill: "none", stroke: "var(--ask)", strokeDasharray: "3.5 3" },
};

/** 네 가지 조건이 잎 하나씩이다. 위부터 시계 방향으로 목표, 자격, 일정, 역량. 네 잎이 다 차야 러비가 권한다. */
export default function Clover({ checks, size = 40 }: { checks: Check[]; size?: number }) {
  const order = ["goal", "eligibility", "schedule", "skills"] as const;
  return (
    <svg width={size} height={size} viewBox="4 3 56 57" role="img" aria-label={cloverLabel(checks)} className="shrink-0">
      <path d="M33.5 34c2.2 7 6 13.5 12 21" stroke="var(--mute)" strokeWidth="2.5" strokeLinecap="round" fill="none" />
      {order.map((key, i) => {
        const status = checks.find((c) => c.key === key)?.status ?? "no";
        return (
          <g key={key} transform={`rotate(${i * 90} 32 31.5) translate(4.8 -1) scale(0.85 1)`}>
            <path d={LEAF} strokeWidth="2" {...STYLE[status]} />
            {status === "yes" && <path d={VEIN} stroke="var(--vein)" strokeWidth="1.4" strokeLinecap="round" fill="none" />}
          </g>
        );
      })}
    </svg>
  );
}

export function CloverNotes({ checks }: { checks: Check[] }) {
  return (
    <ul className="grid gap-x-6 gap-y-2 sm:grid-cols-2">
      {checks.map((c) => (
        <li key={c.key} className="flex gap-2.5">
          <svg width="20" height="22" viewBox="19 7 26 25" aria-hidden className="mt-0.5 shrink-0">
            <path d={LEAF} strokeWidth="2.5" {...STYLE[c.status]} />
          </svg>
          <span>
            <b className="font-semibold">{c.label}</b> <span className="text-mute">{c.note}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}
