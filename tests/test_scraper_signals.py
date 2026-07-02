# -*- coding: utf-8 -*-
"""إصلاح التقاط إشارات الكاشط (خطوة ب+د).

commit 1: _parse_hit يقرأ التقييم من all_rating (لا rating_count المفقود).
"""
from engines.mahally_scraper import MahallyScraper

_S = MahallyScraper(db_path=None)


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
