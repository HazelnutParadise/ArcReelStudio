import { useEffect, useRef, type ReactNode } from "react";
import { Link } from "wouter";
import {
  Bot,
  ChevronDown,
  FileArchive,
  Layers,
  Library,
  Loader2,
  Plus,
  Search,
  Settings,
  Sparkles,
  Trash2,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { cn } from "cn";
import { ROUTE_APP_ASSETS, ROUTE_APP_SERIES, ROUTE_APP_SETTINGS, settingsSectionPath } from "@/app-routes";
import { BRAND } from "@/branding";
import { PageHeader } from "@/components/shared/page-shell/PageHeader";
import { Button, buttonVariants } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { InputGroup, InputGroupAddon, InputGroupInput, InputGroupText } from "@/components/ui/input-group";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ONBOARDING_ANCHORS } from "@/onboarding/anchors";
import { useConfigStatusStore } from "@/stores/config-status-store";

interface LobbyHeaderProps {
  query: string;
  onQueryChange: (query: string) => void;
  onCreate: () => void;
  onImport: () => void;
  importing: boolean;
  onOpenDeleted: () => void;
  /** 打开工作台 Agent（项目之外的 Agent 对话）。 */
  onOpenWorkspaceAgent: () => void;
}

/** 大厅顶栏：品牌与搜索靠左；资产库、外部 Agent 接入、已删除项目、工作台 Agent、「新建项目」分体按钮与设置靠右。 */
export function LobbyHeader({
  query,
  onQueryChange,
  onCreate,
  onImport,
  importing,
  onOpenDeleted,
  onOpenWorkspaceAgent,
}: LobbyHeaderProps) {
  const { t } = useTranslation(["dashboard", "common", "assets"]);
  const configComplete = useConfigStatusStore((s) => s.isComplete);
  const searchRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const focusSearch = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        searchRef.current?.focus();
      }
    };
    window.addEventListener("keydown", focusSearch);
    return () => window.removeEventListener("keydown", focusSearch);
  }, []);

  return (
    <PageHeader
      actions={
        <>
          {/* 顶栏变窄时：资产库、系列只留图标，外部 Agent 接入（设置里也有入口）收起，品牌名与搜索快捷键提示隐藏 */}
          <Link href={ROUTE_APP_ASSETS} className={buttonVariants({ variant: "ghost" })}>
            <Library aria-hidden data-icon="inline-start" />
            <span className="sr-only @4xl/topbar:not-sr-only">{t("assets:library_title")}</span>
          </Link>
          <Link href={ROUTE_APP_SERIES} className={buttonVariants({ variant: "ghost" })}>
            <Layers aria-hidden data-icon="inline-start" />
            <span className="sr-only @4xl/topbar:not-sr-only">{t("dashboard:series_title")}</span>
          </Link>
          <span className="hidden @2xl/topbar:flex">
            <IconLink href={settingsSectionPath("external-agent")} label={t("dashboard:settings_external_agent")}>
              <Bot aria-hidden />
            </IconLink>
          </span>
          <Tooltip>
            <TooltipTrigger
              render={
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={t("dashboard:lobby_deleted_projects")}
                  onClick={onOpenDeleted}
                />
              }
            >
              <Trash2 aria-hidden />
            </TooltipTrigger>
            <TooltipContent>{t("dashboard:lobby_deleted_projects")}</TooltipContent>
          </Tooltip>
          <span aria-hidden className="mx-1 hidden h-5 w-px bg-border @2xl/topbar:block" />
          <Button variant="outline" onClick={onOpenWorkspaceAgent}>
            <Sparkles aria-hidden data-icon="inline-start" />
            <span className="sr-only @xl/topbar:not-sr-only">{t("dashboard:workspace_agent_title")}</span>
          </Button>
          <ButtonGroup>
            <Button onClick={onCreate} data-onboarding={ONBOARDING_ANCHORS.lobbyCreateProject}>
              <Plus aria-hidden data-icon="inline-start" />
              <span className="sr-only @xl/topbar:not-sr-only">{t("dashboard:lobby_new_project")}</span>
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger
                render={
                  <Button size="icon" aria-label={t("dashboard:lobby_more_create_options")} aria-busy={importing} />
                }
              >
                {importing ? <Loader2 aria-hidden className="animate-spin" /> : <ChevronDown aria-hidden />}
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem disabled={importing} onClick={onImport}>
                  <FileArchive aria-hidden />
                  {t("dashboard:lobby_import_zip_ellipsis")}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </ButtonGroup>
          <IconLink
            href={ROUTE_APP_SETTINGS}
            label={t("common:settings")}
            onboardingAnchor={ONBOARDING_ANCHORS.lobbySettings}
          >
            <Settings aria-hidden />
            {!configComplete && (
              <span
                role="img"
                aria-label={t("common:config_incomplete")}
                className="absolute top-1 right-1 size-2 rounded-full bg-warn"
              />
            )}
          </IconLink>
        </>
      }
    >
      <div className="flex shrink-0 items-center gap-2 pl-1">
        <img src="/logo-light.svg" alt="" className="size-7 dark:hidden" />
        <img src="/logo.svg" alt="" className="hidden size-7 dark:block" />
        <span className="hidden text-base font-medium @2xl/topbar:inline">{BRAND.name}</span>
      </div>
      <InputGroup className="min-w-24 max-w-80 @2xl/topbar:ml-3">
        <InputGroupAddon>
          <Search aria-hidden />
        </InputGroupAddon>
        <InputGroupInput
          ref={searchRef}
          type="search"
          value={query}
          onChange={(event) => onQueryChange(event.target.value)}
          aria-label={t("dashboard:lobby_search_label")}
          aria-keyshortcuts="Meta+K Control+K"
          placeholder={t("dashboard:lobby_search_placeholder")}
          autoComplete="off"
          spellCheck={false}
        />
        <InputGroupAddon align="inline-end" className="hidden @2xl/topbar:flex">
          <InputGroupText aria-hidden>{t("dashboard:lobby_search_kbd")}</InputGroupText>
        </InputGroupAddon>
      </InputGroup>
    </PageHeader>
  );
}

function IconLink({
  href,
  label,
  onboardingAnchor,
  children,
}: {
  href: string;
  label: string;
  onboardingAnchor?: string;
  children: ReactNode;
}) {
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <Link
            href={href}
            aria-label={label}
            data-onboarding={onboardingAnchor}
            // eslint-disable-next-line shadcn/require-static-classes -- 链接借用 buttonVariants 的 ghost/icon 外观；Button 渲染为链接会被 Base UI 加上 role="button"，故不能换成 render={<Button />}，TooltipTrigger 自身不带样式（见 lint/config.ts 的 UNSTYLED_PRIMITIVES）
            className={cn(buttonVariants({ variant: "ghost", size: "icon" }), "relative")}
          />
        }
      >
        {children}
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  );
}
