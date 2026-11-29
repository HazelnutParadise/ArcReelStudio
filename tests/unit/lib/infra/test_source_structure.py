from lib.infra.source_structure import episode_headings, has_story_text, skip_filler


def test_episode_headings_require_a_whole_heading_line():
    text = "## 第1集 重逢\n他说起第2集的剧情。\n第二集：离别\nEP.3\n"
    assert [h.title for h in episode_headings(text)] == ["第1集 重逢", "第二集：离别", "EP.3"]


def test_skip_filler_stops_at_next_story_line():
    text = "甲说话。\n\n---\n\n## 第2集\n"
    end = text.index("。") + 1
    assert skip_filler(text, end, len(text)) == text.index("## 第2集")
    assert skip_filler(text, 0, len(text)) == 0


def test_has_story_text_ignores_separators():
    assert not has_story_text("\n\n---\n* * *\n")
    assert has_story_text("\n---\n尾声\n")
