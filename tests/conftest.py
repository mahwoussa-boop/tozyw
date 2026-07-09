"""conftest.py — يضيف جذر حزمة v2 إلى مسار الاستيراد كي تعمل الحزم العليا
(core / config / infrastructure / services / ui) أثناء pytest.
"""
import sys
from pathlib import Path

_V2_ROOT = Path(__file__).resolve().parents[1]
if str(_V2_ROOT) not in sys.path:
    sys.path.insert(0, str(_V2_ROOT))


# ─── تنظيف الاتصالات المفتوحة بعد كل اختبار ───
import pytest


@pytest.fixture(autouse=True)
def _close_global_db_conn():
    """يغلق الاتصال الدائم في engines/engine.py بعد كل اختبار (ResourceWarning)."""
    yield
    try:
        from engines import engine as _engine
        if hasattr(_engine, "_close_db_conn"):
            _engine._close_db_conn()
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _shadow_db_isolated(monkeypatch, tmp_path):
    """يعزل السياج الظِّلّي عن pricing_v18.db الحقيقية في كل الاختبارات.
    اختبارات الظلّ نفسها تمرّر db_path صريحاً فلا تتأثر بهذا العزل."""
    try:
        import services.pricing_shadow as _ps
        monkeypatch.setattr(_ps, "_default_db",
                            lambda: str(tmp_path / "shadow_isolated.db"))
    except Exception:
        pass
