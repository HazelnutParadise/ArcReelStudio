import type { Turn } from "@/types";

// 工作台 Agent 工具结果的解析：结构化结果、改前改后与交接目标（WorkspaceToolResult 用），
// 以及交接时可带入的构想。结果形状来自后端 server/agent_toolset/workspace.py 与 project_entry.py 的工具声明。

export type Payload = Record<string, unknown>;

export function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

export function asRecord(value: unknown): Payload | null {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Payload) : null;
}

/** 工具结果文本里的结构化结果：摘要之后的那段 JSON。 */
export function toolPayload(result: string | undefined): Payload | null {
  if (!result) return null;
  const candidates = [result, ...result.split("\n").reverse()];
  const start = result.indexOf("{");
  if (start >= 0) candidates.push(result.slice(start));
  for (const text of candidates) {
    try {
      const parsed = asRecord(JSON.parse(text.trim()));
      if (parsed) return parsed;
    } catch {
      // 不是 JSON，试下一段
    }
  }
  return null;
}

export interface Change {
  field: string;
  before: string;
  after: string;
}

export function changesOf(change: Payload | null): Change[] {
  const before = asRecord(change?.before);
  const after = asRecord(change?.after);
  if (!before || !after) return [];
  return Object.keys(after)
    .filter((field) => before[field] !== after[field])
    .map((field) => ({ field, before: text(before[field]), after: text(after[field]) }));
}

export interface HandoffTarget {
  name: string;
  title: string;
  /** 项目的创作类型；结果里没有时为 undefined，交接时再查。 */
  contentMode?: string;
}

/** 交接目标：建立的项目，或改了名片的项目。 */
export function handoffTarget(tool: string, payload: Payload): HandoffTarget | null {
  if (tool === "create_project") {
    const name = payload.project && asRecord(payload.project)?.name;
    const project = asRecord(asRecord(payload.project)?.project);
    const contentMode = project?.content_mode;
    return typeof name === "string"
      ? { name, title: text(project?.title), contentMode: typeof contentMode === "string" ? contentMode : undefined }
      : null;
  }
  if (tool === "update_project_card") {
    const card = asRecord(payload.project_card);
    const name = card?.project_name;
    return typeof name === "string" ? { name, title: text(asRecord(card?.after)?.title) } : null;
  }
  return null;
}

/** 可带入的构想：这次工具调用之前最近一段 Agent 回复的文字；找不到这次调用时取整段对话里最近的一段。 */
export function ideationBefore(turns: Turn[], toolUseId: string | undefined): string {
  const at = toolUseId ? turns.findIndex((turn) => turn.content.some((block) => block.id === toolUseId)) : -1;
  for (let index = (at >= 0 ? at : turns.length) - 1; index >= 0; index -= 1) {
    const turn = turns[index];
    if (turn.type !== "assistant") continue;
    const text = turn.content
      .filter((block) => block.type === "text" && block.text)
      .map((block) => block.text!.trim())
      .join("\n\n")
      .trim();
    if (text) return text;
  }
  return "";
}
