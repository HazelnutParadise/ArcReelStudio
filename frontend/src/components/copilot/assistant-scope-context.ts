import { createContext, useContext } from "react";

/** 当前 Agent 面板的作用域键（见 `@/utils/assistant-scope`）；消息流里的工具结果据此决定要不要给项目交接按钮。 */
export const AssistantScopeContext = createContext<string | null>(null);

export function useAssistantScope(): string | null {
  return useContext(AssistantScopeContext);
}
