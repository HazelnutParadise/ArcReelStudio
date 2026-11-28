"""守卫：server/ 里直接回给用户的文案不写死中文，一律走 lib/i18n 的文案键。

扫描 ``HTTPException(detail=...)`` 与 ``PlainTextResponse(...)`` 的字面文案（含 f-string 的固定片段），
以及 ``server/routers/`` 里任何调用的 ``detail=`` / ``message=`` 关键字参数（含 ``refused_ticket(detail=...)``）。

不在此列：``server/media_tools/``、``server/services/admission/`` 等 Agent 工具返回的问题详情。界面只把它们放进
折叠的技术详情块（``frontend/src/components/workflow/ProblemList.tsx``），面向用户的摘要由失败码渲染。
领域异常的诊断文本同理，不直接作为响应文案回给用户。
"""

import ast
import re
from pathlib import Path

SERVER = Path(__file__).resolve().parents[3] / "server"
CJK = re.compile("[㐀-鿿豈-﫿　-〿＀-￯]")

#: (相对 server/ 的路径, 文案片段, 理由)
ALLOWLIST: list[tuple[str, str, str]] = []


def _user_text_nodes(call: ast.Call, *, in_routers: bool) -> list[ast.expr]:
    name = call.func.id if isinstance(call.func, ast.Name) else getattr(call.func, "attr", "")
    if in_routers and name != "HTTPException":
        keyword_nodes = [kw.value for kw in call.keywords if kw.arg in {"detail", "message"}]
        if keyword_nodes:
            return keyword_nodes
    if name == "HTTPException":
        nodes = [kw.value for kw in call.keywords if kw.arg == "detail"]
        return nodes or call.args[1:2]
    if name == "PlainTextResponse":
        return call.args[:1]
    return []


def _hardcoded_cjk() -> list[str]:
    found: list[str] = []
    for path in sorted(SERVER.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        rel = path.relative_to(SERVER).as_posix()
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call):
                continue
            for node in _user_text_nodes(call, in_routers=rel.startswith("routers/")):
                for part in ast.walk(node):
                    if isinstance(part, ast.Constant) and isinstance(part.value, str) and CJK.search(part.value):
                        text = part.value.strip()
                        if not any(rel == f and fragment in text for f, fragment, _ in ALLOWLIST):
                            found.append(f"server/{rel}:{part.lineno}  {text[:50]}")
    return found


def test_user_facing_http_text_is_not_hardcoded_chinese():
    assert _hardcoded_cjk() == [], (
        "回给用户的文案请加到 lib/i18n 各语言的 errors.py，经 Translator 或 ApiError 的文案键输出"
    )


def test_allowlist_entries_have_reasons():
    assert all(reason.strip() for _, _, reason in ALLOWLIST)
