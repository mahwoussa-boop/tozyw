"""services/analysis_runner.py — مشغّل التحليل الخلفي المحصّن ضد الانقطاع.

الجذر الذي يعالجه: التحليل كان يعمل داخل دورة عرض Streamlit، فأي ضغطة زر أو
تحديث صفحة أثناء الدقائق الطويلة كان يفصل النتائج عن الحفظ (حادثة 2026-07-12:
ضياع عرض تحليل ~110 دقيقة). هنا يعمل التحليل في خيط خادمٍ مستقل عن الجلسة:
- لا يتأثر بأي تفاعل متصفح (rerun/refresh/إغلاق تبويب).
- يكتب تقدّمه في ملف ذرّي تقرأه الواجهة (``data/analysis_progress.json``).
- يحفظ النتائج بنفسه عبر ``AppState.persist_results`` (كتابة ذرّية) مع دمج
  حقول الجلسة المحفوظة (hidden_products/processed_*) كي لا يمحوها — #DATA_CONSERVATION.
- قفل مزدوج (خيطي + ملف heartbeat) يمنع تحليلين متوازيين.

تدهور رشيق: فشل هذا المشغّل لا يمس المسار المتزامن القديم في dashboard —
الواجهة ترتد إليه تلقائياً. لا يستورد Streamlit إطلاقاً (يعمل headless).

تشغيل يدوي (طوارئ/أتمتة): ``python -m services.analysis_runner <ملف.xlsx>``
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any, Optional

from conf.constants import DATA_DIR

logger = logging.getLogger("analysis_runner")

# قابلة للحقن في الاختبارات (monkeypatch على مستوى الوحدة)
_PROGRESS_PATH = DATA_DIR / "analysis_progress.json"
_UPLOADS_DIR = DATA_DIR / "uploads"
_HEARTBEAT_SEC = 20          # نبض الخيط أثناء المراحل الطويلة
_STALE_SEC = 180             # نبض أقدم من هذا ⇒ الخيط ميت (يسمح بإعادة تشغيل)
_DEFAULT_ESTIMATE_SEC = 3000 # تقدير أول تشغيل بارد (~50 دقيقة)؛ يُستبدل بمدة آخر تشغيل

_thread_lock = threading.Lock()
_active_thread: Optional[threading.Thread] = None

# أسماء المراحل للواجهة (عربية جاهزة للعرض)
PHASE_LABELS = {
    "loading_catalog": "تحميل الكتالوج وفحص الجودة",
    "missing": "كشف المفقودات",
    "matching": "مطابقة المنافسين والتحليل السعري (الأطول)",
    "post": "ذكاء ما بعد التحليل (شذوذ/تنبيهات/جودة)",
    "saving": "حفظ النتائج على القرص",
    "done": "اكتمل",
}


# ─────────────────────────── ملف التقدم (ذرّي) ───────────────────────────

def read_progress() -> Optional[dict[str, Any]]:
    """يقرأ ملف التقدم أو يعيد None (ملف تالف/غائب = لا تشغيل)."""
    try:
        if not os.path.exists(_PROGRESS_PATH):
            return None
        with open(_PROGRESS_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _write_progress(fields: dict[str, Any]) -> None:
    """يدمج الحقول في ملف التقدم بكتابة ذرّية (tmp ثم استبدال) — قراءة آمنة دوماً."""
    try:
        current = read_progress() or {}
        current.update(fields)
        current["updated_at"] = time.time()
        os.makedirs(os.path.dirname(_PROGRESS_PATH), exist_ok=True)
        tmp = f"{_PROGRESS_PATH}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(current, fh, ensure_ascii=False)
        os.replace(tmp, _PROGRESS_PATH)
    except Exception:  # فشل التقدم لا يوقف التحليل أبداً
        logger.exception("تعذّرت كتابة ملف التقدم")


def is_running(progress: Optional[dict[str, Any]] = None) -> bool:
    """هل يوجد تحليل حي الآن؟ (running=True ونبض حديث — نبض قديم = خيط ميت)."""
    p = progress if progress is not None else read_progress()
    if not p or not p.get("running"):
        return False
    updated = float(p.get("updated_at") or 0)
    return (time.time() - updated) < _STALE_SEC


def elapsed_and_estimate(p: dict[str, Any]) -> tuple[float, float]:
    """(الثواني المنقضية، التقدير الكلي) لعرض شريط تقدم زمني صادق."""
    started = float(p.get("started_at") or time.time())
    estimate = float(p.get("estimate_sec") or _DEFAULT_ESTIMATE_SEC)
    return max(0.0, time.time() - started), max(60.0, estimate)


# ─────────────────────────── الإطلاق ───────────────────────────

def start_background_analysis(file_bytes: bytes, filename: str) -> tuple[bool, str]:
    """يحفظ نسخة الملف المرفوع ويطلق التحليل في خيط خلفي محصّن.

    يعيد (نجح؟، رسالة عربية للمالك). الرفض الوحيد: تحليل آخر حي فعلاً.
    """
    global _active_thread
    with _thread_lock:
        if is_running():
            return False, "يوجد تحليل يعمل الآن — انتظر اكتماله (شريط التقدم أدناه)."
        if _active_thread is not None and _active_thread.is_alive():
            return False, "يوجد تحليل يعمل الآن في هذا الخادم — انتظر اكتماله."

        # نسخة قرصية من الرفع: تعيد التشغيل بلا إعادة رفع، وتحرر الخيط من كائن الجلسة
        os.makedirs(_UPLOADS_DIR, exist_ok=True)
        safe_ext = os.path.splitext(filename or "")[1].lower() or ".xlsx"
        upload_path = str(_UPLOADS_DIR / f"last_catalog{safe_ext}")
        try:
            tmp = f"{upload_path}.tmp"
            with open(tmp, "wb") as fh:
                fh.write(file_bytes)
            os.replace(tmp, upload_path)
        except Exception as exc:
            return False, f"تعذّر حفظ نسخة الملف المرفوع: {exc}"

        run_id = f"run_{int(time.time())}"
        prev = read_progress() or {}
        estimate = float(prev.get("duration_sec") or 0) or _DEFAULT_ESTIMATE_SEC
        _write_progress({
            "run_id": run_id,
            "running": True,
            "done": False,
            "error": None,
            "phase": "loading_catalog",
            "filename": filename,
            "upload_path": upload_path,
            "started_at": time.time(),
            "estimate_sec": estimate,
            "summary": None,
        })
        _active_thread = threading.Thread(
            target=_analysis_job,
            args=(upload_path, filename, run_id),
            name="mahwous-analysis",
            daemon=True,
        )
        _active_thread.start()
        return True, "انطلق التحليل في الخلفية — مقاوم لتحديث الصفحة وإغلاق التبويب."


# ─────────────────────────── جسم التحليل (بلا Streamlit) ───────────────────────────

def _analysis_job(upload_path: str, filename: str, run_id: str) -> None:
    """يشغّل خط التحليل الكامل خدماتياً ويحفظ اللقطة بنفسه. كل فشل يُدوَّن ولا يُبتلع."""
    t_start = time.time()
    stop_beat = threading.Event()

    def _beat() -> None:
        while not stop_beat.wait(_HEARTBEAT_SEC):
            _write_progress({})  # يلمس updated_at فقط (نبض حياة)

    beat_thread = threading.Thread(target=_beat, name="analysis-heartbeat", daemon=True)
    beat_thread.start()
    try:
        from bootstrap import (
            build_container,
            populate_our_catalog,
            run_missing_analysis,
            run_pricing_analysis,
            run_v4_post_analysis,
        )
        from services.brand_manager import save_store_brands
        from services.catalog_service import load_catalog_bytes
        from ui.reconcile import reconcile_state
        from ui.state_manager import AppState

        container = build_container()

        _write_progress({"phase": "loading_catalog"})
        with open(upload_path, "rb") as fh:
            data = fh.read()
        our_df = load_catalog_bytes(data, filename)
        save_store_brands(our_df)          # مرجع فحص الماركات = ماركاتنا الحقيقية
        populate_our_catalog(our_df)       # مرجع مطابق الملكية «لديك/ليس لديك»

        _write_progress({"phase": "missing", "catalog_rows": int(len(our_df))})
        missing_df, mstats = run_missing_analysis(container, our_df)

        _write_progress({"phase": "matching", "missing_rows": int(len(missing_df))})
        sections, result, missing_clean, astats = run_pricing_analysis(
            container, our_df, missing_df=missing_df,
        )

        _write_progress({"phase": "post"})
        try:
            result.duration_sec = round(time.time() - t_start, 1)
        except Exception:
            pass

        # حالة قرصية مستقلة عن الجلسة: نسترد لقطة أمس أولاً كي نحافظ على
        # hidden_products/processed_* (قرارات المالك) ثم نبدّل نتائج التحليل فقط.
        state = AppState()
        state.restore_results()
        state.our_catalog = our_df
        state.sections = sections
        state.missing_df = missing_clean
        state.analysis_results = result
        reconcile_state(state)
        run_v4_post_analysis(container, sections, result)

        _write_progress({"phase": "saving"})
        snapshot_saved = bool(state.persist_results())

        rec = getattr(result, "reconciliation", None)
        summary = {
            "counts": {
                str(getattr(k, "value", k)): int(v)
                for k, v in (result.section_counts or {}).items()
            },
            "total": int(getattr(result, "total", 0) or 0),
            "missing_confirmed": int(getattr(result, "missing_count", 0) or 0),
            "gap": int(getattr(rec, "gap", 0) or 0) if rec is not None else None,
            "duplicates": int(getattr(rec, "duplicate_count", 0) or 0) if rec is not None else None,
            "balanced": bool(getattr(rec, "is_balanced", False)) if rec is not None else None,
            "catalog_recovered": int(astats.get("catalog_recovered", 0) or 0),
            "cached_pricing": bool(astats.get("cached", False)),
            "snapshot_saved": snapshot_saved,
        }
        _write_progress({
            "running": False,
            "done": True,
            "error": None,
            "phase": "done",
            "duration_sec": round(time.time() - t_start, 1),
            "finished_at": time.time(),
            "summary": summary,
        })
        logger.info("اكتمل التحليل الخلفي %s في %.1f ثانية (حفظ اللقطة=%s)",
                    run_id, time.time() - t_start, snapshot_saved)
    except Exception as exc:
        logger.exception("فشل التحليل الخلفي %s", run_id)
        _write_progress({
            "running": False,
            "done": True,
            "error": f"{type(exc).__name__}: {exc}",
            "duration_sec": round(time.time() - t_start, 1),
            "finished_at": time.time(),
        })
    finally:
        stop_beat.set()


# ─────────────────────────── تشغيل يدوي/أتمتة ───────────────────────────

def run_sync_from_path(path: str, filename: Optional[str] = None) -> dict[str, Any]:
    """يشغّل التحليل متزامناً من ملف على القرص (طوارئ/أتمتة) ويعيد ملف التقدم النهائي."""
    name = filename or os.path.basename(path)
    run_id = f"cli_{int(time.time())}"
    _write_progress({
        "run_id": run_id, "running": True, "done": False, "error": None,
        "phase": "loading_catalog", "filename": name, "upload_path": path,
        "started_at": time.time(),
        "estimate_sec": (read_progress() or {}).get("duration_sec") or _DEFAULT_ESTIMATE_SEC,
        "summary": None,
    })
    _analysis_job(path, name, run_id)
    return read_progress() or {}


if __name__ == "__main__":  # pragma: no cover — مدخل طوارئ يدوي
    import sys
    if len(sys.argv) < 2:
        raise SystemExit("usage: python -m services.analysis_runner <catalog.xlsx>")
    final = run_sync_from_path(sys.argv[1])
    try:
        print(json.dumps(final.get("summary") or {"error": final.get("error")},
                         ensure_ascii=False, indent=2))
    except Exception:
        print("done. error=", final.get("error"))
