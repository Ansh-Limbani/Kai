import React from "react";
import { CheckCircle2, Circle, Loader2, MinusCircle, Pause, Play, Trash2, XCircle } from "lucide-react";
import type { TaskItem } from "../shared/types";

export const TaskActivityCard: React.FC<{
  task: TaskItem;
  onCancel?: (taskId: string) => void;
  onPause?: (taskId: string) => void;
  onResume?: (taskId: string) => void;
  onDelete?: (taskId: string) => void;
}> = ({ task, onCancel, onPause, onResume, onDelete }) => {
  const statusBadge =
    task.status === "completed"
      ? "bg-emerald-500/15 text-emerald-300 border-emerald-400/30"
      : task.status === "failed"
        ? "bg-rose-500/15 text-rose-300 border-rose-400/30"
        : task.status === "blocked"
          ? "bg-rose-500/10 text-rose-200 border-rose-400/25"
          : task.status === "verifying"
            ? "bg-cyan-500/15 text-cyan-200 border-cyan-400/30"
            : task.status === "needs_approval"
              ? "bg-amber-500/15 text-amber-200 border-amber-400/35"
              : task.status === "paused"
                ? "bg-slate-500/20 text-slate-300 border-slate-400/25"
                : task.status === "cancelled"
                  ? "bg-slate-500/20 text-slate-300 border-slate-400/25"
                  : "bg-amber-500/15 text-amber-300 border-amber-400/30";

  const active = ["in_progress", "verifying", "needs_approval", "paused", "blocked"].includes(task.status);

  return (
    <div className="rounded-2xl border border-white/[0.08] bg-[#10131b]/80 p-3.5 text-xs space-y-2.5 shadow-[inset_0_1px_0_rgba(255,255,255,0.03)]">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="text-[9.5px] font-bold uppercase tracking-[0.14em] text-amber-400/90">TASK</span>
          <span className="font-semibold text-slate-100 truncate">{task.title}</span>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <span className={`px-2 py-0.5 rounded-full border text-[10px] font-medium capitalize ${statusBadge}`}>
            {task.status.replace("_", " ")}
          </span>
          {active && onPause && task.status !== "paused" && (
            <button
              onClick={() => onPause(task.id)}
              title="Pause after the current step"
              className="p-1 rounded-lg text-slate-300 hover:text-amber-200 hover:bg-amber-500/15 border border-white/10 transition"
            >
              <Pause className="w-3 h-3" />
            </button>
          )}
          {task.status === "paused" && onResume && (
            <button
              onClick={() => onResume(task.id)}
              title="Resume"
              className="p-1 rounded-lg text-slate-300 hover:text-emerald-200 hover:bg-emerald-500/15 border border-white/10 transition"
            >
              <Play className="w-3 h-3" />
            </button>
          )}
          {active && onCancel && (
            <button
              onClick={() => onCancel(task.id)}
              className="px-2 py-0.5 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border border-rose-400/25 text-[10px] transition"
            >
              Cancel
            </button>
          )}
          {onDelete && (
            <button
              onClick={() => onDelete(task.id)}
              title="Delete task"
              className="p-1 rounded-lg text-slate-400 hover:text-rose-300 hover:bg-rose-500/15 transition"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Progress bar */}
      <div className="space-y-1">
        <div className="flex justify-between text-[11px] text-slate-400">
          <span className="truncate">{task.current_step}</span>
          <span>{task.progress}%</span>
        </div>
        <div className="h-1.5 w-full rounded-full bg-white/10 overflow-hidden">
          <div
            className={`h-full transition-all duration-300 ${
              task.status === "failed" || task.status === "blocked"
                ? "bg-rose-400"
                : task.status === "completed"
                  ? "bg-emerald-400"
                  : task.status === "verifying"
                    ? "bg-cyan-400"
                    : task.status === "paused"
                      ? "bg-slate-400"
                      : "bg-amber-400"
            }`}
            style={{ width: `${task.progress}%` }}
          />
        </div>
      </div>

      {/* Steps */}
      <div className="space-y-1.5 pt-1">
        {task.steps.map((s) => (
          <div key={s.id} className="flex items-start gap-2 text-[11.5px]">
            {s.status === "done" ? (
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0 mt-0.5" />
            ) : s.status === "in_progress" ? (
              <Loader2 className="w-3.5 h-3.5 text-amber-400 animate-spin shrink-0 mt-0.5" />
            ) : s.status === "verifying" ? (
              <Loader2 className="w-3.5 h-3.5 text-cyan-400 animate-spin shrink-0 mt-0.5" />
            ) : s.status === "failed" || s.status === "blocked" ? (
              <XCircle className="w-3.5 h-3.5 text-rose-400 shrink-0 mt-0.5" />
            ) : s.status === "skipped" ? (
              <MinusCircle className="w-3.5 h-3.5 text-slate-500 shrink-0 mt-0.5" />
            ) : (
              <Circle className="w-3.5 h-3.5 text-slate-500 shrink-0 mt-0.5" />
            )}
            <div className="min-w-0 flex-1">
              <span
                className={
                  s.status === "done"
                    ? "text-slate-300"
                    : s.status === "in_progress"
                      ? "text-amber-100 font-medium"
                      : s.status === "verifying"
                        ? "text-cyan-100 font-medium"
                        : "text-slate-400"
                }
              >
                {s.label}
              </span>
              {s.detail && <span className="ml-2 text-slate-500">— {s.detail}</span>}
            </div>
          </div>
        ))}
      </div>

      {(task.summary || task.error) && (
        <div className={`pt-2 border-t border-white/8 text-[11px] ${task.error ? "text-rose-300" : "text-emerald-300"}`}>
          {task.error || task.summary}
        </div>
      )}
    </div>
  );
};
