"""services/alert_service.py — تنبيه بأولوية: «نفد عند المنافس ومتوفر عندك».

الفكرة: أعلى إشارة بيع لحظية في السوق هي منافس نفد مخزونه من منتجٍ **نبيعه** —
طلبه سيبحث عن بديل. المصدر: ``product_signal_events`` (حدث ``stock_out`` الذي
يكتبه الكاشط) متقاطعاً مع ``our_catalog``.

درس أداء مقصود: التقاطع **مسحان بسيطان + set في بايثون** (~0.5s على 103k حدث)
لا ``EXISTS`` متداخلاً على LOWER/TRIM (يعلّق دقائق — لا فهرس على التعبير).

مبادئ: قراءة ``mode=ro`` فقط · أي خطأ ⇒ قائمة فارغة (لوحة لا تنكسر) ·
الطبقة النقية (``group_stockouts``) تُختبر بلا قاعدة.
"""
from __future__ import annotations

import logging
import sqlite3
from typing import Any, Optional

logger = logging.getLogger("AlertService")

# نافذة «العاجل» بالأيام — أقدم من هذا ليس تنبيهاً بل تاريخ.
HOT_WINDOW_DAYS = 7


def group_stockouts(
    hits: list[tuple], limit: int = 20,
) -> list[dict[str, Any]]:
    """يجمّع (منافس, اسم مطبّع, وقت) حسب المنتج ويرتّب بالأهمية (دالة خالصة).

    الأهمية = عدد المتاجر التي نفدت (نفادٌ في متاجر أكثر ⇒ طلب أوسع بلا معروض)
    ثم الأحدث وقوعاً. ``limit<=0`` ⇒ الكل.
    """
    groups: dict[str, dict[str, Any]] = {}
    for comp, nn, ts in hits:
        g = groups.setdefault(str(nn), {"stores": set(), "last_at": ""})
        g["stores"].add(str(comp))
        if str(ts) > g["last_at"]:
            g["last_at"] = str(ts)
    out = [
        {"name": name, "stores": sorted(g["stores"]),
         "n_stores": len(g["stores"]), "last_at": g["last_at"]}
        for name, g in groups.items()
    ]
    out.sort(key=lambda x: (x["n_stores"], x["last_at"]), reverse=True)
    return out[:limit] if limit and limit > 0 else out


def urgent_stockouts(
    days: int = HOT_WINDOW_DAYS,
    limit: int = 20,
    db_path: Optional[str] = None,
) -> list[dict[str, Any]]:
    """منتجاتنا التي نفدت عند منافسين خلال ``days`` يوماً، مرتّبة بالأهمية.

    مسحان + تقاطع set (لا JOIN متداخلاً). أي خطأ ⇒ ``[]`` — لا كسر للوحة.
    """
    try:
        if db_path is None:
            from utils.data_paths import get_data_db_path
            db_path = get_data_db_path("pricing_v18.db")
        ro = sqlite3.connect(
            "file:" + str(db_path).replace("\\", "/") + "?mode=ro", uri=True)
        try:
            ours = {
                str(r[0]).strip().lower()
                for r in ro.execute(
                    "SELECT norm_name FROM our_catalog WHERE norm_name IS NOT NULL")
            }
            events = ro.execute(
                "SELECT competitor, norm_name, run_at FROM product_signal_events"
                " WHERE event='stock_out' AND run_at >= datetime('now', ?)",
                (f"-{int(days)} days",),
            ).fetchall()
        finally:
            ro.close()
        hits = [
            (comp, nn, ts) for comp, nn, ts in events
            if str(nn or "").strip().lower() in ours
        ]
        return group_stockouts(hits, limit=limit)
    except Exception as exc:
        logger.warning("تعذّر حساب تنبيهات النفاد (تُعاد قائمة فارغة): %s", exc)
        return []
