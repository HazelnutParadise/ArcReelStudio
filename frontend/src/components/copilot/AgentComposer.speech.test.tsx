import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vite-plus/test";

import { API } from "@/api";
import { useAssistantStore } from "@/stores/assistant-store";
import type { SpeechInputStatus } from "@/types";

import { AgentComposer } from "./AgentComposer";

function status(overrides: Partial<SpeechInputStatus> = {}): SpeechInputStatus {
  return {
    enabled: true,
    state: "ready",
    downloaded_bytes: 100,
    total_bytes: 100,
    error: null,
    gpu_available: false,
    device: null,
    ...overrides,
  };
}

/** 最小的 MediaRecorder 替身：start 后录到一段数据，stop 时依次触发 dataavailable 与 stop。 */
class FakeMediaRecorder {
  static instances: FakeMediaRecorder[] = [];
  state: "inactive" | "recording" = "inactive";
  mimeType = "audio/webm";
  ondataavailable: ((event: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  constructor(readonly stream: MediaStream) {
    FakeMediaRecorder.instances.push(this);
  }
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["voice"], { type: "audio/webm" }) });
    this.onstop?.();
  }
}

const stopTrack = vi.fn();
const getUserMedia = vi.fn();

function renderComposer() {
  return render(
    <AgentComposer
      disabled={false}
      running={false}
      sending={false}
      placeholder="输入消息"
      onSend={vi.fn().mockResolvedValue(true)}
      onInterrupt={vi.fn()}
      onWithdrawQueued={vi.fn().mockResolvedValue(undefined)}
      onResendQueued={vi.fn().mockResolvedValue(undefined)}
      onSendQueuedNow={vi.fn().mockResolvedValue(undefined)}
    />,
  );
}

describe("AgentComposer 语音输入", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useAssistantStore.setState(useAssistantStore.getInitialState(), true);
    FakeMediaRecorder.instances = [];
    stopTrack.mockReset();
    getUserMedia.mockReset().mockResolvedValue({ getTracks: () => [{ stop: stopTrack }] });
    vi.stubGlobal("MediaRecorder", FakeMediaRecorder);
    Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia } });
    vi.spyOn(API, "getSpeechInputStatus").mockResolvedValue(status());
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("服务端关闭语音输入时不显示麦克风按钮", async () => {
    vi.mocked(API.getSpeechInputStatus).mockResolvedValue(status({ enabled: false }));
    renderComposer();
    await waitFor(() => expect(API.getSpeechInputStatus).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: "语音输入" })).not.toBeInTheDocument();
  });

  it("录音后转写结果接在输入框文字后面，由用户检查后再发送", async () => {
    const transcribe = vi.spyOn(API, "transcribeSpeech").mockResolvedValue({ text: "帮我写第一集" });
    const user = userEvent.setup();
    renderComposer();
    const textarea = screen.getByRole("combobox", { name: "Agent 输入" });
    await user.type(textarea, "你好");

    await user.click(await screen.findByRole("button", { name: "语音输入" }));
    const stop = await screen.findByRole("button", { name: "停止录音并转成文字" });
    expect(stop).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("status")).toHaveTextContent("录音中");

    await user.click(stop);

    await waitFor(() => expect(textarea).toHaveValue("你好帮我写第一集"));
    expect(transcribe).toHaveBeenCalledOnce();
    expect(transcribe.mock.calls[0][0]).toBeInstanceOf(Blob);
    expect(stopTrack).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "语音输入" })).toHaveAttribute("aria-pressed", "false");
  });

  it("取消录音不转写", async () => {
    const transcribe = vi.spyOn(API, "transcribeSpeech");
    const user = userEvent.setup();
    renderComposer();

    await user.click(await screen.findByRole("button", { name: "语音输入" }));
    await user.click(await screen.findByRole("button", { name: "取消" }));

    expect(await screen.findByRole("button", { name: "语音输入" })).toBeEnabled();
    expect(transcribe).not.toHaveBeenCalled();
    expect(stopTrack).toHaveBeenCalled();
  });

  it("麦克风权限被拒时说明怎么允许", async () => {
    getUserMedia.mockRejectedValue(new DOMException("denied", "NotAllowedError"));
    const user = userEvent.setup();
    renderComposer();

    await user.click(await screen.findByRole("button", { name: "语音输入" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("麦克风权限被阻止了");
    expect(FakeMediaRecorder.instances).toHaveLength(0);
  });

  it("不是安全来源时说明要用 HTTPS", async () => {
    Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: undefined });
    vi.stubGlobal("isSecureContext", false);
    const user = userEvent.setup();
    renderComposer();

    await user.click(await screen.findByRole("button", { name: "语音输入" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("HTTPS");
  });

  it("转写失败时显示服务端的原因", async () => {
    vi.spyOn(API, "transcribeSpeech").mockRejectedValue(new Error("无法读取这段录音，请重新录制"));
    const user = userEvent.setup();
    renderComposer();

    await user.click(await screen.findByRole("button", { name: "语音输入" }));
    await user.click(await screen.findByRole("button", { name: "停止录音并转成文字" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("无法读取这段录音");
  });

  it("没听到说话时提示再试一次", async () => {
    vi.spyOn(API, "transcribeSpeech").mockResolvedValue({ text: "  " });
    const user = userEvent.setup();
    renderComposer();

    await user.click(await screen.findByRole("button", { name: "语音输入" }));
    await user.click(await screen.findByRole("button", { name: "停止录音并转成文字" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("没有听到说话声");
  });

  it("第一次使用先下载模型并显示进度，下载完成后提示再按一次", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const getStatus = vi.mocked(API.getSpeechInputStatus);
    getStatus.mockResolvedValue(status({ state: "missing", downloaded_bytes: 0 }));
    const prepare = vi
      .spyOn(API, "prepareSpeechInput")
      .mockResolvedValue(status({ state: "downloading", downloaded_bytes: 25, total_bytes: 100 }));
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    renderComposer();

    await user.click(await screen.findByRole("button", { name: "语音输入" }));

    expect(prepare).toHaveBeenCalledOnce();
    expect(await screen.findByRole("status")).toHaveTextContent("语音模型下载中 25%");
    expect(screen.getByRole("button", { name: "语音输入" })).toBeDisabled();
    expect(getUserMedia).not.toHaveBeenCalled();

    getStatus.mockResolvedValue(status({ state: "downloading", downloaded_bytes: 60, total_bytes: 100 }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_000);
    });
    expect(screen.getByRole("status")).toHaveTextContent("语音模型下载中 60%");

    getStatus.mockResolvedValue(status());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_000);
    });
    expect(screen.getByRole("status")).toHaveTextContent("语音模型已准备好");
    expect(screen.getByRole("button", { name: "语音输入" })).toBeEnabled();
  });

  it("磁盘不够等下载错误直接显示", async () => {
    vi.mocked(API.getSpeechInputStatus).mockResolvedValue(status({ state: "missing" }));
    vi.spyOn(API, "prepareSpeechInput").mockRejectedValue(new Error("磁盘空间不足，无法下载语音模型"));
    const user = userEvent.setup();
    renderComposer();

    await user.click(await screen.findByRole("button", { name: "语音输入" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("磁盘空间不足");
  });

  it("等麦克风授权时连点不会开出第二支录音", async () => {
    let grant: (stream: unknown) => void = () => {};
    getUserMedia.mockReturnValue(new Promise((resolve) => (grant = resolve)));
    const user = userEvent.setup();
    renderComposer();
    const mic = await screen.findByRole("button", { name: "语音输入" });

    await user.click(mic);
    await waitFor(() => expect(getUserMedia).toHaveBeenCalledOnce());
    expect(mic).toBeDisabled();
    await user.click(mic);

    await act(async () => grant({ getTracks: () => [{ stop: stopTrack }] }));
    expect(await screen.findByRole("button", { name: "停止录音并转成文字" })).toBeEnabled();
    expect(getUserMedia).toHaveBeenCalledOnce();
    expect(FakeMediaRecorder.instances).toHaveLength(1);
  });

  it("下载中途服务重启时提示再按一次继续下载", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const getStatus = vi.mocked(API.getSpeechInputStatus);
    getStatus.mockResolvedValue(status({ state: "missing", downloaded_bytes: 0 }));
    vi.spyOn(API, "prepareSpeechInput").mockResolvedValue(status({ state: "downloading", downloaded_bytes: 10 }));
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    renderComposer();

    await user.click(await screen.findByRole("button", { name: "语音输入" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_000);
    });

    expect(await screen.findByRole("alert")).toHaveTextContent("语音模型下载中断了");
    expect(screen.getByRole("button", { name: "语音输入" })).toBeEnabled();
  });
});
