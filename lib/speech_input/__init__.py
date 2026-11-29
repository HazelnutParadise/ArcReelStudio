"""Agent 输入框的语音输入：录音在服务端本机转写成文字，不经云端接口。

转写用联发科 Breeze-ASR-25（以 Whisper large-v2 微调，针对台湾华语与中英夹杂）的 CTranslate2 转换版，经
faster-whisper 运行。模型权重在第一次使用时下载到数据根的 ``models/`` 下；检测到 NVIDIA GPU 时另下载
CUDA 运行库并改用 GPU，Apple Silicon 直接用 MPS；失败或没有 GPU 时用 CPU。
"""
