"""tests/test_scrape_opportunity_hook.py — حارس خطاف إعادة بناء كاش الفرص بعد الكشط.

يثبّت أن الخطاف إضافي بحت: يُعاد البناء بعد كشط ناجح، ويُتخطّى بلا حفظ، وفشله
لا يُفشل مسار الاكتمال (القاعدة 6).
"""
import services.opportunity_service as opp
from services.scraper_service import Competitor, ScraperService


def _comp():
    return Competitor(name="t", store_url="", mahally_store_id=1, source="mahally")


def test_hook_survives_rebuild_failure(monkeypatch):
    """rebuild يرمي ⇒ scrape_and_save ينجح ويعيد العدد (لا استثناء يخرج)."""
    svc = ScraperService()
    monkeypatch.setattr(svc, "_scrape_mahally", lambda comp: 7)

    def _boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(opp, "rebuild_opportunity_scores", _boom)
    assert svc.scrape_and_save(_comp()) == 7


def test_hook_rebuilds_on_success(monkeypatch):
    """كشط ناجح (count>0) ⇒ يُستدعى rebuild مرة واحدة."""
    svc = ScraperService()
    monkeypatch.setattr(svc, "_scrape_mahally", lambda comp: 3)
    calls = []
    monkeypatch.setattr(opp, "rebuild_opportunity_scores",
                        lambda *a, **k: (calls.append(1), 5)[1])
    assert svc.scrape_and_save(_comp()) == 3
    assert calls == [1]


def test_hook_skipped_without_save(monkeypatch):
    """count==0 (لا منتجات) ⇒ لا إعادة بناء."""
    svc = ScraperService()
    monkeypatch.setattr(svc, "_scrape_mahally", lambda comp: 0)
    calls = []
    monkeypatch.setattr(opp, "rebuild_opportunity_scores",
                        lambda *a, **k: (calls.append(1), 0)[1])
    assert svc.scrape_and_save(_comp()) == 0
    assert calls == []
