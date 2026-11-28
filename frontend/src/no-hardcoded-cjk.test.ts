/// <reference types="node" />
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, resolve, sep } from "node:path";
import { parseSync } from "oxc-parser";
import { describe, expect, it } from "vite-plus/test";

// 守卫：前端源码里不能写死用户可见的中文字串。界面文案一律放进 src/i18n/<语言>/，经 t() 取用，
// 否则切到繁体中文、英文等语言时，这些字串仍显示成简体中文。
// 扫描 src 下除 i18n/、测试文件、测试替身（src/test/）与只给测试用的 *-test-utils、*-fixtures 以外的 .ts/.tsx，检查字符串字面量、模板片段、JSX 文本
// 与正则字面量里的中日韩字符；注释不检查。

const SRC = resolve(process.cwd(), "src");
// 汉字（含扩展 A 区与兼容区）、CJK 符号与标点、全角形式
const CJK = /[\u3400-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]/;

type Allowed = { file: string; text: string; reason: string };

// 确实不是「用户可见文案」的少数例外。逐条写明文件、字串与理由；条目不再命中时本测试失败，提示删除。
const ALLOWLIST: Allowed[] = [
  {
    file: "src/components/copilot/AgentQuestionnaire.tsx",
    text: "其他",
    reason:
      "比对 Agent 自己给出的选项标签：Agent 回复的语言由提示模板决定，中文标签「其他」要和 other 一起识别，不是界面文案",
  },
  {
    file: "src/components/canvas/episodes/manual-split-model.ts",
    text: "[。！？!?…]",
    reason: "按中文句末标点切分用户粘贴的原文，是解析规则",
  },
  {
    file: "src/components/canvas/reference/MentionPicker.tsx",
    text: "一-鿿",
    reason: "判断 @ 提及名里的合法字符，CJK 统一表意文字范围是解析规则",
  },
  {
    file: "src/components/canvas/reference/ReferenceVideoCard.tsx",
    text: "一-鿿",
    reason: "判断 @ 提及名里的合法字符，CJK 统一表意文字范围是解析规则",
  },
  {
    file: "src/components/canvas/reference/ReferenceVideoCard.tsx",
    text: "与输入框同步滚动的着色镜像层",
    reason: "data-overflow-ok 是给溢出检查看的开发者标注，不渲染给用户",
  },
  {
    file: "src/components/pages/lobby/Typewriter.tsx",
    text: "[，。！？；：、,.!?;:…—]",
    reason: "打字机效果在标点处停顿，按各语言的标点字符匹配",
  },
  {
    file: "src/components/pages/settings/ProviderCapabilityOverrides.tsx",
    text: "[,，\\s]+",
    reason: "用户输入以全角或半角逗号分隔，两种都要接受",
  },
  {
    file: "src/components/shared/sortable/SortableList.tsx",
    text: "必须放在",
    reason: "SortableList、SortableItem 被误用时抛出的开发者断言错误（共两处），不是用户会遇到的提示",
  },
  {
    file: "src/stores/projects-store.ts",
    text: "refreshProject onError 回调失败",
    reason: "只写进 console.error 的诊断日志，不显示给用户",
  },
  {
    file: "src/utils/reference-mentions.ts",
    text: "：:",
    reason: "说话人 mention 与 { 之间允许的全角、半角冒号，对齐后端解析规则，是解析规则",
  },
];

type AstNode = {
  type: string;
  start: number;
  value?: unknown;
  regex?: { pattern: string };
};

function walk(value: unknown, visit: (node: AstNode) => void): void {
  if (Array.isArray(value)) {
    for (const item of value) walk(item, visit);
    return;
  }
  if (value === null || typeof value !== "object") return;
  if (typeof (value as { type?: unknown }).type === "string") visit(value as AstNode);
  for (const child of Object.values(value)) walk(child, visit);
}

function sourceFiles(dir: string): string[] {
  const files: string[] = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      if (full === join(SRC, "i18n") || full === join(SRC, "test")) continue;
      files.push(...sourceFiles(full));
    } else if (/\.tsx?$/.test(entry.name) && !/(\.(test|spec|d)|-test-utils|-fixtures)\.tsx?$/.test(entry.name)) {
      files.push(full);
    }
  }
  return files;
}

/** 源码里含中日韩字符的字面量文本，附行号。 */
function cjkLiterals(file: string, source: string): { line: number; text: string }[] {
  const { program, errors } = parseSync(file, source);
  if (errors.length > 0) throw new Error(`${file} 解析失败：${errors.map((e) => e.message).join("；")}`);
  const found: { line: number; text: string }[] = [];
  const lineAt = (offset: number) => source.slice(0, offset).split("\n").length;
  walk(program, (node) => {
    let text: string | undefined;
    if (node.type === "Literal" && typeof node.value === "string") text = node.value;
    else if (node.type === "Literal" && node.regex) text = node.regex.pattern;
    else if (node.type === "JSXText" && typeof node.value === "string") text = node.value;
    else if (node.type === "TemplateElement") text = (node.value as { raw: string }).raw;
    if (text !== undefined && CJK.test(text)) found.push({ line: lineAt(node.start), text: text.trim() });
  });
  return found;
}

describe("前端源码不写死用户可见的中文", () => {
  const hits = sourceFiles(SRC).flatMap((file) => {
    const rel = relative(process.cwd(), file).split(sep).join("/");
    return cjkLiterals(file, readFileSync(file, "utf8")).map((hit) => ({ file: rel, ...hit }));
  });

  it("除白名单外没有含中日韩字符的字面量", () => {
    const unexpected = hits
      .filter((hit) => !ALLOWLIST.some((a) => a.file === hit.file && hit.text.includes(a.text)))
      .map((hit) => `${hit.file}:${hit.line}  ${hit.text.slice(0, 60)}`);
    expect(
      unexpected,
      "用户可见的文案请放进 src/i18n/<语言>/ 并经 t() 取用；确属例外时登记到本文件的 ALLOWLIST 并写明理由",
    ).toEqual([]);
  });

  it("白名单条目都还在命中", () => {
    const stale = ALLOWLIST.filter((a) => !hits.some((hit) => hit.file === a.file && hit.text.includes(a.text)));
    expect(stale.map((a) => `${a.file}  ${a.text}`)).toEqual([]);
  });

  it("白名单每条都写了理由", () => {
    expect(ALLOWLIST.filter((a) => a.reason.trim() === "")).toEqual([]);
  });
});
