"""services/top_competitor_service.py — وسم «أكبر منافس» لكل منتج (كاش مشتق).

لكل منتج (بصمة ``norm_name``) نحدّد المنافس **الأقوى** = صاحب أعلى عدد تقييمات
(``rating_count``)، ثم أعلى متوسط تقييم عند التعادل. عدد التقييمات وكيل معقول
لحجم المبيعات في سلة (التقييم يأتي بعد شراء)، وهو البيانات المتوفرة فعلاً — لا
يوجد عدّاد مبيعات في المصدر.

يُبنى كاش ``product_top_competitor`` وقت الكشط (حيث لا أحد ينتظر) بنمط
``opportunity_scores`` نفسه: DELETE+INSERT ذرّي، خطأ⇒0، والقراءة مفهرسة على
``norm_name`` فلا رياضيات على مسار فتح الصفحة. أي غياب بيانات ⇒ لا وسم (تدهور
لطيف — الصفحة كما هي اليوم).

القاعدة الحاكمة (كاش لا أرشيف): DELETE+INSERT مسموح على هذا الجدول وحده.
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone
from typing import Iterable, Optional

logger = logging.getLogger(__name__)

_TABLE = "product_top_competitor"

# منتج يُعدّ «له منافس أقوى» فقط إذا وُجد تقييم واحد على الأقل — بلا تقييمات لا
# معنى للترتيب (كل الأصفار سواء). قياس حيّ 2026-07-10: 5,815 منتجاً متعدّد
# المنافسين له تقييم (32.9%)، بتمايز واضح (منافس بـ1656 مقابل آخرين بـ1-3).
_REBUILD_SQL = """
SELECT norm_name, competitor, rating_count, rating_avg
FROM (
    SELECT norm_name, competitor,
           COALESCE(rating_count, 0) AS rating_count,
           COALESCE(rating_avg, 0.0) AS rating_avg,
           ROW_NUMBER() OVER (
               PARTITION BY norm_name
               ORDER BY COALESCE(rating_count, 0) DESC, COALESCE(rating_avg, 0.0) DESC
           ) AS rn
    FROM competitor_products_store
    WHERE norm_name != '' AND COALESCE(rating_count, 0) > 0
)
WHERE rn = 1
"""


def rebuild_top_competitor(db_path: Optional[str] = None) -> int:
    """يعيد بناء ``product_top_competitor`` (كاش مشتق) وقت الكشط؛ DELETE+INSERT ذرّي؛ خطأ⇒0."""
    from utils.data_paths import get_data_db_path
    db_path = db_path or get_data_db_path("pricing_v18.db")
    try:
        ts = datetime.now(timezone.utc).isoformat()
        conn = sqlite3.connect(db_path)
        try:
            rows = conn.execute(_REBUILD_SQL).fetchall()
            conn.execute(
                f"CREATE TABLE IF NOT EXISTS {_TABLE} ("
                "norm_name TEXT PRIMARY KEY, competitor TEXT, "
                "rating_count INTEGER, rating_avg REAL, rebuilt_at TEXT)"
            )
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_topcomp_nn ON {_TABLE}(norm_name)")
            payload = [
                (str(r[0]), str(r[1] or ""), int(r[2] or 0), float(r[3] or 0.0), ts)
                for r in rows
            ]
            with conn:
                conn.execute(f"DELETE FROM {_TABLE}")
                conn.executemany(
                    f"INSERT INTO {_TABLE} (norm_name, competitor, rating_count, rating_avg, rebuilt_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    payload,
                )
            return len(payload)
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("rebuild_top_competitor فشل: %s", exc)
        return 0


def top_competitor_map(
    norm_names: Optional[Iterable[str]] = None, db_path: Optional[str] = None,
) -> dict[str, dict]:
    """قراءة مفهرسة: ``{norm_name: {competitor, rating_count, rating_avg}}``.

    دفعة واحدة للصفحة (لا استعلام لكل صف). آمنة تماماً: أي خطأ/غياب جدول ⇒ ``{}``
    فلا تكسر أي صفحة. ``norm_names`` اختياري لتحديد نطاق القراءة (غيابه ⇒ الكل).
    """
    from utils.data_paths import get_data_db_path
    db_path = db_path or get_data_db_path("pricing_v18.db")
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            cur = conn.execute(
                f"SELECT norm_name, competitor, rating_count, rating_avg FROM {_TABLE}"
            )
            rows = cur.fetchall()
        finally:
            conn.close()
    except Exception:
        return {}
    wanted = set(norm_names) if norm_names is not None else None
    out: dict[str, dict] = {}
    for nn, comp, rc, ra in rows:
        if wanted is not None and nn not in wanted:
            continue
        out[nn] = {"competitor": comp, "rating_count": int(rc or 0), "rating_avg": float(ra or 0.0)}
    return out


def top_competitor_badge(info: Optional[dict]) -> str:
    """نص وسم «⭐ الأقوى» من صفّ الخريطة (عرض فقط). فارغ آمن عند غياب البيانات."""
    if not info:
        return ""
    comp = str(info.get("competitor", "") or "").strip()
    rc = int(info.get("rating_count", 0) or 0)
    if not comp or rc <= 0:
        return ""
    avg = float(info.get("rating_avg", 0.0) or 0.0)
    star = f" ★{avg:.1f}" if avg > 0 else ""
    return f"⭐ الأقوى: {comp} · {rc:,} تقييم{star}"
