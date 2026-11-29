import { useCallback, useId, useMemo } from "react";
import { useTranslation } from "react-i18next";

import { API } from "@/api";
import { CollabField } from "@/collab/CollabField";
import { liveFieldProps } from "@/collab/live-field-props";
import type { UnitJson } from "@/collab/ydoc-json";
import { UnsavedChangesBar } from "@/components/shared/edit-unit/UnsavedChangesBar";
import { useEditUnit } from "@/components/shared/edit-unit/useEditUnit";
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

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <h2 id={headingId} className="flex min-h-7 items-center text-sm font-medium text-subtle-foreground">
          {t("overview_ideation_title")}
        </h2>
        {readOnly ? null : (
          <p id={hintId} className="max-w-[40em] text-sm text-muted-foreground">
            {t("overview_ideation_hint")}
          </p>
        )}
      </div>
      {readOnly ? (
        <p className="max-w-[40em] text-sm leading-relaxed whitespace-pre-wrap text-subtle-foreground">
          {unit.savedValue || t("overview_ideation_empty")}
        </p>
      ) : (
        <div className="-mx-2.5 max-w-[40em]">
          <CollabField live={unit.live} path="ideation">
            <Textarea
              {...liveFieldProps(unit.live, "ideation")}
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
