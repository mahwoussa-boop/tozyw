"""tests/test_analysis_runner.py — تحصين التحليل الخلفي ضد الانقطاع.

الجذر (حادثة 2026-07-12): التحليل المتزامن داخل دورة عرض Streamlit ضاع عرضُ
نتائجه (~110 دقيقة حساب) بضغطة زر. المشغّل الجديد يعمل في خيط مستقل ويحفظ
بنفسه. هنا نتحقق من: ذرّية ملف التقدم؛ قفل «تحليل واحد فقط» واحترام النبض
الميت؛ الحفظ الفعلي للقطة مع **دمج قرارات المالك القديمة لا محوها**
(hidden_products/processed_log — #DATA_CONSERVATION)؛ وتدوين مسار الخطأ.
لا حسابات ثقيلة: خط التحليل يُزرع وهمياً عبر monkeypatch على bootstrap.
"""
from __future__ import annotations

import json
import time

import pandas as pd
import pytest

import services.analysis_runner as ar
import ui.state_manager as sm
from core.models import AnalysisResult


@pytest.fixture
def tmp_paths(tmp_path, monkeypatch):
    """يعزل ملفات المشغّل واللقطة في مجلد مؤقت (لا لمس لبيانات المشروع)."""
    monkeypatch.setattr(ar, "_PROGRESS_PATH", tmp_path / "progress.json")
    monkeypatch.setattr(ar, "_UPLOADS_DIR", tmp_path / "uploads")
    monkeypatch.setattr(sm, "_SNAPSHOT_PATH", tmp_path / "ui_session.json")
    monkeypatch.setattr(ar, "_active_thread", None)
    return tmp_path


def _fake_pipeline(monkeypatch, fail_at: str | None = None):
    """يزرع خط تحليل وهمي سريع في bootstrap/الخدمات (يحاكي الواجهات الحقيقية)."""
    import bootstrap as bs
    import services.brand_manager as bm
    import services.catalog_service as cs
    import ui.reconcile as rc

    our = pd.DataFrame({"المنتج": ["أ", "ب"]})
    monkeypatch.setattr(cs, "load_catalog_bytes", lambda data, name: our)
    monkeypatch.setattr(bm, "save_store_brands", lambda df: None)
    monkeypatch.setattr(bs, "populate_our_catalog", lambda df: None)
    monkeypatch.setattr(bs, "build_container", lambda: object())
    missing = pd.DataFrame({"المنتج": ["ج"]})
    monkeypatch.setattr(
        bs, "run_missing_analysis", lambda c, df: (missing, {"rows": 1}),
    )
    sections = {"approved": pd.DataFrame({"المنتج": ["أ"]})}
    result = AnalysisResult(total=2)

    def _pricing(c, df, missing_df=None):
        if fail_at == "matching":
            raise RuntimeError("boom-matching")
        return sections, result, missing, {"catalog_recovered": 0, "cached": True}

    monkeypatch.setattr(bs, "run_pricing_analysis", _pricing)
    monkeypatch.setattr(bs, "run_v4_post_analysis", lambda c, s, r: None)
    monkeypatch.setattr(rc, "reconcile_state", lambda s: None)
    return our, sections


def test_progress_roundtrip_atomic(tmp_paths):
    ar._write_progress({"phase": "matching", "running": True})
    p = ar.read_progress()
    assert p["phase"] == "matching" and p["running"] is True
    assert float(p["updated_at"]) > 0
    # الاستبدال الذرّي اكتمل — لا ملف مؤقت متبقٍ يفسد قراءة لاحقة
    assert not (tmp_paths / "progress.json.tmp").exists()


def test_is_running_respects_stale_heartbeat(tmp_paths):
    ar._write_progress({"running": True})
    assert ar.is_running() is True
    # نبض أقدم من العتبة ⇒ الخيط ميت ⇒ لا يُحسب تشغيلاً (يفتح إعادة المحاولة)
    stale = ar.read_progress()
    stale["updated_at"] = time.time() - ar._STALE_SEC - 5
    (tmp_paths / "progress.json").write_text(
        json.dumps(stale, ensure_ascii=False), encoding="utf-8",
    )
    assert ar.is_running() is False


def test_start_refuses_while_running(tmp_paths):
    ar._write_progress({"running": True})
    ok, msg = ar.start_background_analysis(b"x", "c.xlsx")
    assert ok is False
    assert "يعمل الآن" in msg


def test_job_saves_snapshot_and_preserves_owner_decisions(tmp_paths, monkeypatch):
    """#DATA_CONSERVATION: الحفظ الخلفي يدمج قرارات المالك القديمة ولا يمحوها."""
    _fake_pipeline(monkeypatch)
    # لقطة قديمة تحمل قرارات مالك (منتج مخفي + سجل معالجة) يجب أن تنجو
    old = sm.AppState()
    old.sections = {"approved": pd.DataFrame({"المنتج": ["قديم"]})}
    old.hidden_products = {"منتج مخفي"}
    old.processed_log = [{"x": 1}]
    assert old.persist_results() is True

    upload = tmp_paths / "up.xlsx"
    upload.write_bytes(b"fake")
    final = ar.run_sync_from_path(str(upload), "c.xlsx")

    assert final["done"] is True and final["error"] is None
    assert final["summary"]["snapshot_saved"] is True
    fresh = sm.AppState()
    assert fresh.restore_results() is True
    assert fresh.hidden_products == {"منتج مخفي"}       # قرارات المالك بقيت
    assert list(fresh.processed_log) == [{"x": 1}]
    assert fresh.sections["approved"]["المنتج"].tolist() == ["أ"]  # النتائج الجديدة حلّت


def test_job_error_recorded_and_unlocks(tmp_paths, monkeypatch):
    _fake_pipeline(monkeypatch, fail_at="matching")
    upload = tmp_paths / "up.xlsx"
    upload.write_bytes(b"fake")
    final = ar.run_sync_from_path(str(upload), "c.xlsx")
    assert final["done"] is True
    assert "boom-matching" in str(final["error"])
    assert ar.is_running() is False  # الفشل يفكّ القفل — لا انسداد دائم


def test_start_background_runs_thread_to_done(tmp_paths, monkeypatch):
    _fake_pipeline(monkeypatch)
    ok, msg = ar.start_background_analysis(b"bytes", "cat.xlsx")
    assert ok is True
    ar._active_thread.join(15)
    assert not ar._active_thread.is_alive()
    p = ar.read_progress()
    assert p["done"] is True and p["error"] is None
    assert (tmp_paths / "uploads" / "last_catalog.xlsx").exists()  # نسخة الرفع محفوظة


def test_elapsed_and_estimate_sane(tmp_paths):
    ar._write_progress({"started_at": time.time() - 120, "estimate_sec": 600})
    elapsed, estimate = ar.elapsed_and_estimate(ar.read_progress())
    assert 115 <= elapsed <= 130
    assert estimate == 600
