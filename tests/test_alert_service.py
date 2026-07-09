"""tests/test_alert_service.py — تنبيه بأولوية: نفد عند المنافس ومتوفر عندك.

يثبّت:
- ``group_stockouts`` الخالصة: تجميع حسب المنتج + ترتيب (عدد المتاجر ثم الحداثة) + limit.
- ``urgent_stockouts``: تقاطع stock_out مع our_catalog (نافذة الأيام تُحترم)،
  وقاعدة غائبة/جدول غائب ⇒ [] بلا استثناء (اللوحة لا تنكسر).
"""
import sqlite3
from datetime import datetime, timedelta

import services.alert_service as als


def _ts(days_ago: int = 0, minutes: int = 0) -> str:
    return (datetime.now() - timedelta(days=days_ago, minutes=minutes)
            ).strftime("%Y-%m-%d %H:%M:%S")


def _mk_db(tmp_path, ours, events):
    db = str(tmp_path / "a.db")
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE our_catalog (norm_name TEXT)")
    conn.executemany("INSERT INTO our_catalog VALUES (?)", [(o,) for o in ours])
    conn.execute("""CREATE TABLE product_signal_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        competitor TEXT, norm_name TEXT, run_at TEXT, event TEXT)""")
    conn.executemany(
        "INSERT INTO product_signal_events (competitor, norm_name, run_at, event)"
        " VALUES (?,?,?,?)", events)
    conn.commit(); conn.close()
    return db


# ── الطبقة النقيّة ───────────────────────────────────────────────────────────
def test_group_stockouts_ranking_and_limit():
    hits = [
        ("متجر1", "عطر أ", "2026-07-09 10:00:00"),
        ("متجر2", "عطر أ", "2026-07-08 09:00:00"),   # عطر أ: متجران
        ("متجر1", "عطر ب", "2026-07-09 12:00:00"),   # عطر ب: متجر واحد أحدث
        ("متجر3", "عطر ج", "2026-07-01 08:00:00"),
    ]
    out = als.group_stockouts(hits)
    assert [g["name"] for g in out] == ["عطر أ", "عطر ب", "عطر ج"]
    assert out[0]["n_stores"] == 2 and out[0]["stores"] == ["متجر1", "متجر2"]
    assert out[0]["last_at"] == "2026-07-09 10:00:00"
    assert als.group_stockouts(hits, limit=1) == out[:1]
    assert als.group_stockouts([]) == []


# ── التقاطع مع الكتالوج ─────────────────────────────────────────────────────
def test_urgent_stockouts_intersects_and_respects_window(tmp_path):
    db = _mk_db(
        tmp_path,
        ours=["عطر نبيعه", "منتج آخر لنا"],
        events=[
            ("سولارا", "عطر نبيعه", _ts(1), "stock_out"),        # ✅ تقاطع
            ("نواعم",  "عطر نبيعه", _ts(2), "stock_out"),        # ✅ متجر ثانٍ
            ("سولارا", "عطر لا نبيعه", _ts(1), "stock_out"),     # ليس في كتالوجنا
            ("سولارا", "عطر نبيعه", _ts(30), "stock_out"),       # خارج النافذة
            ("سولارا", "منتج آخر لنا", _ts(1), "price_down"),    # ليس نفاداً
        ],
    )
    out = als.urgent_stockouts(days=7, db_path=db)
    assert len(out) == 1
    assert out[0]["name"] == "عطر نبيعه" and out[0]["n_stores"] == 2
    assert set(out[0]["stores"]) == {"سولارا", "نواعم"}


def test_urgent_stockouts_case_insensitive_match(tmp_path):
    db = _mk_db(tmp_path, ours=["Dior Sauvage 100ml "],
                events=[("متجر", "dior sauvage 100ml", _ts(0, 30), "stock_out")])
    out = als.urgent_stockouts(db_path=db)
    assert len(out) == 1   # strip().lower() يجسّر فرق الحالة/الفراغ


def test_urgent_stockouts_failopen(tmp_path):
    assert als.urgent_stockouts(db_path=str(tmp_path / "missing.db")) == []
