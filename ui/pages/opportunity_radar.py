"""ui/pages/opportunity_radar.py — 🎯 رادار الفرص (عرض فقط)

صفحة عرض خالصة تستهلك ``services.opportunity_service`` (لا تكرّر منطق الدرجة ولا
الـSQL — تستورده). تعرض أعلى المنتجات نفاداً/طلباً لدى المنافسين لالتقاطها.

قراءة فقط تماماً: الخدمة تفتح القاعدة بوضع ``mode=ro``؛ هذه الصفحة لا تكتب شيئاً
ولا تمسّ التسعير/المطابقة/الإرسال. أي فلتر هنا هو عرضٌ فقط لا يمسّ المحرّك.
"""
from __future__ import annotations

from typing import Any

from services.opportunity_service import MIN_STORE_COUNT, top_opportunities
from ui.components.page_header import render_page_header

_DEFAULT_TOP_N = 25

# أنماط تدلّ على «عيّنة/تستر» صغيرة الحجم — لفلتر العرض الاختياري فقط (لا يمسّ المحرّك).
_SAMPLE_HINTS = ("عينة", "عيّنة", "عينه", "تستر", "1.5مل", "1.2مل", "2مل")


def _is_sample(norm_name: str) -> bool:
    """هل الاسم يبدو عيّنة/تستر صغيرة؟ (تصفية عرض فقط)."""
    n = norm_name or ""
    return any(hint in n for hint in _SAMPLE_HINTS)


def render(state: Any = None, store: Any = None, container: Any = None) -> None:
    """يعرض "رادار الفرص" (قراءة فقط). التوقيع يطابق نوع ``PAGES`` في app.py."""
    import pandas as pd
    import streamlit as st

    render_page_header("رادار الفرص")
    st.caption(
        "منتجات نفَذت لدى أكثر المنافسين ولدينا فرصة التقاطها — مرتّبة بدرجة "
        "أهمية شفّافة (نفاد المخزون + انتشار عبر المتاجر + تقييم العملاء)."
    )

    # ── ضوابط العرض (تصفية/عدد — لا تمسّ المحرّك ولا الدرجة) ──
    c1, c2 = st.columns([2, 3])
    top_n = c1.slider(
        "عدد المنتجات", min_value=5, max_value=100, value=_DEFAULT_TOP_N,
        step=5, key="opp_top_n",
    )
    hide_samples = c2.checkbox(
        "إخفاء العيّنات والتستر الصغيرة", value=True, key="opp_hide_samples",
        help="فلتر عرض فقط: يُخفي أسماء تحوي «عينة/تستر» أو أحجام 1.5/2مل.",
    )

    # ── جلب من الخدمة (قراءة فقط) مع تطويق كامل — لا تُكسر الصفحة عند غياب البيانات ──
    try:
        # نجلب فائضاً قبل فلتر العرض كي يبقى العدد المطلوب مكتملاً بعد الإخفاء.
        fetch_n = top_n * 4 if hide_samples else top_n
        opps = top_opportunities(limit=fetch_n)
    except Exception as exc:  # قاعدة مفقودة/تالفة/بلا جدول — رسالة عربية واضحة لا انهيار
        st.warning(
            "تعذّر قراءة بيانات الفرص من قاعدة المنافسين حالياً. "
            "اكشط متجراً من «🕷️ كشط المنافسين» ثم عُد لهذه الصفحة."
        )
        st.caption(f"التفصيل التقني: {exc}")
        return

    if hide_samples:
        opps = [o for o in opps if not _is_sample(o.norm_name)]
    opps = opps[:top_n]

    if not opps:
        st.info(
            "لا فرص لعرضها بعد. اكشط المنافسين من «🕷️ كشط المنافسين» "
            "أو خفّف فلتر العيّنات أعلاه."
        )
        return

    st.caption(f"أعلى {len(opps)} فرصة · عتبة الظهور ≥ {MIN_STORE_COUNT} متاجر.")
    df = pd.DataFrame([
        {
            "المنتج": o.norm_name,
            "متاجر": o.store_count,
            "% نفَذ": round(100 * o.out_ratio),
            "أدنى": o.price_min,
            "وسيط": o.price_median,
            "أعلى": o.price_max,
            "السعر المقترَح": o.suggested_price if o.suggested_price is not None else "—",
            "التقييم": round(o.rating_avg, 2) if o.rating_avg is not None else None,
            "لدينا": "نعم" if o.in_our_catalog else "لا",
        }
        for o in opps
    ])
    st.dataframe(df, hide_index=True, width="stretch")
