---
id: text/source_overview
category: text
title: 源文总览
description: 从项目源文提炼项目概述（故事梗概、题材、主题、世界观与源语言），供之后所有生成环节的提示词使用。
i18n:
  zh-TW:
    title: "原文總覽"
    description: "從專案原文整理出專案概述（故事大綱、題材、主題、世界觀與原文語言），供之後所有生成步驟的提示詞使用。"
    slots:
      source_kind: "原文類型"
      target_language: "輸出語言，用專案的原文語言，預設為中文"
      source_content: "專案 source 資料夾下所有原文合併後的內容"
      ideation: "專案的創作構想，沒有時為空"
  en:
    title: "Source overview"
    description: "Distills a project overview from the source text (synopsis, genre, themes, setting and source language) for the prompts of every later generation step."
    slots:
      source_kind: "Source type"
      target_language: "Output language, the project's source language, Chinese by default"
      source_content: "All source text in the project's source folder, joined together"
      ideation: "The project's story idea, empty when there is none"
  ru:
    title: "Обзор источника"
    description: "Составляет обзор проекта по исходному тексту (синопсис, жанр, темы, мир и язык источника) для промптов всех последующих этапов генерации."
    slots:
      source_kind: "Тип источника"
      target_language: "Язык вывода — язык источника проекта, по умолчанию китайский"
      source_content: "Весь исходный текст из папки source проекта, объединённый вместе"
      ideation: "Замысел проекта, пусто, если его нет"
  vi:
    title: "Tổng quan nguồn"
    description: "Rút ra tổng quan dự án từ văn bản nguồn (tóm tắt, thể loại, chủ đề, thế giới và ngôn ngữ nguồn) để dùng trong prompt của mọi bước tạo sau đó."
    slots:
      source_kind: "Loại nguồn"
      target_language: "Ngôn ngữ đầu ra, lấy ngôn ngữ nguồn của dự án, mặc định là tiếng Trung"
      source_content: "Toàn bộ văn bản nguồn trong thư mục source của dự án, nối lại với nhau"
      ideation: "Ý tưởng sáng tác của dự án, để trống khi chưa có"
stage: source_overview
invoked_by:
  kind: user_action
  name: source_overview
applies_to:
  source_kind:
  - novel
  - screenplay
output_schema: lib.project.project_manager:ProjectOverview
slots:
  source_kind: 源文类型
  target_language: 输出语言，取项目源语言，缺省为中文
  source_content: 项目 source 目录下全部源文拼接的正文
  ideation: 项目的创作构想，没有时为空
protected: false
---
{{ variant("text/source_overview/task", source_kind) }}

**输出语言**：所有字符串值必须使用 {{ target_language }}；JSON 键名 / 枚举值保持英文。
**故事时间（time_setting）**：之后每个画面都按它决定季节元素（虫鸣、衣着、植被、天色），请从原文的月份、节日、天气、衣着、作物等线索判断故事发生的季节与时段，写成具体说明（如「二月下旬，农历年后的冬末，入夜寒冷」）；故事跨越多个季节时按先后写出；找不到线索时留空，不要猜。
{% if ideation %}

**创作构想**（作者对这部作品定下的方向）：原文没有写到的部分按构想补足，两者冲突时以构想为准；只有构想、没有原文时，直接按构想填写各字段。

{{ ideation }}
{% endif %}

{{ source_content }}
