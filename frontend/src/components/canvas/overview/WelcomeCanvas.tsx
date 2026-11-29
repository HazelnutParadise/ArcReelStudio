import { useId, useState } from "react";
import { Loader2, Upload } from "lucide-react";
import { useTranslation } from "react-i18next";
import { cn } from "cn";

import { API } from "@/api";
import { refreshAfterWrite } from "@/components/canvas/shared/refreshAfterWrite";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { errMsg } from "@/utils/async";
import { IDEATION_MAX_LENGTH } from "@/utils/ideation";
import { getProjectDisplayName } from "@/utils/project-display";
import { SOURCE_FILE_FORMATS_LABEL } from "@/utils/source-files";

/**
 * 空项目欢迎页：标题、一句说明、拖放区，以及没有原文时先写下创作构想的入口。
 * 拖入或点击都把文件交给概览打开「分集」的上传对话框，上传后概览就地读取原文；
 * 写下构想后同样就地从构想读出故事设定。
 */
export function WelcomeCanvas({
  projectName,
  projectTitle,
  onSelectFiles,
  onIdeationSaved,
}: {
  projectName: string;
  projectTitle: string | undefined;
  /** 打开上传对话框；拖入的文件预先放进对话框，点击时为空数组。 */
  onSelectFiles: (files: File[]) => void;
  /** 构想已写入项目：概览接着从构想生成故事设定。 */
  onIdeationSaved: () => void;
}) {
  const { t } = useTranslation("dashboard");
  const ideationId = useId();
  const [dragging, setDragging] = useState(false);
  const [ideation, setIdeation] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const startFromIdeation = async () => {
    const idea = ideation.trim();
    if (!idea) return;
    setSaving(true);
    setSaveError(null);
    try {
      await API.updateProject(projectName, { ideation: idea });
    } catch (err) {
      setSaveError(errMsg(err));
      return;
    } finally {
      setSaving(false);
    }
    // 先开始生成：概览随即切到读取中的骨架，刷新到达后欢迎页不会再闪回
    onIdeationSaved();
    await refreshAfterWrite(projectName, t);
  };

  return (
    <div className="flex max-w-140 flex-col gap-6 pt-8">
      <header className="flex flex-col gap-2">
        <h1 className="display-serif text-2xl font-semibold tracking-tight break-words text-foreground">
          {t("welcome_title", { title: getProjectDisplayName(projectTitle, t("untitled_project")) })}
        </h1>
        <p className="text-sm leading-relaxed text-subtle-foreground">{t("welcome_desc")}</p>
      </header>
      <button
        type="button"
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          onSelectFiles(Array.from(event.dataTransfer.files));
        }}
        onClick={() => onSelectFiles([])}
        className={cn(
          "focus-ring flex w-full flex-col items-center gap-2 rounded-lg border border-dashed px-6 py-12 text-center transition-colors duration-fast",
          dragging ? "border-primary bg-primary/10" : "border-input hover:border-primary/50 hover:bg-primary/5",
        )}
      >
        <Upload aria-hidden className="size-6 text-muted-foreground" />
        <span className="text-sm font-medium text-foreground">{t("welcome_drop")}</span>
        <span className="num text-xs text-muted-foreground">
          {t("welcome_formats", { formats: SOURCE_FILE_FORMATS_LABEL })}
        </span>
      </button>
      <section aria-labelledby={ideationId} className="flex flex-col gap-2">
        <h2 id={ideationId} className="text-sm font-medium text-subtle-foreground">
          {t("welcome_ideation_label")}
        </h2>
        <Textarea
          aria-labelledby={ideationId}
          value={ideation}
          disabled={saving}
          rows={4}
          maxLength={IDEATION_MAX_LENGTH}
          onChange={(event) => setIdeation(event.target.value)}
          placeholder={t("overview_ideation_placeholder")}
        />
        {saveError ? (
          <p role="alert" className="text-sm text-destructive">
            {t("welcome_ideation_failed", { message: saveError })}
          </p>
        ) : null}
        <Button
          className="self-start"
          variant="outline"
          disabled={saving || !ideation.trim()}
          onClick={() => void startFromIdeation()}
        >
          {saving && <Loader2 aria-hidden data-icon="inline-start" className="animate-spin" />}
          {t("welcome_ideation_start")}
        </Button>
      </section>
      <p className="text-sm text-muted-foreground">{t("welcome_blank_hint")}</p>
    </div>
  );
}
