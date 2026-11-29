import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { API } from "@/api";
import type { SpeechInputStatus } from "@/types";
import { errMsg } from "@/utils/async";

/** 单段录音的时长上限；与服务端转写上限（180 秒）留出余量，到点自动停止并转写。 */
export const MAX_RECORDING_MS = 170_000;
/** 模型下载中轮询进度的间隔。 */
const DOWNLOAD_POLL_MS = 2_000;

export type SpeechInputPhase = "idle" | "starting" | "downloading" | "recording" | "transcribing";

export interface SpeechInputController {
  /** 服务端开启了语音输入；读取失败或关闭时为 false，输入框不显示麦克风按钮。 */
  available: boolean;
  phase: SpeechInputPhase;
  /** 模型下载进度（0–100），只在 downloading 时有意义。 */
  downloadPercent: number;
  /** 最近一次失败的说明；开始新的操作时清空。 */
  error: string | null;
  /** 一次性提示（如模型已下载完成）；开始新的操作时清空。 */
  notice: string | null;
  /** 麦克风按钮：空闲时开始录音（模型未就位则先下载），录音中则停止并转写。 */
  toggle: () => void;
  /** 放弃这次录音，不转写。 */
  cancel: () => void;
}

function percentOf(status: SpeechInputStatus): number {
  return status.total_bytes > 0 ? Math.floor((status.downloaded_bytes / status.total_bytes) * 100) : 0;
}

function micErrorKey(err: unknown): string {
  const name = err instanceof DOMException ? err.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") return "speech_mic_permission_denied";
  if (name === "NotFoundError" || name === "OverconstrainedError") return "speech_mic_not_found";
  if (name === "NotReadableError") return "speech_mic_busy";
  return "speech_mic_failed";
}

/**
 * Agent 输入框的语音输入：录音交给服务端本机转写，转写结果经 ``onTranscript`` 交回输入框，由用户检查后再发送。
 *
 * 浏览器只在安全来源（HTTPS 或 localhost）提供麦克风；不是安全来源时按钮仍显示，按下后说明原因。
 */
export function useSpeechInput(onTranscript: (text: string) => void): SpeechInputController {
  const { t } = useTranslation("dashboard");
  const [available, setAvailable] = useState(false);
  const [phase, setPhase] = useState<SpeechInputPhase>("idle");
  const [downloadPercent, setDownloadPercent] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const discardRef = useRef(false);
  const stopTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const mountedRef = useRef(true);
  const onTranscriptRef = useRef(onTranscript);
  useEffect(() => {
    onTranscriptRef.current = onTranscript;
  }, [onTranscript]);

  useEffect(() => {
    mountedRef.current = true;
    let cancelled = false;
    const controller = new AbortController();
    API.getSpeechInputStatus({ signal: controller.signal })
      .then((status) => {
        if (!cancelled) setAvailable(status.enabled);
      })
      .catch(() => {
        // 读取失败只是不提供语音输入
      });
    return () => {
      cancelled = true;
      mountedRef.current = false;
      controller.abort();
      abortRef.current?.abort();
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
      if (stopTimerRef.current) clearTimeout(stopTimerRef.current);
      discardRef.current = true;
      if (recorderRef.current?.state === "recording") recorderRef.current.stop();
      streamRef.current?.getTracks().forEach((track) => track.stop());
    };
  }, []);

  const releaseStream = () => {
    if (stopTimerRef.current) clearTimeout(stopTimerRef.current);
    stopTimerRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    recorderRef.current = null;
  };

  const transcribe = useCallback(
    async (audio: Blob) => {
      setPhase("transcribing");
      const controller = new AbortController();
      abortRef.current = controller;
      try {
        const { text } = await API.transcribeSpeech(audio, { signal: controller.signal });
        if (!mountedRef.current) return;
        if (text.trim()) onTranscriptRef.current(text.trim());
        else setError(t("speech_no_speech"));
      } catch (err) {
        if (!mountedRef.current || controller.signal.aborted) return;
        setError(t("speech_transcribe_failed", { message: errMsg(err) }));
      } finally {
        if (mountedRef.current) setPhase("idle");
      }
    },
    [t],
  );

  const startRecording = useCallback(async () => {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setPhase("idle");
      setError(t(window.isSecureContext ? "speech_mic_unsupported" : "speech_mic_insecure"));
      return;
    }
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      if (mountedRef.current) {
        setPhase("idle");
        setError(t(micErrorKey(err)));
      }
      return;
    }
    if (!mountedRef.current) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    const recorder = new MediaRecorder(stream);
    streamRef.current = stream;
    recorderRef.current = recorder;
    chunksRef.current = [];
    discardRef.current = false;
    recorder.ondataavailable = (event) => {
      if (event.data.size > 0) chunksRef.current.push(event.data);
    };
    recorder.onstop = () => {
      const discarded = discardRef.current;
      const audio = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
      chunksRef.current = [];
      releaseStream();
      if (!mountedRef.current) return;
      if (discarded) {
        setPhase("idle");
        return;
      }
      if (audio.size === 0) {
        setError(t("speech_no_speech"));
        setPhase("idle");
        return;
      }
      void transcribe(audio);
    };
    recorder.start();
    setPhase("recording");
    stopTimerRef.current = setTimeout(() => {
      if (recorder.state === "recording") recorder.stop();
    }, MAX_RECORDING_MS);
  }, [t, transcribe]);

  const pollDownload = useCallback(() => {
    const poll = () => {
      pollTimerRef.current = setTimeout(() => {
        API.getSpeechInputStatus()
          .then((status) => {
            if (!mountedRef.current) return;
            if (status.state === "downloading") {
              setDownloadPercent(percentOf(status));
              poll();
              return;
            }
            setPhase("idle");
            if (status.state === "ready") setNotice(t("speech_model_ready"));
            else if (status.state === "missing") setError(t("speech_model_download_interrupted"));
            else setError(t("speech_model_download_failed", { message: status.error ?? "" }));
          })
          .catch((err: unknown) => {
            if (!mountedRef.current) return;
            setPhase("idle");
            setError(t("speech_model_download_failed", { message: errMsg(err) }));
          });
      }, DOWNLOAD_POLL_MS);
    };
    poll();
  }, [t]);

  const start = useCallback(async () => {
    // 查状态与等麦克风授权期间按钮停用，连点不会开出第二支录音
    setPhase("starting");
    setError(null);
    setNotice(null);
    let status: SpeechInputStatus;
    try {
      status = await API.getSpeechInputStatus();
      if (status.state !== "ready") status = await API.prepareSpeechInput();
    } catch (err) {
      if (mountedRef.current) {
        setPhase("idle");
        setError(t("speech_model_download_failed", { message: errMsg(err) }));
      }
      return;
    }
    if (!mountedRef.current) return;
    if (status.state === "ready") {
      await startRecording();
      return;
    }
    // 第一次使用：模型在后台下载，下载完成后提示再按一次开始录音
    setDownloadPercent(percentOf(status));
    setPhase("downloading");
    pollDownload();
  }, [pollDownload, startRecording, t]);

  const toggle = useCallback(() => {
    if (phase === "recording") {
      recorderRef.current?.stop();
      return;
    }
    if (phase === "idle") void start();
  }, [phase, start]);

  const cancel = useCallback(() => {
    if (phase !== "recording") return;
    discardRef.current = true;
    recorderRef.current?.stop();
  }, [phase]);

  return { available, phase, downloadPercent, error, notice, toggle, cancel };
}
