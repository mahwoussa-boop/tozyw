"""tests/test_opportunity_precompute.py — حارس جدول الفرص المُسبق الحساب.

يختبر ``rebuild_opportunity_scores`` على قاعدة مؤقتة بصفوف معروفة: بناء صحيح،
بناء مرتين بلا تكرار (DELETE+INSERT)، ومصدر معطوب ⇒ 0 بلا استثناء.
"""
import sqlite3

from services.opportunity_service import rebuild_opportunity_scores

_CPS = """CREATE TABLE competitor_products_store (
    competitor TEXT, norm_name TEXT, price REAL, availability INTEGER,
    rating_avg REAL, rating_count INTEGER, updated_at TEXT
)"""


def _make_db(path):
    conn = sqlite3.connect(path)
    conn.execute(_CPS)
    conn.execute("CREATE TABLE our_catalog (norm_name TEXT)")
    now = "2026-07-08 12:00:00"
    rows = [
        ("s1", "عطر a", 100.0, 1, 4.5, 10, now),
        ("s2", "عطر a", 110.0, 1, 4.0, 5, now),
        ("s3", "عطر a", 120.0, 0, None, 0, now),
        ("s1", "عطر b", 50.0, 1, 3.0, 2, now),
        ("s2", "عطر b", 55.0, 1, 3.5, 3, now),  # متجران ⇒ يعبر عتبة ≥2
    ]
    conn.executemany("INSERT INTO competitor_products_store VALUES (?,?,?,?,?,?,?)", rows)
    conn.execute("INSERT INTO our_catalog VALUES ('عطر b')")
    conn.commit()
    conn.close()


def _rows(db):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return {r["norm_name"]: dict(r) for r in conn.execute("SELECT * FROM opportunity_scores")}
    finally:
        conn.close()


def test_rebuild_creates_rows(tmp_path):
    db = str(tmp_path / "t.db")
    _make_db(db)
    n = rebuild_opportunity_scores(db)
    assert n == 2  # مجموعتان تعبران ≥2: عطر a (3 متاجر) + عطر b (2)
    rows = _rows(db)
    assert set(rows) == {"عطر a", "عطر b"}
    assert rows["عطر a"]["store_count"] == 3
    assert rows["عطر b"]["store_count"] == 2
    assert rows["عطر b"]["in_our_catalog"] in (1, True)   # موجود في our_catalog
    assert rows["عطر a"]["in_our_catalog"] in (0, False)  # غير موجود
    assert rows["عطر a"]["rebuilt_at"]                    # طابع زمني موجود
    assert "score" in rows["عطر a"]


def test_rebuild_twice_no_duplication(tmp_path):
    db = str(tmp_path / "t.db")
    _make_db(db)
    assert rebuild_opportunity_scores(db) == 2
    assert rebuild_opportunity_scores(db) == 2   # DELETE+INSERT — لا تراكم
    conn = sqlite3.connect(db)
    try:
        cnt = conn.execute("SELECT COUNT(*) FROM opportunity_scores").fetchone()[0]
    finally:
        conn.close()
    assert cnt == 2


def test_rebuild_broken_source_returns_zero(tmp_path):
    db = str(tmp_path / "empty.db")
    sqlite3.connect(db).close()  # قاعدة بلا competitor_products_store
    assert rebuild_opportunity_scores(db) == 0   # لا استثناء، صفر
