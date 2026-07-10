# -*- coding: utf-8 -*-
"""اختبارات تقييم المتجر (services/store_profile_service) — وحدة معزولة.

يثبّت: (1) upsert بجلب محقون (بلا شبكة)، (2) القراءة تُرجِع {} بأمان عند غياب
الجدول، (3) الوسم فارغ آمن بلا تقييم، (4) badge_for_name يطابق بالاسم بدقّة.
كلها على SQLite مؤقتة — لا شبكة ولا مسّ القاعدة الحيّة ولا كاشط المنتجات.
"""
import sqlite3

from services.store_profile_service import (
    refresh_store_profiles,
    store_badge_for_name,
    store_profile_map,
    store_rating_badge,
)


class _Comp:
    def __init__(self, name, sid):
        self.name = name
        self.mahally_store_id = sid


def _fake_fetch(mapping):
    def _f(sid):
        return mapping.get(sid)
    return _f


def test_refresh_upserts_profiles(tmp_path):
    db = str(tmp_path / "t.db")
    comps = [_Comp("فانيلا", 111), _Comp("سارا", 222), _Comp("بلا_معرّف", 0)]
    fetch = _fake_fetch({
        111: {"rating_avg": 4.9, "rating_count": 5535, "trust_score": 5.0},
        222: {"rating_avg": 4.5, "rating_count": 100, "trust_score": 4.0},
    })
    n = refresh_store_profiles(comps, fetch_fn=fetch, db_path=db)
    assert n == 2  # الثالث بلا store_id يُتجاوز
    m = store_profile_map(db_path=db)
    assert m["فانيلا"]["rating_count"] == 5535
    assert m["سارا"]["rating_avg"] == 4.5


def test_refresh_upsert_updates_existing(tmp_path):
    db = str(tmp_path / "t.db")
    comps = [_Comp("فانيلا", 111)]
    refresh_store_profiles(comps, _fake_fetch({111: {"rating_avg": 4.0, "rating_count": 10, "trust_score": 3.0}}), db_path=db)
    refresh_store_profiles(comps, _fake_fetch({111: {"rating_avg": 4.9, "rating_count": 5535, "trust_score": 5.0}}), db_path=db)
    m = store_profile_map(db_path=db)
    assert len(m) == 1                       # لا تكرار — upsert
    assert m["فانيلا"]["rating_count"] == 5535  # القيمة محدَّثة


def test_fetch_failure_skips_store(tmp_path):
    db = str(tmp_path / "t.db")
    comps = [_Comp("فانيلا", 111), _Comp("معطوب", 999)]
    fetch = _fake_fetch({111: {"rating_avg": 4.9, "rating_count": 50, "trust_score": 5.0}})  # 999⇒None
    n = refresh_store_profiles(comps, fetch_fn=fetch, db_path=db)
    assert n == 1
    assert "معطوب" not in store_profile_map(db_path=db)


def test_missing_table_safe(tmp_path):
    db = str(tmp_path / "empty.db")
    sqlite3.connect(db).close()
    assert store_profile_map(db_path=db) == {}


def test_badge_text():
    assert store_rating_badge(
        {"rating_avg": 4.9, "rating_count": 5535}
    ) == "🏪 تقييم المتجر ★4.9 (5,535 تقييم)"
    assert store_rating_badge({"rating_avg": 0, "rating_count": 0}) == ""
    assert store_rating_badge({"rating_avg": 4.5, "rating_count": 0}) == ""
    assert store_rating_badge(None) == ""


def test_badge_for_name(monkeypatch):
    import services.store_profile_service as svc
    monkeypatch.setattr(svc, "_PROC_LOADED", True, raising=False)
    monkeypatch.setattr(svc, "_PROC_CACHE", {
        "فانيلا": {"rating_avg": 4.9, "rating_count": 5535, "trust_score": 5.0},
    }, raising=False)
    assert "★4.9" in svc.store_badge_for_name("فانيلا")
    assert svc.store_badge_for_name("5 متجر") == ""   # اسم غير مطابق
    assert svc.store_badge_for_name("") == ""
