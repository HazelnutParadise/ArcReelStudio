import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vite-plus/test";

import { API } from "@/api";
import type { ProjectSummary } from "@/types";

import { EditProjectCardDialog } from "./ProjectDialogs";

function project(overrides: Partial<ProjectSummary> = {}): ProjectSummary {
  return {
    name: "invoice",
    title: "千万发票",
    description: "交接时带进来的一大段构想",
    style: "Anime",
    thumbnail: null,
    last_activity_at: null,
    status: {},
    ...overrides,
  };
}

describe("EditProjectCardDialog", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("clears the card description so the card falls back to the story outline", async () => {
    const user = userEvent.setup();
    const update = vi.spyOn(API, "updateProject").mockResolvedValue({ success: true, project: {} as never });
    const onDone = vi.fn();
    render(<EditProjectCardDialog project={project()} onClose={() => {}} onDone={onDone} />);

    const description = screen.getByRole("textbox", { name: "项目描述" });
    expect(description).toHaveValue("交接时带进来的一大段构想");
    await user.clear(description);
    await user.click(screen.getByRole("button", { name: "保存" }));

    await waitFor(() => expect(update).toHaveBeenCalledWith("invoice", { description: "" }));
    expect(onDone).toHaveBeenCalled();
  });

  it("saves only the fields that changed, trimmed", async () => {
    const user = userEvent.setup();
    const update = vi.spyOn(API, "updateProject").mockResolvedValue({ success: true, project: {} as never });
    render(<EditProjectCardDialog project={project({ description: "" })} onClose={() => {}} onDone={() => {}} />);

    const title = screen.getByRole("textbox", { name: "项目标题" });
    await user.clear(title);
    await user.type(title, "  千万发票：阿公的秘密 ");
    await user.click(screen.getByRole("button", { name: "保存" }));

    await waitFor(() => expect(update).toHaveBeenCalledWith("invoice", { title: "千万发票：阿公的秘密" }));
  });

  it("closes without a request when nothing changed", async () => {
    const user = userEvent.setup();
    const update = vi.spyOn(API, "updateProject");
    const onClose = vi.fn();
    render(<EditProjectCardDialog project={project()} onClose={onClose} onDone={() => {}} />);

    await user.click(screen.getByRole("button", { name: "保存" }));

    expect(onClose).toHaveBeenCalled();
    expect(update).not.toHaveBeenCalled();
  });
});
