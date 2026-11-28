"""条目 ID 列表参数按语言的列举分隔符连成一句话里的并列项。"""

import pytest

from lib.db.repositories.display_names import build_display_names
from lib.i18n import _, join_list_params, render_message


def _translator(locale: str):
    return lambda key, **params: _(key, locale=locale, **params)


@pytest.mark.parametrize(
    ("locale", "joined"),
    [("zh", "E1U1、E1U2"), ("zh-TW", "E1U1、E1U2"), ("en", "E1U1, E1U2"), ("vi", "E1U1, E1U2"), ("ru", "E1U1, E1U2")],
)
def test_units_list_uses_the_locale_separator(locale, joined):
    params = join_list_params({"units": ["E1U1", "E1U2"], "kept": ["a", "b"]}, _translator(locale))

    assert params["units"] == joined
    assert params["kept"] == ["a", "b"]


@pytest.mark.parametrize("locale", ["zh", "zh-TW", "en", "vi", "ru"])
def test_rendered_message_carries_the_joined_units(locale):
    names = build_display_names(locale, custom_providers={}, custom_models={})
    message = render_message("final_cut_blocked", {"units": ["E1U1", "E1U2"]}, _translator(locale), names)

    assert _("list_separator", locale=locale).join(["E1U1", "E1U2"]) in message
