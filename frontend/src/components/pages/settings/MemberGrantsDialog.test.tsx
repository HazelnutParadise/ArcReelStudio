import { act, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vite-plus/test";

import { API } from "@/api";
import type { MemberGrants, MemberInfo } from "@/types";

import { MemberGrantsDialog } from "./MemberGrantsDialog";

function member(id: string, username: string): MemberInfo {
  return { id, username, role: "member", is_active: true, created_at: "2026-11-01T00:00:00Z" };
}

function grants(projectName: string): MemberGrants {
  return { projects: [{ project_name: projectName, permission: "edit" }], series: [] } as MemberGrants;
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

const ALICE = member("u1", "alice");
const BOB = member("u2", "bob");

describe("MemberGrantsDialog", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(API, "listProjects").mockResolvedValue({
      projects: [{ name: "demo", title: "Demo" }],
    } as Awaited<ReturnType<typeof API.listProjects>>);
    vi.spyOn(API, "listSeries").mockResolvedValue({ series: [] });
  });

  it("换成另一位成员后，先发出但较晚回来的上一位结果不会盖掉新的", async () => {
    const first = deferred<MemberGrants>();
    vi.spyOn(API, "getMemberGrants").mockImplementation((id) =>
      id === ALICE.id ? first.promise : Promise.resolve({ projects: [], series: [] }),
    );

    const { rerender } = render(<MemberGrantsDialog member={ALICE} onClose={() => {}} />);
    rerender(<MemberGrantsDialog member={BOB} onClose={() => {}} />);
    expect(await screen.findByText("bob 可用的项目与系列")).toBeInTheDocument();
    expect(await screen.findByRole("combobox", { name: "Demo 的权限" })).toHaveTextContent("不开放");

    await act(async () => {
      first.resolve(grants("demo"));
      await first.promise;
    });

    expect(screen.getByRole("combobox", { name: "Demo 的权限" })).toHaveTextContent("不开放");
  });

  it("较早的请求在被中止后失败，不会显示读取失败", async () => {
    const first = deferred<MemberGrants>();
    vi.spyOn(API, "getMemberGrants").mockImplementation((id) =>
      id === ALICE.id ? first.promise : Promise.resolve({ projects: [], series: [] }),
    );

    const { rerender } = render(<MemberGrantsDialog member={ALICE} onClose={() => {}} />);
    rerender(<MemberGrantsDialog member={BOB} onClose={() => {}} />);
    expect(await screen.findByRole("combobox", { name: "Demo 的权限" })).toBeInTheDocument();

    await act(async () => {
      first.reject(new Error("aborted"));
      await first.promise.catch(() => {});
    });

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("关闭（卸载）后才回来的请求不会再更新状态，也不会报错", async () => {
    const slow = deferred<MemberGrants>();
    vi.spyOn(API, "getMemberGrants").mockReturnValue(slow.promise);
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});

    const { rerender } = render(<MemberGrantsDialog member={ALICE} onClose={() => {}} />);
    rerender(<MemberGrantsDialog member={null} onClose={() => {}} />);
    await act(async () => {
      slow.resolve(grants("demo"));
      await slow.promise;
    });

    expect(consoleError).not.toHaveBeenCalled();
  });
});
