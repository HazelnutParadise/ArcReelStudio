import { renderHook } from "@testing-library/react";
import { act } from "react";
import { afterEach, describe, expect, it } from "vite-plus/test";

import { useProjectsStore } from "@/stores/projects-store";
import type { ProjectSummary } from "@/types";

import { useProjectViewOnly } from "./useProjectViewOnly";

function summary(name: string, permission: ProjectSummary["permission"]): ProjectSummary {
  return { name, title: name, style: "", thumbnail: null, status: {}, last_activity_at: null, permission };
}

describe("useProjectViewOnly", () => {
  afterEach(() => {
    act(() => {
      useProjectsStore.getState().setCurrentProject(null, null);
      useProjectsStore.setState({ projectPermissions: {} });
    });
  });

  it("is true only for the current project the account can just view", () => {
    act(() => {
      useProjectsStore.getState().setProjects([summary("viewed", "view"), summary("edited", "edit")]);
      useProjectsStore.getState().setCurrentProject("viewed", null);
    });
    const { result, rerender } = renderHook(() => useProjectViewOnly());
    expect(result.current).toBe(true);

    act(() => useProjectsStore.getState().setCurrentProject("edited", null));
    rerender();
    expect(result.current).toBe(false);
  });

  it("treats a project without a known permission as editable", () => {
    act(() => useProjectsStore.getState().setCurrentProject("unknown", null));
    const { result } = renderHook(() => useProjectViewOnly());
    expect(result.current).toBe(false);
  });
});
