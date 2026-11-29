"""分镜视觉层的一致性检查：运镜矛盾与画面文字出处。"""

from __future__ import annotations

from lib.script.storyboard_consistency import (
    WARN_STORYBOARD_CAMERA_MOTION_CONFLICT,
    WARN_STORYBOARD_ON_SCREEN_TEXT_UNSOURCED,
    storyboard_consistency_warnings,
)


def _scene(scene_id: str, *, scene: str = "她站在客厅", action: str = "她低头看手机", camera: str = "Static", **fields):
    return {
        "scene_id": scene_id,
        "characters_in_scene": [],
        "image_prompt": {"scene": scene, "composition": {"shot_type": "Close-up", "lighting": "", "ambiance": ""}},
        "video_prompt": {"action": action, "camera_motion": camera, "ambiance_audio": ""},
        **fields,
    }


def _keys(warnings: list[dict]) -> list[str]:
    return [warning["key"] for warning in warnings]


class TestCameraMotionConflict:
    def test_static_camera_with_moving_action_is_flagged(self):
        script = {"scenes": [_scene("E1S01", action="她抬起头，镜头缓缓推近她的脸")]}
        assert storyboard_consistency_warnings(script) == [
            {
                "key": WARN_STORYBOARD_CAMERA_MOTION_CONFLICT,
                "params": {"unit_id": "E1S01", "camera_motion": "Static", "phrase": "镜头缓缓推"},
            }
        ]

    def test_traditional_and_english_phrasings_are_flagged(self):
        script = {
            "scenes": [
                _scene("E1S01", action="鏡頭緩緩拉遠，她轉身離開"),
                _scene("E1S02", action="The camera slowly pushes in on her face."),
            ]
        }
        assert _keys(storyboard_consistency_warnings(script)) == [WARN_STORYBOARD_CAMERA_MOTION_CONFLICT] * 2

    def test_moving_camera_with_static_claim_is_flagged(self):
        script = {"scenes": [_scene("E1S01", action="固定镜头，她慢慢坐下", camera="Push In")]}
        [warning] = storyboard_consistency_warnings(script)
        assert warning["params"] == {"unit_id": "E1S01", "camera_motion": "Push In", "phrase": "固定镜头"}

    def test_consistent_or_unrelated_wording_is_not_flagged(self):
        script = {
            "scenes": [
                _scene("E1S01", action="她推开门走进镜头前的光里", camera="Static"),
                _scene("E1S02", action="她转身离开", camera="Pull Out"),
                _scene("E1S03", action="镜头推近", camera="Push In"),
            ]
        }
        assert storyboard_consistency_warnings(script) == []

    def test_text_form_and_pending_prompts_are_skipped(self):
        script = {
            "scenes": [{**_scene("E1S01"), "video_prompt": "镜头推近"}, {**_scene("E1S02"), "video_prompt": None}]
        }
        assert storyboard_consistency_warnings(script) == []


class TestOnScreenText:
    def test_quoted_text_absent_from_source_is_flagged(self):
        item = _scene(
            "E1S01",
            scene="手机屏幕上显示「未中獎」三个字",
            utterances=[{"kind": "voiceover", "speaker": None, "text": "屏幕上写着：沒有中獎。"}],
        )
        assert storyboard_consistency_warnings({"scenes": [item]}) == [
            {"key": WARN_STORYBOARD_ON_SCREEN_TEXT_UNSOURCED, "params": {"unit_id": "E1S01", "text": "未中獎"}}
        ]

    def test_verbatim_quote_from_source_passes(self):
        item = _scene("E1S01", scene="屏幕上显示「沒有中獎」", source_text="她盯着屏幕：沒 有中獎")
        assert storyboard_consistency_warnings({"scenes": [item]}) == []

    def test_narration_segments_compare_against_novel_text_and_dedupe(self):
        item = {
            "segment_id": "E1S01",
            "novel_text": "招牌上写着“老街面馆”。",
            "image_prompt": {"scene": "招牌写着“老街面馆”，旁边贴着「今日公休」", "composition": {}},
            "video_prompt": {"action": "风吹动「今日公休」的纸条", "camera_motion": "Static", "ambiance_audio": ""},
        }
        warnings = storyboard_consistency_warnings({"segments": [item]})
        assert [w["params"]["text"] for w in warnings] == ["今日公休"]

    def test_unit_ids_limit_the_check(self):
        script = {"scenes": [_scene("E1S01", action="镜头推近"), _scene("E1S02", action="镜头推近")]}
        warnings = storyboard_consistency_warnings(script, unit_ids={"E1S02"})
        assert [w["params"]["unit_id"] for w in warnings] == ["E1S02"]

    def test_reference_video_scripts_have_no_storyboard_items(self):
        assert storyboard_consistency_warnings({"video_units": [{"unit_id": "E1U01", "text": "镜头推近"}]}) == []
