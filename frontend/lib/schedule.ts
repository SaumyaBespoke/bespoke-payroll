import type { Schedule } from "./types";

const pad = (value: number) => String(value).padStart(2, "0");
const indiaToday = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());

function ordinal(day: number) {
  const suffix = day % 100 >= 11 && day % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][day % 10] ?? "th";
  return `${day}${suffix}`;
}
export const dayName = (day: number) => day === 31 ? "last day" : ordinal(day);
export const fullDate = (date: string) =>
  new Date(date + "T12:00:00").toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" });

/** Mirrors the backend: runs once a month, on the chosen day or the month's last day if shorter. */
export function nextRun(day: number, lastPeriod: string | null) {
  const today = indiaToday();
  const [year, month] = today.split("-").map(Number);
  const inMonth = (offset: number) => {
    const last = new Date(year, month + offset, 0);
    return `${last.getFullYear()}-${pad(last.getMonth() + 1)}-${pad(Math.min(day, last.getDate()))}`;
  };
  const current = inMonth(0);
  const date = current < today || lastPeriod === today.slice(0, 7) ? inMonth(1) : current;
  return { date, isToday: date === today };
}

/** The saved date wins, because a run missed earlier this month is still picked up. */
export function savedNextRun(schedule: Schedule) {
  const today = indiaToday();
  const saved = schedule.next_date;
  if (saved && saved <= today && saved.slice(0, 7) === today.slice(0, 7) && schedule.last_period !== today.slice(0, 7))
    return { date: today, isToday: true };
  return nextRun(schedule.day_of_month, schedule.last_period);
}
