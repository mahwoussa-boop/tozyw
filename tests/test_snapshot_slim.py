# -*- coding: utf-8 -*-
"""اختبار تخسيس اللقطة: «الوصف» يُسقَط من النسخة المُسلسَلة فقط.

الكتالوج الحي في الذاكرة يحتفظ بالعمود؛ اللقطة على القرص بدونه؛
ودورة حفظ/استعادة كاملة تمرّ بباقي الأعمدة سليمة.
"""
import json

import pandas as pd
import pytest

import ui.state_manager as sm
from ui.state_manager import AppState


@pytest.fixture()
def snapshot_path(tmp_path, monkeypatch):
    path = tmp_path / "ui_session.json"
    monkeypatch.setattr(sm, "_SNAPSHOT_PATH", str(path))
    return path


def _state() -> AppState:
    state = AppState()
    state.our_catalog = pd.DataFrame({
        "المنتج": ["عطر أ", "عطر ب"],
        "الماركة": ["ديور", "شانيل"],
        "سعر المنتج": [100.0, 200.0],
        "الوصف": ["<p>وصف طويل جداً</p>", "<p>وصف آخر</p>"],
        "وصف صفحة المنتج": ["<p>سيو طويل</p>", "<p>سيو آخر</p>"],
    })
    state.sections = {"price_raise": pd.DataFrame({"المنتج": ["عطر أ"]})}
    state.missing_df = pd.DataFrame({"منتج_المنافس": ["عطر ج"]})
    return state


def test_saved_snapshot_has_no_description(snapshot_path):
    state = _state()
    assert state.persist_results() is True
    with open(snapshot_path, "r", encoding="utf-8") as f:
        snap = json.load(f)
    our_cat_data = json.loads(snap["our_catalog"]["data"])
    assert "الوصف" not in our_cat_data["columns"]
    assert "وصف صفحة المنتج" not in our_cat_data["columns"]
    assert our_cat_data["columns"] == ["المنتج", "الماركة", "سعر المنتج"]
    assert our_cat_data["data"][0][1] == "ديور"
    assert our_cat_data["data"][1][1] == "شانيل"


def test_snapshot_not_ascii_escaped(snapshot_path):
    """force_ascii=False: العربية تُكتب حروفاً لا ‎\\uXXXX (تضخيم ~3× سابقاً)."""
    state = _state()
    assert state.persist_results() is True
    raw = snapshot_path.read_text(encoding="utf-8")
    assert "ديور" in raw          # حروف عربية خام داخل حمولة DataFrame
    assert "\\u062f\\u064a" not in raw  # لا تهريب ديور القديم


def test_live_catalog_untouched(snapshot_path):
    state = _state()
    state.persist_results()
    assert "الوصف" in state.our_catalog.columns  # الحي لم يُمَس
    assert "وصف صفحة المنتج" in state.our_catalog.columns
    assert len(state.our_catalog) == 2


def test_full_save_restore_cycle(snapshot_path):
    _state().persist_results()
    fresh = AppState()
    assert fresh.restore_results() is True
    assert "الوصف" not in fresh.our_catalog.columns
    assert fresh.our_catalog["المنتج"].tolist() == ["عطر أ", "عطر ب"]
    assert len(fresh.missing_df) == 1
    # حفظ ثانٍ من حالة مستعادة (بلا «الوصف» أصلاً) يمرّ دون خطأ
    assert fresh.persist_results() is True


def test_catalog_none_is_safe(snapshot_path):
    state = _state()
    state.our_catalog = None
    assert state.persist_results() is True
    with open(snapshot_path, "r", encoding="utf-8") as f:
        assert json.load(f)["our_catalog"] is None
