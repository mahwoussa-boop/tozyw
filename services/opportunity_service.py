"""
services/opportunity_service.py — «رادار الفرص» (قراءة فقط، إضافة صرفة)
======================================================================
خدمة تحليلية **للقراءة فقط** فوق ``competitor_products_store`` في
``pricing_v18.db``. تُجمّع منتجات المنافسين حسب الاسم المطبّع وتعطي كل
منتج «درجة أهمية» شفّافة، لكشف فرص الطلب/الندرة في السوق.

مبادئ صارمة (متوافقة مع قواعد الاشتباك):
  • لا آثار جانبية على القاعدة إطلاقاً — الاتصال يُفتح بوضع ``mode=ro``
    (لا أيّ عملية كتابة DML/DDL في هذا الملف).
  • مسار القاعدة من ``utils.data_paths.get_data_db_path`` لا مسار ثابت.
  • المنطق مقسوم طبقتين: جلب SQL (نجس بالـI/O) ودرجة/ترتيب **نقيّ**
    (``rank_opportunities`` دالة خالصة تُختبر بلا قاعدة).

الأعمدة المؤكَّدة (استطلاع 2026-07-05):
  competitor_products_store: competitor(TEXT=المتجر), norm_name, price(REAL),
  availability(INT 0=نفَذ/1=متوفر), rating_avg(REAL nullable), rating_count(INT).
  our_catalog: norm_name (لحقل العرض in_our_catalog فقط — خارج الدرجة).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, asdict
from typing import Any, Optional

# ── أوزان الدرجة (ثوابت شفّافة قابلة للضبط — لا أرقام سحرية مدفونة) ──────────
#   الدرجة = W_STOCKOUT·نفاد + W_DEMAND·طلب + W_RATING·تقييم ، وكلها في [0,1]
#   فتكون الدرجة النهائية في [0,1] (مجموع الأوزان = 1).
W_STOCKOUT = 0.50   # الأعلى: نسبة المتاجر التي «نفَذ» لديها المنتج = فرصة بيع مباشرة
W_DEMAND   = 0.35   # الطلب: انتشار المنتج عبر المتاجر (كثرة البائعين = طلب مؤكَّد)
W_RATING   = 0.15   # الجودة: متوسط تقييم العملاء (يرجّح المنتجات المحبوبة)

# عتبة دنيا لعدد المتاجر — تستبعد ضجيج المنتج الموجود في متجر أو اثنين.
MIN_STORE_COUNT = 3

# مرجع تطبيع التقييم (سلّم التقييم 0..5).
RATING_SCALE = 5.0


@dataclass
class Opportunity:
    """صفّ فرصة واحد — نتيجة تجميع اسم مطبّع عبر المتاجر."""
    norm_name: str
    store_count: int
    out_ratio: float                 # نسبة المتاجر بلا أي عرض متوفر ∈ [0,1]
    price_min: Optional[float]
    price_median: Optional[float]
    price_max: Optional[float]
    rating_avg: Optional[float]      # متوسط التقييم (NULL متجاهَل في الحساب)
    rating_count: int
    in_our_catalog: bool             # عرض فقط — لا يدخل الدرجة
    score: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# ── الطبقة النقيّة: الدرجة والترتيب (بلا قاعدة، قابلة للاختبار مباشرة) ────────
def score_row(row: dict[str, Any], max_store_count: int) -> float:
    """
    درجة أهمية شفّافة لصفّ واحد. كل إشارة مطبّعة إلى [0,1]:
      • نفاد  = out_ratio كما هو (نسبة أصلاً).
      • طلب   = store_count ÷ أعلى store_count في المجموعة (تطبيع نسبي متين).
      • تقييم = rating_avg ÷ 5 (NULL ⇒ 0، لا يُرجّح ولا يُعاقب سلبياً).
    ``in_our_catalog`` **غير** داخل في الدرجة عمداً (تفادي فخّ المفقودات المضخَّم).
    """
    stockout = row.get("out_ratio") or 0.0
    demand = (row["store_count"] / max_store_count) if max_store_count else 0.0
    rating = ((row.get("rating_avg") or 0.0) / RATING_SCALE)
    return W_STOCKOUT * stockout + W_DEMAND * demand + W_RATING * rating


def rank_opportunities(rows: list[dict[str, Any]]) -> list[Opportunity]:
    """
    دالة خالصة: تحوّل صفوف التجميع الخام إلى ``Opportunity`` مُدرَّجة،
    مرتّبة تنازلياً بالدرجة (كسر التعادل: store_count ثم out_ratio) — متينة
    أمام تغيّر البيانات لأنها تعتمد الترتيب النسبي لا قيماً مطلقة.
    """
    if not rows:
        return []
    max_store_count = max(int(r["store_count"]) for r in rows)
    out: list[Opportunity] = []
    for r in rows:
        opp = Opportunity(
            norm_name=r["norm_name"],
            store_count=int(r["store_count"]),
            out_ratio=float(r.get("out_ratio") or 0.0),
            price_min=r.get("price_min"),
            price_median=r.get("price_median"),
            price_max=r.get("price_max"),
            rating_avg=r.get("rating_avg"),
            rating_count=int(r.get("rating_count") or 0),
            in_our_catalog=bool(r.get("in_our_catalog")),
            score=score_row(r, max_store_count),
        )
        out.append(opp)
    out.sort(key=lambda o: (o.score, o.store_count, o.out_ratio), reverse=True)
    return out


# ── الطبقة النجسة: جلب التجميع بـSQL واحد كفؤ (mode=ro، بلا حلقات فوق 175k) ──
_AGG_SQL = """
WITH base AS (
    SELECT LOWER(TRIM(norm_name)) AS nn,
           competitor, price, availability, rating_avg, rating_count
    FROM competitor_products_store
    WHERE norm_name IS NOT NULL AND TRIM(norm_name) <> ''
),
med AS (
    -- الوسيط عبر دوال النوافذ: متوسط القيمتين الوسطيتين (زوجي) أو الوسطى (فردي)
    SELECT nn, AVG(price) AS price_median
    FROM (
        SELECT nn, price,
               ROW_NUMBER() OVER (PARTITION BY nn ORDER BY price) AS rn,
               COUNT(*)     OVER (PARTITION BY nn)                AS cnt
        FROM base
        WHERE price > 0
    )
    WHERE rn IN ((cnt + 1) / 2, (cnt + 2) / 2)
    GROUP BY nn
),
agg AS (
    SELECT nn,
           COUNT(DISTINCT competitor) AS store_count,
           COUNT(DISTINCT competitor)
               - COUNT(DISTINCT CASE WHEN availability = 1 THEN competitor END)
               AS out_stores,
           MIN(CASE WHEN price > 0 THEN price END) AS price_min,
           MAX(CASE WHEN price > 0 THEN price END) AS price_max,
           AVG(rating_avg)   AS rating_avg,   -- AVG يتجاهل NULL تلقائياً
           SUM(rating_count) AS rating_count
    FROM base
    GROUP BY nn
)
SELECT a.nn                                        AS norm_name,
       a.store_count                               AS store_count,
       CAST(a.out_stores AS REAL) / a.store_count  AS out_ratio,
       a.price_min                                 AS price_min,
       m.price_median                              AS price_median,
       a.price_max                                 AS price_max,
       a.rating_avg                                AS rating_avg,
       a.rating_count                              AS rating_count,
       CASE WHEN EXISTS (
           SELECT 1 FROM our_catalog o
           WHERE LOWER(TRIM(o.norm_name)) = a.nn
       ) THEN 1 ELSE 0 END                         AS in_our_catalog
FROM agg a
LEFT JOIN med m ON m.nn = a.nn
WHERE a.store_count >= ?
"""


def _ro_connect(db_path: str) -> sqlite3.Connection:
    """اتصال قراءة-فقط صارم (mode=ro) — أي محاولة كتابة تفشل على مستوى SQLite."""
    uri = "file:" + db_path.replace("\\", "/") + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _fetch_aggregates(db_path: str, min_stores: int) -> list[dict[str, Any]]:
    """يشغّل التجميع الوحيد على القاعدة (قراءة فقط) ويعيد صفوفاً كقواميس."""
    conn = _ro_connect(db_path)
    try:
        cur = conn.execute(_AGG_SQL, (min_stores,))
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def top_opportunities(
    limit: int = 25,
    min_stores: int = MIN_STORE_COUNT,
    db_path: Optional[str] = None,
) -> list[Opportunity]:
    """
    الواجهة العامة: يجلب التجميع (قراءة فقط) ثم يُدرّج ويعيد أعلى ``limit`` فرصة.
    ``db_path`` اختياري (للاختبار)؛ افتراضاً مسار الوصول القياسي.
    """
    if db_path is None:
        from utils.data_paths import get_data_db_path  # استيراد كسول — يبقي الوحدة خفيفة
        db_path = get_data_db_path("pricing_v18.db")
    rows = _fetch_aggregates(db_path, min_stores)
    ranked = rank_opportunities(rows)
    return ranked[:limit] if limit and limit > 0 else ranked
