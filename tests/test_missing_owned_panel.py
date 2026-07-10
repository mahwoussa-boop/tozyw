# -*- coding: utf-8 -*-
"""معاينة داخل العملية للوحة «قد تملكه باسم آخر» في صفحة المفقودات.

تثبت: (1) الصفحة تُقلع بلا استثناء مع اللوحة، (2) الفحص يجد المطابقة الحقيقية
ويتجاهل المفقود الفعلي، (3) «أملكها كلها» يُخفي المُطابَق فقط (إخفاء قابل للتراجع)."""
import pandas as pd
from streamlit.testing.v1 import AppTest

from ui.state_manager import AppState
from conf.constants import COL_COMP_NAME, COL_COMP_LINK

_OWNED = "عطر مايكل كورس النسائي او دو بارفيوم 100مل"
_GENUINE = "عطر هوغو بوس اكس اكس النسائي تواليت 100مل"


def _boot():
    s = AppState()
    s.sections = {"price_raise": pd.DataFrame(
        {"المنتج": ["منتج"], "السعر": [100.0], "سعر_المنافس": [80.0]})}
    s.missing_df = pd.DataFrame({
        COL_COMP_NAME: [_OWNED, _GENUINE],
        "مستوى_الثقة": ["green", "green"],
        COL_COMP_LINK: ["http://x/1", "http://x/2"],
        "سعر_المنافس": [100.0, 120.0],
    })
    s.our_catalog = pd.DataFrame(
        {"المنتج": ["عطر مايكل كورس النسائي أو دو بارفيوم 100 مل"]})
    at = AppTest.from_file("app.py", default_timeout=120)
    at.session_state["_app_state_v2"] = s
    at.session_state["nav_page"] = "🔍 منتجات مفقودة"
    at.run()
    return at


def test_owned_panel_scan_and_hide():
    at = _boot()
    assert not at.exception, list(at.exception)

    # الفحص الدقيق
    at.button(key="owned_scan").click().run()
    assert not at.exception, list(at.exception)

    # المطابقة الحقيقية وُجدت ⇒ زر «أملكها كلها» ظاهر؛ نضغطه
    at.button(key="owned_hide_all").click().run()
    assert not at.exception, list(at.exception)

    s = at.session_state["_app_state_v2"]
    assert s.is_hidden(_OWNED), "المُطابَق يجب أن يُخفى"
    assert not s.is_hidden(_GENUINE), "المفقود الفعلي يجب أن يبقى"


# منتج نملكه لكن التركيز غير مذكور عند المنافس ⇒ مطابقة «محتمل» (لا صارمة)
_POSSIBLE = "عطر بولغاري مان وود ايسنس 60 مل"
_POSSIBLE_OURS = "عطر بولغاري مان وود إيسنس أو دو برفيوم 60 مل"


def _boot_possible():
    s = AppState()
    s.sections = {"price_raise": pd.DataFrame(
        {"المنتج": ["منتج"], "السعر": [100.0], "سعر_المنافس": [80.0]})}
    s.missing_df = pd.DataFrame({
        COL_COMP_NAME: [_POSSIBLE, _GENUINE],
        "مستوى_الثقة": ["green", "green"],
        COL_COMP_LINK: ["http://x/3", "http://x/2"],
        "سعر_المنافس": [200.0, 120.0],
    })
    s.our_catalog = pd.DataFrame({"المنتج": [_POSSIBLE_OURS]})
    at = AppTest.from_file("app.py", default_timeout=120)
    at.session_state["_app_state_v2"] = s
    at.session_state["nav_page"] = "🔍 منتجات مفقودة"
    at.run()
    return at


def test_possible_panel_scan_and_hide():
    """الطبقة «محتمل»: تظهر تحت الصارمة، وزرّ «أملكه» يُخفي المُطابَق المحتمل فقط."""
    at = _boot_possible()
    assert not at.exception, list(at.exception)

    at.button(key="owned_scan").click().run()
    assert not at.exception, list(at.exception)

    # زرّ الطبقة المحتملة موجود (poss_hide_0) بينما الجماعي (owned_hide_all) غائب
    poss = [b for b in at.button if b.key == "poss_hide_0"]
    assert poss, "زرّ المطابقة المحتملة يجب أن يظهر"
    assert not [b for b in at.button if b.key == "owned_hide_all"], \
        "لا زرّ جماعي حين لا مطابقات صارمة"

    poss[0].click().run()
    assert not at.exception, list(at.exception)
    s = at.session_state["_app_state_v2"]
    assert s.is_hidden(_POSSIBLE), "المطابق المحتمل يُخفى بعد «أملكه»"
    assert not s.is_hidden(_GENUINE), "المفقود الفعلي يبقى"
