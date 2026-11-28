"""守卫：任务执行路径上，应用自己写的失败不把中文写进异常消息。

任务失败原文（``str(exc)``）在 ``encode_task_failure_message`` 里原样透传到任务列表，用户切到繁体中文、英文等语言
也只会看到写死的中文。所以任务执行路径（队列执行器、各类供应商后端、生成与自定义供应商的运行时）里，
抛出异常时不能把中文字面量放进参数：应用自己的失败抛 ``lib.infra.app_failures`` 的异常，文案进 ``lib/i18n``。

本测试静态扫描这些目录里的两类写法：

- ``raise X(<含中日韩字符的字面量或 f-string>)``，``X`` 不是 ``lib.infra.app_failures`` 的类；
- 名字里带 ``failure`` 的函数 ``return`` 含中日韩字符的字符串（供应商轮询的失败原因由这类函数给出，再被抛出）。

静态规则覆盖不到的：目录之外的路径（见下方 ``SCOPE``）、经变量间接组装的消息、第三方库抛出的异常。
这些靠评审与 ``ALLOWLIST`` 登记的理由兜底，规则只拦「在这些目录里新写一句中文异常」这个最常见的回退。
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CJK = re.compile("[㐀-鿿豈-﫿　-〿＀-￯]")

#: 任务执行路径：队列执行器、各类供应商后端、生成与自定义供应商运行时、语音处理、资产衍生。
SCOPE = (
    "server/services/tasks",
    "lib/backends",
    "lib/generation",
    "lib/custom_provider",
    "lib/speech",
    "lib/project/asset_derivatives.py",
)

#: 这些类自带文案键，不会把中文写进消息。
LOCALIZED_CLASSES = frozenset(
    {
        "AppFailure",
        "AppValueError",
        "AppRuntimeError",
        "AppTimeoutError",
        "AppKeyError",
        "AppFileNotFoundError",
        "ProviderCredentialMissingError",
        "VertexCredentialMissingError",
    }
)

#: (相对仓库根的路径, 消息片段, 理由)。只登记不会在任务失败里露给用户的写法。
ALLOWLIST: list[tuple[str, str, str]] = [
    # 服务端自己拼的任务载荷缺字段：只会是程序错误，用户操作触发不了
    (
        "server/services/tasks/generation_tasks.py",
        "voice sample 任务需要",
        "载荷由 voice-sample 入队端点构造，缺字段是程序错误",
    ),
    ("server/services/tasks/generation_tasks.py", "tts task 需要 payload", "载荷由入队端点构造，缺字段是程序错误"),
    ("server/services/tasks/music_task.py", "task 需要 payload.prompt", "载荷由入队端点构造，缺字段是程序错误"),
    # 开发者断言：装配或类型表写错时抛，运行中的用户操作触发不了
    (
        "lib/backends/kling_backend_base.py",
        "未知 Kling auth_mode",
        "auth_mode 由装配层按连线类型写入，未知值是程序错误",
    ),
    ("lib/backends/providers.py", "必须成对提供", "调用方传参约束，程序错误"),
    ("lib/backends/text_backends/ark.py", "structured 模式要求", "调用方传参约束，程序错误"),
    ("lib/backends/text_backends/base.py", "TextTaskType 成员未归档", "枚举与分档表不同步，启动期程序错误"),
    (
        "lib/backends/text_backends/base.py",
        "检测到 schema 中的循环引用",
        "Agent 工具的结构化输出 schema 自检，程序错误",
    ),
    ("lib/backends/video_backends/ark.py", "需要指定模型", "装配层总会给出模型，缺失是程序错误"),
    ("lib/backends/video_backends/openai.py", "需要指定模型", "装配层总会给出模型，缺失是程序错误"),
    ("lib/backends/video_backends/grok.py", "不支持 resume_video", "续跑入口按能力表先拒绝，这里是兜底断言"),
    ("lib/backends/video_backends/vidu.py", "暂不支持 resume_video", "续跑入口按能力表先拒绝，这里是兜底断言"),
    ("lib/custom_provider/capabilities.py", "通道事实覆盖键", "声明表自检，启动期程序错误"),
    ("lib/custom_provider/builtin_definitions.py", "随版定义", "随版发布的定义文件自检，发布前由测试拦住"),
    ("lib/custom_provider/endpoints.py", "随版定义", "随版发布的定义文件自检，发布前由测试拦住"),
    ("lib/custom_provider/comfyui/inference_rules.py", ".json 提到", "随版 workflow 定义自检，发布前由测试拦住"),
    ("lib/custom_provider/discovery.py", "不支持的 discovery_format", "声明里的取值由保存期校验，未知值是程序错误"),
    ("lib/custom_provider/endpoint_test/trial_run.py", "不是", "测试连接的响应体类型自检，按 TypeError 给开发者"),
    ("lib/speech/speech_composition/__init__.py", "未知剧本骨架", "剧本骨架枚举自检，程序错误"),
    # Agent 工具的入参校验与结构化输出：回给 Agent 的是 ToolProblem 详情，语言由提示模板决定
    ("lib/generation/generation_result.py", "必须是 ID 数组", "Agent 工具入参校验"),
    ("lib/generation/generation_result.py", "不能为空数组", "Agent 工具入参校验"),
    ("lib/generation/generation_result.py", "显式 ID 集合不能为空", "Agent 工具入参校验"),
    (
        "lib/backends/text_backends/base.py",
        "prompt 注入降级",
        "文本管线的降级诊断，进 StructuredOutputExhaustedError 后交给 Agent 工具",
    ),
    (
        "lib/backends/text_backends/instructor_support.py",
        "降级链各档重试耗尽",
        "文本管线的降级诊断，进 StructuredOutputExhaustedError 后交给 Agent 工具",
    ),
    ("lib/project/asset_derivatives.py", "不是合法的衍生资产图 id", "资产图 id 解析校验，调用方是 HTTP 与 Agent 层"),
    ("lib/project/asset_derivatives.py", "必须是对象", "Agent 写入衍生表的入参校验（见函数文档）"),
    ("lib/project/asset_derivatives.py", "含规范化后冲突的衍生名", "Agent 写入衍生表的入参校验"),
    ("lib/project/asset_derivatives.py", "含不可写字段", "Agent 写入衍生表的入参校验"),
    ("lib/project/asset_derivatives.py", "必须是字符串", "Agent 写入衍生表的入参校验"),
    ("lib/project/asset_derivatives.py", "衍生名", "Agent 写入衍生表的入参校验"),
]


def _files() -> list[Path]:
    files: list[Path] = []
    for entry in SCOPE:
        path = ROOT / entry
        files.extend(sorted(path.rglob("*.py")) if path.is_dir() else [path])
    return files


def _cjk_text(node: ast.AST) -> str | None:
    for part in ast.walk(node):
        if isinstance(part, ast.Constant) and isinstance(part.value, str) and CJK.search(part.value):
            return part.value.strip()
    return None


def _class_name(call: ast.Call) -> str:
    func = call.func
    return func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")


def _hits() -> list[tuple[str, int, str]]:
    """(路径, 行号, 含中文的消息片段)。"""
    found: list[tuple[str, int, str]] = []
    for path in _files():
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            text = None
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                call = node.exc
                # 带 key= 的异常（如 ScriptEditError）由文案键渲染，位置参数只是日志诊断
                if _class_name(call) in LOCALIZED_CLASSES or any(kw.arg == "key" for kw in call.keywords):
                    continue
                text = _cjk_text(call)
            elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and "failure" in node.name:
                for ret in ast.walk(node):
                    if isinstance(ret, ast.Return) and ret.value is not None:
                        text = text or _cjk_text(ret.value)
            if text is not None:
                found.append((rel, node.lineno, text))
    return found


def _allowed(rel: str, text: str) -> bool:
    return any(rel == f and fragment in text for f, fragment, _ in ALLOWLIST)


def test_task_execution_paths_do_not_raise_hardcoded_chinese():
    violations = [f"{rel}:{line}  {text[:50]}" for rel, line, text in _hits() if not _allowed(rel, text)]
    assert violations == [], (
        "任务失败文案请走 lib.infra.app_failures：在 APP_FAILURE_ACTIONS 登记失败码，"
        "并在 lib/i18n 各语言的 errors.py 加同名文案键；确属开发者断言时登记到本文件 ALLOWLIST 并写明理由"
    )


def test_allowlist_entries_are_still_needed_and_explained():
    assert all(reason.strip() for _, _, reason in ALLOWLIST)
    hits = _hits()
    stale = [
        (f, fragment) for f, fragment, _ in ALLOWLIST if not any(f == rel and fragment in text for rel, _, text in hits)
    ]
    assert stale == []
