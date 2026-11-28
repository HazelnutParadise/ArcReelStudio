import { useTranslation } from "react-i18next";
import { AgentCopilot } from "@/components/copilot/AgentCopilot";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { WORKSPACE_SCOPE } from "@/utils/assistant-scope";

/**
 * 项目大厅的工作台 Agent：不进入任何项目就能对话（发想、建立项目、整理项目与系列），
 * 会话历史在面板顶栏的「历史」里。面板自带收起按钮，Sheet 不再放关闭按钮。
 */
export function WorkspaceAgentSheet({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const { t } = useTranslation("dashboard");
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" showCloseButton={false} className="data-[side=right]:w-120">
        <SheetTitle className="sr-only">{t("workspace_agent_title")}</SheetTitle>
        <div className="@container-size/agent min-h-0 flex-1">
          {open && <AgentCopilot scope={WORKSPACE_SCOPE} onClose={() => onOpenChange(false)} />}
        </div>
      </SheetContent>
    </Sheet>
  );
}
