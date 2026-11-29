import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vite-plus/test";
import type { ProjectSummary } from "@/types";
import { ProjectCard } from "./ProjectCard";

function project(thumbnail: string | null): ProjectSummary {
  return {
    name: "demo",
    title: "演示项目",
    style: "Anime",
    thumbnail,
    last_activity_at: null,
    status: {},
  };
}

function posterSrc(thumbnail: string): string | null {
  const { container } = render(<ProjectCard project={project(thumbnail)} readOnly />);
  return container.querySelector("img")?.getAttribute("src") ?? null;
}

describe("ProjectCard poster", () => {
  it("requests a 640px thumbnail for covers served from the project files route", () => {
    expect(posterSrc("/api/v1/files/demo/storyboards/E1S01.png?v=123")).toBe(
      "/api/v1/files/demo/storyboards/E1S01.png?v=123&w=640",
    );
    expect(posterSrc("/api/v1/files/demo/storyboards/E1S01.png")).toBe(
      "/api/v1/files/demo/storyboards/E1S01.png?w=640",
    );
  });

  it("leaves covers from other sources untouched", () => {
    const inline = "data:image/svg+xml;utf8,<svg/>";
    expect(posterSrc(inline)).toBe(inline);
  });
});

describe("ProjectCard description", () => {
  it("shows the synopsis while the card description is empty", () => {
    render(<ProjectCard project={{ ...project(null), description: "", synopsis: "阿公留下一张发票" }} readOnly />);
    expect(screen.getByText("阿公留下一张发票")).toBeInTheDocument();
  });

  it("renders the card text's Markdown instead of showing its syntax", async () => {
    render(
      <ProjectCard
        project={{ ...project(null), description: "", synopsis: "# 千万发票\n\n阿公留下一张**千万**发票" }}
        readOnly
      />,
    );
    expect(await screen.findByText("千万", { selector: "[data-streamdown=strong]" })).toBeInTheDocument();
    expect(screen.queryByText(/\*\*|^#/)).not.toBeInTheDocument();
  });

  it("keeps links, code and tables in the card text as plain text inside the card link", async () => {
    render(
      <ProjectCard
        project={{
          ...project(null),
          description: "参考 [设定集](https://example.com/notes) 与 [专案](/app/projects/other)\n\n```\ncode\n```",
        }}
        readOnly
      />,
    );
    const card = screen.getByRole("link", { name: /演示项目/ });
    expect(await within(card).findByText(/设定集/)).toBeInTheDocument();
    expect(card.querySelectorAll("a, button, [tabindex]")).toHaveLength(0);
  });

  it("prefers a description someone wrote for the card", () => {
    render(<ProjectCard project={{ ...project(null), description: "手写介绍", synopsis: "梗概" }} readOnly />);
    expect(screen.getByText("手写介绍")).toBeInTheDocument();
    expect(screen.queryByText("梗概")).not.toBeInTheDocument();
  });
});

function blockedProject(repairCode: "project_migration_failed" | "project_schema_unsupported"): ProjectSummary {
  return {
    ...project(null),
    status: {
      needs_repair: true,
      repair_reason: "原因",
      repair_code: repairCode,
      assets: {},
      episodes_summary: { total: 0, scripted: 0, in_production: 0, completed: 0 },
      source_remaining: false,
    },
  };
}

describe("ProjectCard blocked badge", () => {
  it("says the version is too old for a project blocked by its schema version", () => {
    render(<ProjectCard project={blockedProject("project_schema_unsupported")} readOnly />);
    expect(screen.getByText("版本过旧")).toBeInTheDocument();
    expect(screen.queryByText("待修复")).not.toBeInTheDocument();
  });

  it("keeps the repair badge for a project whose migration failed", () => {
    render(<ProjectCard project={blockedProject("project_migration_failed")} readOnly />);
    expect(screen.getByText("待修复")).toBeInTheDocument();
    expect(screen.queryByText("版本过旧")).not.toBeInTheDocument();
  });
});
