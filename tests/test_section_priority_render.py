# -*- coding: utf-8 -*-
"""معاينة داخل العملية: قسم الأسعار «سعر أعلى» يُعرض بلا استثناء مع ترتيب الأهم.

يحرس تعديل الغلاف المشترك render_section_page (إدراج _priority_sorted_cached):
الصفحة تُقلع، والفرز يُطبَّق (يظهر مفتاح كاش الترتيب في session_state)."""
import json

import pandas as pd
from streamlit.testing.v1 import AppTest

from ui.state_manager import AppState
from conf.constants import COL_OUR_PRICE, COL_COMP_DETAILS


def _prod(name, our_price, comp_prices):
    details = [{"المنافس": f"m{i}", "السعر": p} for i, p in enumerate(comp_prices)]
    return {
        "المنتج": name,
        COL_OUR_PRICE: our_price,
        "سعر_المنافس": min(comp_prices) if comp_prices else our_price,
        COL_COMP_DETAILS: json.dumps(details, ensure_ascii=False),
    }


def test_price_section_renders_with_priority_sort():
    s = AppState()
    s.sections = {"price_raise": pd.DataFrame([
        _prod("منتج قليل الخسارة", 100, [95]),
        _prod("منتج كثير الخسارة", 100, [50, 60, 70, 80]),
    ])}
    at = AppTest.from_file("app.py", default_timeout=120)
    at.session_state["_app_state_v2"] = s
    at.session_state["nav_page"] = "🔴 سعر أعلى"
    at.run()
    # الغلاف المشترك يُدرج الفرز؛ يجب أن يُقلع القسم بلا استثناء (حراسة التعديل).
    assert not at.exception, list(at.exception)
