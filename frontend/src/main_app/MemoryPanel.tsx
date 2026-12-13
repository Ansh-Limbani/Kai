import React, { useState } from "react";
import { Brain, Plus, Search, Trash2 } from "lucide-react";
import type { MemoryItem, ProjectItem } from "../shared/types";

export const MemoryPanel: React.FC<{
  memories: MemoryItem[];
  projects: ProjectItem[];
  onCreate: (key: string, content: string, scope: "global" | "project", projectId: string | null) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
}> = ({ memories, projects, onCreate, onDelete }) => {
  const [query, setQuery] = useState("");
  const [keyInput, setKeyInput] = useState("");
  const [contentInput, setContentInput] = useState("");
  const [scope, setScope] = useState<"global" | "project">("global");
  const [projectId, setProjectId] = useState<string>("");

  const filtered = memories.filter(
    (m) =>
      !query.trim() ||
      m.key.toLowerCase().includes(query.toLowerCase()) ||
      m.content.toLowerCase().includes(query.toLowerCase())
  );

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!keyInput.trim() || !contentInput.trim()) return;
    await onCreate(keyInput.trim(), contentInput.trim(), scope, scope === "project" ? projectId || null : null);
    setKeyInput("");
    setContentInput("");
  };

  return (
    <div className="p-6 max-w-4xl mx-auto space-y-6">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-white flex items-center gap-2 tracking-tight">
            <Brain className="w-5 h-5 text-amber-400" /> Persistent Memory Manager
          </h2>
          <p className="text-xs text-slate-400 mt-1">
            Stored locally in SQLite and shared between the main KAI app and floating companion.
          </p>
        </div>
        <div className="relative w-64 shrink-0">
          <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-2.5" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter memories..."
            className="w-full pl-8 pr-3 py-1.5 rounded-xl bg-white/[0.04] border border-white/10 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-amber-400/60 focus:bg-white/[0.06] transition-colors"
          />
        </div>
      </div>

      <form onSubmit={(e) => void handleAdd(e)} className="p-4 rounded-2xl bg-[#10131b]/80 border border-white/[0.08] shadow-[inset_0_1px_0_rgba(255,255,255,0.03)] space-y-3">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <input
            value={keyInput}
            onChange={(e) => setKeyInput(e.target.value)}
            placeholder="Memory key (e.g. Primary editor, App stack)"
            className="px-3 py-2 rounded-xl bg-black/25 border border-white/10 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-amber-400/60 transition-colors"
          />
          <select
            value={scope}
            onChange={(e) => setScope(e.target.value as "global" | "project")}
            className="px-3 py-2 rounded-xl bg-[#161820] border border-white/10 text-xs text-slate-100 focus:outline-none focus:border-amber-400/60"
          >
            <option value="global">Global Memory</option>
            <option value="project">Project-Specific Memory</option>
          </select>
          {scope === "project" && (
            <select
              value={projectId}
              onChange={(e) => setProjectId(e.target.value)}
              className="px-3 py-2 rounded-xl bg-[#161820] border border-white/10 text-xs text-slate-100 focus:outline-none focus:border-amber-400/60"
            >
              <option value="">Select project...</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          )}
        </div>
        <div className="flex gap-2">
          <input
            value={contentInput}
            onChange={(e) => setContentInput(e.target.value)}
            placeholder="Detail KAI should remember..."
            className="flex-1 px-3 py-2 rounded-xl bg-black/25 border border-white/10 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-amber-400/60 transition-colors"
          />
          <button
            type="submit"
            className="px-4 py-2 rounded-xl bg-gradient-to-b from-amber-400 to-amber-500 hover:from-amber-300 hover:to-amber-400 text-slate-950 font-semibold text-xs flex items-center gap-1.5 shadow-[0_4px_14px_rgba(245,158,11,0.18)] transition-all"
          >
            <Plus className="w-3.5 h-3.5" /> Save Memory
          </button>
        </div>
      </form>

      <div className="space-y-2">
        {filtered.length === 0 ? (
          <div className="text-center py-10 text-xs text-slate-400 border border-dashed border-white/10 rounded-2xl bg-white/[0.01]">
            No saved memories yet. Ask KAI to remember preferences or add one above.
          </div>
        ) : (
          filtered.map((m) => (
            <div
              key={m.id}
              className="flex items-start justify-between gap-3 p-3.5 rounded-xl bg-white/[0.03] border border-white/[0.08] hover:border-white/15 transition-colors"
            >
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-xs text-amber-200">{m.key}</span>
                  <span className="px-2 py-0.5 rounded-full bg-white/8 text-[10px] text-slate-300 uppercase tracking-wider">
                    {m.scope}
                  </span>
                </div>
                <p className="text-xs text-slate-300 leading-relaxed">{m.content}</p>
              </div>
              <button
                onClick={() => void onDelete(m.id)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-rose-300 hover:bg-rose-500/10 transition-colors"
                title="Delete memory"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
};
