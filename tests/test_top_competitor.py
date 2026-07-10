# -*- coding: utf-8 -*-
"""اختبارات وسم «أكبر منافس» (services/top_competitor_service).

يثبّت: (1) الأقوى = أعلى rating_count (تعادل ⇒ أعلى rating_avg)، (2) منتج بلا
تقييمات لا يدخل الكاش (لا وسم)، (3) القراءة تُرجِع {} بأمان عند غياب الجدول،
(4) نص الوسم فارغ آمن. كلها على قاعدة SQLite مؤقتة (بلا مسّ القاعدة الحيّة).
"""
import sqlite3

import pytest

from services.top_competitor_service import (
    rebuild_top_competitor,
    top_competitor_badge,
    top_competitor_map,
)


def _seed(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE competitor_products_store ("
        "norm_name TEXT, competitor TEXT, rating_count INTEGER, rating_avg REAL)"
    )
    conn.executemany(
        "INSERT INTO competitor_products_store (norm_name, competitor, rating_count, rating_avg) "
        "VALUES (?, ?, ?, ?)",
        [
            # منتج أ: متجرين — الأقوى «قوي» بـ100 تقييم
            ("prod_a", "ضعيف", 5, 4.9),
            ("prod_a", "قوي", 100, 4.2),
            # منتج ب: تعادل في العدد (10) ⇒ الأعلى متوسطاً يفوز
            ("prod_b", "أعلى_متوسط", 10, 4.8),
            ("prod_b", "أدنى_متوسط", 10, 3.1),
            # منتج ج: بلا تقييمات إطلاقاً ⇒ لا يدخل الكاش
            ("prod_c", "بلا", 0, 0.0),
        ],
    )
    conn.commit()
    conn.close()


def test_rebuild_and_pick_strongest(tmp_path):
    db = str(tmp_path / "t.db")
    _seed(db)
    n = rebuild_top_competitor(db)
    assert n == 2  # أ و ب فقط (ج بلا تقييم مُستبعَد)
    m = top_competitor_map(db_path=db)
    assert m["prod_a"]["competitor"] == "قوي"          # أعلى عدد تقييمات
    assert m["prod_b"]["competitor"] == "أعلى_متوسط"    # تعادل العدد ⇒ الأعلى متوسطاً
    assert "prod_c" not in m                            # بلا تقييمات ⇒ لا وسم


def test_scope_filter(tmp_path):
    db = str(tmp_path / "t.db")
    _seed(db)
    rebuild_top_competitor(db)
    m = top_competitor_map(norm_names=["prod_a"], db_path=db)
    assert set(m.keys()) == {"prod_a"}


def test_missing_table_safe(tmp_path):
    db = str(tmp_path / "empty.db")
    sqlite3.connect(db).close()  # قاعدة بلا جدول
    assert top_competitor_map(db_path=db) == {}   # لا كسر


def test_badge_text():
    assert top_competitor_badge(
        {"competitor": "فانيلا", "rating_count": 53, "rating_avg": 4.3}
    ) == "⭐ الأقوى: فانيلا · 53 تقييم ★4.3"
    # بلا متوسط ⇒ بلا نجمة
    assert top_competitor_badge(
        {"competitor": "متجر", "rating_count": 12, "rating_avg": 0.0}
    ) == "⭐ الأقوى: متجر · 12 تقييم"
    # فارغ / بلا تقييمات ⇒ لا وسم
    assert top_competitor_badge(None) == ""
    assert top_competitor_badge({"competitor": "x", "rating_count": 0}) == ""
    assert top_competitor_badge({"competitor": "", "rating_count": 9}) == ""
