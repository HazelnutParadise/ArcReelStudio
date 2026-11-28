import { act, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vite-plus/test";

import { API } from "@/api";
import type { CurrentAccount, MemberInfo, ProjectMemberGrant } from "@/types";

import { ProjectMembersTab } from "./ProjectMembersTab";

const ADMIN: CurrentAccount = { id: "default", username: "admin", role: "admin" };

function member(id: string, username: string): MemberInfo {
  return { id, username, role: "member", is_active: true, created_at: "2026-11-01T00:00:00Z" };
}

function grantFor(userId: string): ProjectMemberGrant {
  return { user_id: userId, project_permission: "view", series_permission: null } as ProjectMemberGrant;
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("ProjectMembersTab", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(API, "getMe").mockResolvedValue(ADMIN);
  });

  it("切换项目后，先发出但较晚回来的旧项目结果不会盖掉新项目", async () => {
    vi.spyOn(API, "listMembers").mockResolvedValue([member("u1", "alice"), member("u2", "bob")]);
    const first = deferred<ProjectMemberGrant[]>();
    vi.spyOn(API, "listProjectMembers").mockImplementation((name) =>
      name === "first" ? first.promise : Promise.resolve([grantFor("u2")]),
    );

    const { rerender } = render(<ProjectMembersTab projectName="first" />);
    rerender(<ProjectMembersTab projectName="second" />);
    expect(await screen.findByRole("combobox", { name: "bob 的权限" })).toHaveTextContent("检视");

    await act(async () => {
      first.resolve([grantFor("u1")]);
      await first.promise;
    });

    expect(screen.getByRole("combobox", { name: "alice 的权限" })).toHaveTextContent("不开放");
    expect(screen.getByRole("combobox", { name: "bob 的权限" })).toHaveTextContent("检视");
  });

  it("切换项目后到新项目的结果回来前显示载入中，不显示旧项目的授权", async () => {
    vi.spyOn(API, "listMembers").mockResolvedValue([member("u1", "alice")]);
    const second = deferred<ProjectMemberGrant[]>();
    vi.spyOn(API, "listProjectMembers").mockImplementation((name) =>
      name === "first" ? Promise.resolve([grantFor("u1")]) : second.promise,
    );

    const { rerender } = render(<ProjectMembersTab projectName="first" />);
    expect(await screen.findByRole("combobox", { name: "alice 的权限" })).toBeInTheDocument();

    rerender(<ProjectMembersTab projectName="second" />);
    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "alice 的权限" })).not.toBeInTheDocument();
  });

  it("卸载后才回来的请求不会再更新状态，也不会报错", async () => {
    vi.spyOn(API, "listMembers").mockResolvedValue([member("u1", "alice")]);
    const slow = deferred<ProjectMemberGrant[]>();
    vi.spyOn(API, "listProjectMembers").mockReturnValue(slow.promise);
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});

    const { unmount } = render(<ProjectMembersTab projectName="first" />);
    unmount();
    await act(async () => {
      slow.resolve([grantFor("u1")]);
      await slow.promise;
    });

    expect(consoleError).not.toHaveBeenCalled();
  });

  it("请求被中止后才失败的错误不会显示成读取失败", async () => {
    vi.spyOn(API, "listMembers").mockResolvedValue([member("u1", "alice")]);
    const first = deferred<ProjectMemberGrant[]>();
    vi.spyOn(API, "listProjectMembers").mockImplementation((name) =>
      name === "first" ? first.promise : Promise.resolve([grantFor("u1")]),
    );

    const { rerender } = render(<ProjectMembersTab projectName="first" />);
    rerender(<ProjectMembersTab projectName="second" />);
    expect(await screen.findByRole("combobox", { name: "alice 的权限" })).toBeInTheDocument();

    await act(async () => {
      first.reject(new Error("aborted"));
      await first.promise.catch(() => {});
    });

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
