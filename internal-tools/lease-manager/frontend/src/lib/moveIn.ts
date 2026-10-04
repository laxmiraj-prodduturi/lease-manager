import { FormState } from "./schemaForm";

// Mirrors backend lease_pipeline.MOVE_IN_LINES / apply_move_in_balances, so
// the review form shows the same balances the server will put on the lease
// while the owner is still typing.
const LINES = [
  { label: "First month's rent", due: "rent_amount", received: "rent_payment_received", balance: "rent_balance_due" },
  {
    label: "Security deposit",
    due: "deposit_amount",
    received: "deposit_payment_received",
    balance: "deposit_balance_due",
  },
] as const;

export interface MoveInLine {
  label: string;
  due: number;
  received: number;
  balance: number;
  overpaid: number;
}

export function parseMoney(value: unknown): number {
  const n = Number(String(value ?? "").replace(/[$,\s]/g, ""));
  return Number.isFinite(n) ? n : 0;
}

export function formatMoney(n: number): string {
  return n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function moveInLines(answers: FormState): MoveInLine[] {
  return LINES.map((l) => {
    const due = parseMoney(answers[l.due]);
    const received = parseMoney(answers[l.received]);
    return { label: l.label, due, received, balance: Math.max(due - received, 0), overpaid: Math.max(received - due, 0) };
  });
}

// The answers with every balance recalculated - applied on each edit.
export function withMoveInBalances(answers: FormState): FormState {
  const next = { ...answers };
  moveInLines(answers).forEach((line, i) => {
    next[LINES[i].balance] = formatMoney(line.balance);
  });
  return next;
}
