import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Check, Pencil } from "lucide-react";
import { useTranslation } from "react-i18next";

import { API } from "@/api";
import { CollabField } from "@/collab/CollabField";
import { liveFieldProps } from "@/collab/live-field-props";
import type { UnitJson } from "@/collab/ydoc-json";
import { StreamMarkdown } from "@/components/copilot/StreamMarkdown";
import { UnsavedChangesBar } from "@/components/shared/edit-unit/UnsavedChangesBar";
import { useEditUnit } from "@/components/shared/edit-unit/useEditUnit";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { refreshAfterWrite } from "@/components/canvas/shared/refreshAfterWrite";

/** 创作构想在协作房间里的内容：`project.json` 顶层的 `ideation`。 */
function ideationFromUnit(unit: UnitJson, fallback: string): string {
  return typeof unit.ideation === "string" ? unit.ideation : fallback;
}

function ideationToUnit(value: string): UnitJson {
  return { ideation: value };
}

/**
 * 非广告项目概览上的「创作构想」：项目的一份来源，与原文一起生成故事设定。
 * 用户可以直接改；Agent 收到新素材时也会修正它。
 */
export function ProjectIdeation({
  projectName,
  ideation,
  readOnly,
}: {
  projectName: string;
  ideation: string | undefined;
  readOnly: boolean;
}) {
  const { t } = useTranslation("dashboard");
  const headingId = useId();
  const hintId = useId();

  const source = ideation ?? "";
  const save = useCallback(
    async (value: string) => {
      const next = value.trim();
      await API.updateProject(projectName, { ideation: next });
      await refreshAfterWrite(projectName, t);
      return next;
    },
    [projectName, t],
  );
  const collab = useMemo(
    () => ({
      ref: readOnly ? null : { project: projectName, kind: "ideation", key: "" },
      toUnit: ideationToUnit,
      fromUnit: ideationFromUnit,
    }),
    [projectName, readOnly],
  );
  const unit = useEditUnit({ source, save, collab });
  // 平时显示排好版的构想；点「编辑」才换成文本框改 Markdown 原文，点「完成」才回到排版。
  // 进入编辑后不会因为内容变化自己退出（协作房间里的单元永远不算 dirty，不能靠它判断）。
  // 一打开就是空构想时直接给文本框；有未保存的修改时也停在文本框。
  const [editingChosen, setEditingChosen] = useState(() => source.trim() === "");
  const editing = !readOnly && (editingChosen || unit.dirty);
  // 切换后按钮会被替换掉：焦点移到文本框，或从文本框回到「编辑」，键盘用户不会掉到页首。
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const editButtonRef = useRef<HTMLButtonElement>(null);
  const focusAfterToggle = useRef(false);
  useEffect(() => {
    if (!focusAfterToggle.current) return;
    focusAfterToggle.current = false;
    (editing ? textareaRef.current : editButtonRef.current)?.focus();
  }, [editing]);
  const toggleEditing = (next: boolean) => {
    focusAfterToggle.current = true;
    setEditingChosen(next);
  };

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <div className="flex min-h-7 items-center gap-2">
          <h2 id={headingId} className="flex-1 text-sm font-medium text-subtle-foreground">
            {t("overview_ideation_title")}
          </h2>
          {/* 还没写构想时没有排版可看，不给「完成」 */}
          {readOnly || unit.dirty || (editing && unit.value.trim() === "") ? null : editing ? (
            <Button variant="ghost" size="sm" onClick={() => toggleEditing(false)}>
              <Check aria-hidden data-icon="inline-start" />
              {t("overview_ideation_done")}
            </Button>
          ) : (
            <Button
              ref={editButtonRef}
              variant="ghost"
              size="sm"
              aria-label={t("overview_ideation_edit_label")}
              onClick={() => toggleEditing(true)}
            >
              <Pencil aria-hidden data-icon="inline-start" />
              {t("overview_ideation_edit")}
            </Button>
          )}
        </div>
        {readOnly ? null : (
          <p id={hintId} className="max-w-[40em] text-sm text-muted-foreground">
            {t("overview_ideation_hint")}
          </p>
        )}
      </div>
      {!editing ? (
        <div className="max-w-[40em] min-w-0 text-sm text-subtle-foreground markdown-emphasis">
          {unit.value.trim() ? (
            <StreamMarkdown content={unit.value} />
          ) : (
            <p className="text-muted-foreground">{t("overview_ideation_empty")}</p>
          )}
        </div>
      ) : (
        <div className="-mx-2.5 max-w-[40em]">
          <CollabField live={unit.live} path="ideation">
            <Textarea
              {...liveFieldProps(unit.live, "ideation")}
              ref={textareaRef}
              aria-labelledby={headingId}
              aria-describedby={hintId}
              variant="plain"
              value={unit.value}
              onChange={(event) => unit.setValue(event.target.value)}
              placeholder={t("overview_ideation_placeholder")}
              className="max-h-none"
            />
          </CollabField>
        </div>
      )}
      {readOnly ? null : <UnsavedChangesBar unit={unit} className="max-w-[40em]" />}
    </section>
  );
}
