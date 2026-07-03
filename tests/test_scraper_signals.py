# -*- coding: utf-8 -*-
"""إصلاح التقاط إشارات الكاشط (خطوة ب+د).

commit 1: _parse_hit يقرأ التقييم من all_rating (لا rating_count المفقود).
commit 2: منتج جديد يُرصد نافداً يسجّل حدث first_seen_out (فرع الإدراج).
"""
import sqlite3

from engines.mahally_scraper import MahallyScraper

_S = MahallyScraper(db_path=None)


def _save_one_new(tmp_path, availability):
    """يحفظ منتجاً جديداً واحداً في قاعدة مؤقتة ويعيد عدد أحداث first_seen_out."""
    db = str(tmp_path / "signals.db")
    scraper = MahallyScraper(db_path=db)
    product = {
        "name": "منتج اختبار جديد", "price": 100.0, "availability": availability,
        "image": "", "url": "", "brand": "", "rating_count": 0,
        "discount_pct": 0, "original_price": 0, "category": "", "sku": "",
    }
    scraper.save_to_db([product], "متجر اختبار")
    con = sqlite3.connect(db)
    n = con.execute(
        "SELECT COUNT(*) FROM product_signal_events WHERE event='first_seen_out'"
    ).fetchone()[0]
    con.close()
    return n


def test_parse_hit_reads_rating_from_all_rating():
    """all_rating={count:7,average:4.3} ⇒ rating_count==7 و rating_avg==4.3."""
    hit = {"name": "عطر اختبار", "price": 100,
           "all_rating": {"count": 7, "average": 4.3}}
    row = _S._parse_hit(hit, "متجر اختبار")
    assert row["rating_count"] == 7
    assert row["rating_avg"] == 4.3


def test_parse_hit_missing_all_rating_is_zero_no_error():
    """hit بلا all_rating ⇒ rating_count==0 بلا استثناء."""
    row = _S._parse_hit({"name": "عطر اختبار", "price": 100}, "متجر اختبار")
    assert row["rating_count"] == 0
    assert row["rating_avg"] == 0.0


def test_new_out_of_stock_logs_first_seen_out(tmp_path):
    """منتج جديد نافد (avail=0) ⇒ حدث first_seen_out واحد."""
    assert _save_one_new(tmp_path, False) == 1


def test_new_in_stock_logs_no_event(tmp_path):
    """منتج جديد متوفر (avail=1) ⇒ لا حدث first_seen_out."""
    assert _save_one_new(tmp_path, True) == 0
