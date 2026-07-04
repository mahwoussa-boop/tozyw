"""ui/pages/dashboard.py — لوحة التحكم (رفع + تحليل + مؤشرات + بطاقات أقسام).

غلاف رفيع: المنطق في الخدمات، والتحليل عبر رد نداء محقون (``on_analyze``).
دوال الحالة/المؤشرات/الملخّص خالصة وقابلة للاختبار بلا Streamlit.
"""
from __future__ import annotations

import html
from typing import Any, Callable, Optional

import pandas as pd

from conf.constants import SECTION_LABELS
from ui.state_manager import AppState


def _h(value: Any) -> str:
    """ترميز HTML آمن (يمنع تسرّب رموز اسم المنتج/المتجر إلى الوسم)."""
    return html.escape(str(value), quote=True)


def conservation_status(report: Any) -> tuple[bool, str]:
    """حالة شريط حفظ البيانات (أخضر إن لا ضياع ولا تكرار)."""
    if report is None:
        return True, "ℹ️ لم يُجرَ تحليل بعد"
    if report.is_balanced:
        return True, "✅ حفظ البيانات سليم (لا ضياع ولا تكرار)"
    return False, f"❌ خلل: فجوة={report.gap} · تكرار={report.duplicate_count}"


def kpi_metrics(result: Any) -> list[tuple[str, int]]:
    """مؤشرات الأقسام من نتيجة التحليل (خالص)."""
    counts = getattr(result, "section_counts", None)
    if not counts:
        return []
    return [(SECTION_LABELS[section], count) for section, count in counts.items()]


def kpi_breakdown(result: Any) -> list[tuple[str, int, float]]:
    """مؤشرات الأقسام مع نسبتها المئوية من الإجمالي (خالص)."""
    counts = getattr(result, "section_counts", None)
    if not counts:
        return []
    total = sum(counts.values()) or 1
    return [
        (SECTION_LABELS[section], count, count / total * 100)
        for section, count in counts.items()
    ]


def top_urgent_products(
    sections: Optional[dict], n: int = 5,
) -> list[dict[str, Any]]:
    """أهم ``n`` فرصة ربح: من «🟢 سعر أقل» (سعرنا أقل من المنافس) مرتّبة تنازلياً
    بأكبر فجوة (المنافس − سعرنا) = أكبر ربح ضائع يمكن استرداده برفع السعر.

    دالة خالصة قابلة للاختبار. تُحسب الفجوة مُتجَّهةً من السعرين مباشرةً (لا تعتمد
    على إشارة عمود «الفرق»)، ثم تُقتطع أعلى ``n`` (بلا حلقة عرض ثقيلة).
    """
    from conf.constants import (
        COL_COMP_PRICE, COL_COMP_STORE, COL_OUR_NAME, COL_OUR_PRICE,
    )

    if not sections:
        return []
    df = sections.get("price_lower")
    if df is None or getattr(df, "empty", True):
        return []
    if COL_OUR_PRICE not in df.columns or COL_COMP_PRICE not in df.columns:
        return []
    tmp = df.copy()
    our = pd.to_numeric(tmp[COL_OUR_PRICE], errors="coerce").fillna(0.0)
    comp = pd.to_numeric(tmp[COL_COMP_PRICE], errors="coerce").fillna(0.0)
    tmp["_gap"] = (comp - our).clip(lower=0.0)            # ربح قابل للاسترداد فقط
    tmp = tmp[(comp > 0) & (tmp["_gap"] > 0)]             # فرص حقيقية فقط
    tmp = tmp.sort_values("_gap", ascending=False).head(max(n, 0))

    def _f(v: Any) -> float:
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    return [
        {
            "name": str(r.get(COL_OUR_NAME, "") or "—"),
            "our_price": _f(r.get(COL_OUR_PRICE, 0)),
            "comp_price": _f(r.get(COL_COMP_PRICE, 0)),
            "store": str(r.get(COL_COMP_STORE, "") or ""),
            "gap": _f(r.get("_gap", 0)),
        }
        for _, r in tmp.iterrows()
    ]


def last_analysis_summary(result: Any) -> Optional[tuple[str, int]]:
    """ملخّص آخر تحليل (التاريخ، الإجمالي) أو None إن لم يُجرَ تحليل. خالص."""
    if result is None:
        return None
    created = getattr(result, "created_at", None)
    counts = getattr(result, "section_counts", None) or {}
    total = int(getattr(result, "total", 0) or sum(counts.values()))
    date_str = created.strftime("%Y-%m-%d %H:%M") if created is not None else "—"
    return date_str, total


def quality_report_data(df: Optional[pd.DataFrame]) -> Optional[dict]:
    """يُجمِّع بيانات تقرير جودة البيانات من DataFrame (دالة خالصة بلا Streamlit).

    يُنشئ ``DataQualityScorer`` محلياً (بلا Container) ويُعيد قاموساً
    يصلح للعرض أو الاختبار. يعيد ``None`` إذا كان الإدخال فارغاً.

    المعاملات:
        df: جدول المنتجات (قد يكون None).

    المخرجات:
        قاموس يحتوي: overall, grade, completeness, consistency,
        price_validity, freshness, total_rows, issues (كقائمة قواميس).
    """
    if df is None or df.empty:
        return None

    from services.monitoring.data_quality import DataQualityScorer

    scorer = DataQualityScorer()
    result = scorer.score(df)

    return {
        "overall": result.overall,
        "grade": result.grade,
        "completeness": result.completeness,
        "consistency": result.consistency,
        "price_validity": result.price_validity,
        "freshness": result.freshness,
        "total_rows": result.total_rows,
        "issues": [
            {
                "issue_id": iss.issue_id,
                "severity": iss.severity,
                "category": iss.category,
                "message": iss.message,
                "affected_rows": iss.affected_rows,
                "sample_values": iss.sample_values,
            }
            for iss in result.issues
        ],
    }


def _catalog_fingerprint(df: Optional[pd.DataFrame]) -> tuple:
    """بصمة رخيصة للكاش: (عدد الصفوف، أسماء الأعمدة). لا تهزّ الـDataFrame كله.

    كافية لتمييز أي كتالوج مختلف عملياً (تحليل جديد ⇒ صفوف/أعمدة مختلفة)،
    وتتجنّب كلفة هاش ملايين الخلايا في ``st.cache_data``.
    """
    if df is None:
        return (0, ())
    return (int(len(df)), tuple(str(c) for c in df.columns))


_quality_cache: Any = None  # يُهيّأ كسولاً — يُبقي streamlit خارج استيراد الوحدة


def _get_quality_cache() -> Any:
    """نسخة ``quality_report_data`` المُخزَّنة مؤقتاً (تُبنى مرّة، هويّة ثابتة عبر التشغيلات).

    المفتاح = البصمة الرخيصة فقط؛ الـ``_df`` (بسابقة ``_``) لا يُهاش — يُمرَّر للحساب
    عند الحاجة. التخزين لا يغيّر الناتج — يعيد استخدام حساب نفس البصمة فقط.
    """
    global _quality_cache
    if _quality_cache is None:
        import streamlit as st

        @st.cache_data(show_spinner=False)
        def _compute(fingerprint: tuple, _df: Optional[pd.DataFrame]) -> Optional[dict]:
            return quality_report_data(_df)

        _quality_cache = _compute
    return _quality_cache


# ── ألوان التصنيفات ──────────────────────────────────────────────
_GRADE_COLORS: dict[str, str] = {
    "A": "#10B981",
    "B": "#3B82F6",
    "C": "#F59E0B",
    "D": "#F97316",
    "F": "#EF4444",
}

_SEVERITY_ICONS: dict[str, str] = {
    "error": "❌",
    "warning": "⚠️",
    "info": "ℹ️",
}

_DIMENSION_LABELS: dict[str, str] = {
    "completeness": "الاكتمال",
    "consistency": "التناسق",
    "price_validity": "صحة الأسعار",
    "freshness": "الحداثة",
}


def _render_quality_report(state: AppState) -> None:
    """يعرض بطاقة تقرير جودة البيانات بتصميم زجاجي متسق مع هوية لوحة التحكم.

    يستدعي ``quality_report_data`` ثم يبني HTML بتنسيق RTL
    يتضمن شارة التصنيف وأشرطة الأبعاد الأربعة وقائمة المشاكل.
    """
    import streamlit as st

    catalog = state.our_catalog
    report = _get_quality_cache()(_catalog_fingerprint(catalog), catalog)
    if report is None:
        return

    grade = report["grade"]
    overall = report["overall"]
    grade_color = _GRADE_COLORS.get(grade, "#818CF8")

    # ── أشرطة الأبعاد الأربعة ────────────────────────────────
    bars_html = ""
    for key, label in _DIMENSION_LABELS.items():
        value = report.get(key, 0.0)
        # لون الشريط يتدرج مع القيمة
        if value >= 75:
            bar_color = "#10B981"
        elif value >= 50:
            bar_color = "#F59E0B"
        else:
            bar_color = "#EF4444"
        bars_html += (
            f'<div style="margin-bottom:8px">'
            f'<div style="display:flex;justify-content:space-between;'
            f'font-size:.75rem;color:#94A3B8;margin-bottom:3px">'
            f'<span>{label}</span><span>{value:.0f}%</span></div>'
            f'<div style="background:#1F2937;border-radius:3px;height:6px;overflow:hidden">'
            f'<div style="width:{value}%;height:100%;background:{bar_color};'
            f'border-radius:3px;transition:width .4s ease"></div>'
            f'</div></div>'
        )

    # ── البطاقة الرئيسية ─────────────────────────────────────
    card_html = (
        f'<div style="background:rgba(22,22,26,.9);border:1px solid #1F2937;'
        f'border-radius:12px;padding:20px 24px;margin:10px 0 14px;'
        f'direction:rtl;font-family:Tajawal,sans-serif">'
        # ── الصف العلوي: شارة التصنيف + العنوان ──
        f'<div style="display:flex;align-items:center;gap:16px;margin-bottom:16px">'
        f'<div style="min-width:64px;height:64px;border-radius:14px;'
        f'background:{grade_color}18;border:2px solid {grade_color};'
        f'display:flex;flex-direction:column;align-items:center;justify-content:center">'
        f'<span style="font-size:1.7rem;font-weight:900;color:{grade_color};'
        f'line-height:1">{grade}</span>'
        f'<span style="font-size:.6rem;color:{grade_color};opacity:.8">{overall:.0f}/100</span>'
        f'</div>'
        f'<div>'
        f'<div style="font-size:1rem;font-weight:700;color:#E2E8F0;margin-bottom:2px">'
        f'📊 تقرير جودة البيانات</div>'
        f'<div style="font-size:.75rem;color:#94A3B8">'
        f'{report["total_rows"]:,} صف · {len(report["issues"])} ملاحظة</div>'
        f'</div></div>'
        # ── أشرطة الأبعاد ──
        f'{bars_html}'
        f'</div>'
    )
    st.markdown(card_html, unsafe_allow_html=True)

    # ── قائمة المشاكل (قابلة للطي) ─────────────────────────
    issues = report.get("issues", [])
    if issues:
        with st.expander(f"🔍 تفاصيل الملاحظات ({len(issues)})", expanded=False):
            for iss in issues:
                icon = _SEVERITY_ICONS.get(iss["severity"], "ℹ️")
                sev_color = {
                    "error": "#EF4444",
                    "warning": "#F59E0B",
                    "info": "#94A3B8",
                }.get(iss["severity"], "#94A3B8")
                sample_text = ""
                if iss.get("sample_values"):
                    sample_text = (
                        f'<div style="font-size:.68rem;color:#64748B;'
                        f'margin-top:2px">'
                        f'أمثلة: {", ".join(str(v) for v in iss["sample_values"][:3])}'
                        f'</div>'
                    )
                issue_html = (
                    f'<div style="background:rgba(22,22,26,.7);border:1px solid #1F2937;'
                    f'border-right:3px solid {sev_color};border-radius:8px;'
                    f'padding:8px 12px;margin-bottom:6px;direction:rtl;'
                    f'font-family:Tajawal,sans-serif">'
                    f'<div style="display:flex;justify-content:space-between;'
                    f'align-items:center">'
                    f'<span style="font-size:.8rem;color:#E2E8F0">'
                    f'{icon} {iss["message"]}</span>'
                    f'<span style="font-size:.68rem;color:{sev_color};'
                    f'font-weight:600">{iss["affected_rows"]:,} صف</span>'
                    f'</div>'
                    f'{sample_text}'
                    f'</div>'
                )
                st.markdown(issue_html, unsafe_allow_html=True)


def _render_upload(state: AppState, on_analyze: Optional[Callable[..., Any]]) -> None:
    """منطقة الرفع + زرّ التحليل مع شريط حالة متحرك (st.status + st.progress)."""
    import streamlit as st

    uploaded = st.file_uploader("📤 ارفع كتالوجنا (CSV/Excel)", type=["csv", "xlsx"])
    can_run = uploaded is not None and on_analyze is not None
    if st.button("🚀 ابدأ التحليل", disabled=not can_run or state.is_analysis_running):
        with st.status("⏳ جاري التحليل الكامل…", expanded=True) as status:
            bar = st.progress(0, text="بدء التحليل…")
            bar.progress(30, text="كشف المفقودات ومطابقة المنافسين…")
            on_analyze(uploaded)  # type: ignore[misc]
            bar.progress(100, text="اكتمل")
            status.update(label="✅ اكتمل التحليل", state="complete")


def _render_summary(state: AppState) -> None:
    """ملخّص آخر تحليل (شريط لاصق زجاجي مدمج)."""
    import streamlit as st

    from ui.components.page_header import section_accent

    summary = last_analysis_summary(state.analysis_results)
    if summary is None:
        return
    date_str, total = summary
    catalog = state.our_catalog
    catalog_n = len(catalog) if catalog is not None else 0
    accent = section_accent("dashboard")
    parts = (
        f'<span class="st-i">📅 آخر تحليل <b>{date_str}</b></span>'
        f'<span class="st-i">📦 إجمالي <b>{total:,}</b> منتج</span>'
    )
    if catalog_n and catalog_n != total:
        parts += f'<span class="st-i">🗂️ كتالوج <b>{catalog_n:,}</b></span>'
    # مدّة التحليل (إن سُجّلت) — دقائق وثوانٍ بصيغة مفهومة.
    dur = float(getattr(state.analysis_results, "duration_sec", 0) or 0)
    if dur > 0:
        dur_txt = f"{dur/60:.1f} دقيقة" if dur >= 60 else f"{dur:.0f} ثانية"
        parts += f'<span class="st-i">⏱️ استغرق <b>{dur_txt}</b></span>'
    st.markdown(
        f'<div class="mhw-ctrl" style="--ac:{accent}">'
        f'<div class="st-row">{parts}</div></div>',
        unsafe_allow_html=True,
    )
    st.caption("💾 النتائج تُحفظ تلقائياً وتظهر عند إعادة فتح التطبيق — لتحديثها ارفع كتالوجاً جديداً أو شغّل كشطاً ثم أعد التحليل.")


def _render_banner(state: AppState) -> None:
    """شريط حفظ البيانات (أخضر/أحمر)."""
    import streamlit as st

    report = getattr(state.analysis_results, "reconciliation", None)
    ok, text = conservation_status(report)
    if report is None:  # لا تحليل بعد — رسالة محايدة (أزرق) لا نجاح (أخضر)
        st.info(text)
    else:
        (st.success if ok else st.error)(text)


def _render_kpis(state: AppState) -> None:
    """بطاقات مؤشرات الأقسام الملوّنة (HTML مدمج متناسق مع هوية التطبيق)."""
    import streamlit as st

    from conf.constants import COLORS
    from core.enums import SectionType

    breakdown = kpi_breakdown(state.analysis_results)
    if not breakdown:
        return
    st.subheader("توزيع الأقسام")
    # بناء بطاقات مصغرة ملوّنة لكل قسم
    _sec_colors = {
        SectionType.PRICE_RAISE: COLORS["raise"],
        SectionType.PRICE_LOWER: COLORS["lower"],
        SectionType.APPROVED: COLORS["approved"],
        SectionType.MISSING: COLORS["missing"],
        SectionType.REVIEW: COLORS["review"],
        SectionType.EXCLUDED: COLORS["excluded"],
    }
    cards_html = ""
    for label, count, pct in breakdown:
        # استخراج اللون من التسمية (الأيقونة الأولى → القسم)
        sec_key = next(
            (s for s, lbl in SECTION_LABELS.items() if lbl == label),
            None,
        )
        color = _sec_colors.get(sec_key, "#818CF8") if sec_key else "#818CF8"
        cards_html += (
            f'<div style="flex:1;min-width:120px;background:rgba(22,22,26,.9);'
            f'border:1px solid #1F2937;border-top:3px solid {color};'
            f'border-radius:10px;padding:10px 12px;text-align:center">'
            f'<div style="font-size:.72rem;color:#94A3B8;margin-bottom:3px">{label}</div>'
            f'<div style="font-size:1.6rem;font-weight:900;color:#E2E8F0;line-height:1.1">'
            f'{count:,}</div>'
            f'<div style="font-size:.68rem;color:{color};font-weight:700;margin-top:2px">'
            f'{pct:.1f}%</div>'
            f'</div>'
        )
    st.markdown(
        f'<div style="display:flex;gap:8px;flex-wrap:wrap;direction:rtl;'
        f'font-family:Tajawal,sans-serif;margin:4px 0 10px">{cards_html}</div>',
        unsafe_allow_html=True,
    )


def _render_urgent(state: AppState) -> None:
    """أهم 5 منتجات تحتاج إجراءً عاجلاً (أكبر فرق سعري في «🔴 سعر أعلى»)."""
    import streamlit as st

    sections = state.sections if isinstance(state.sections, dict) else {}
    rows = top_urgent_products(sections, n=5)
    if not rows:
        return
    st.subheader("🚀 أكبر فرص الربح — منتجاتك أرخص من المنافس")
    cards = ""
    for r in rows:
        gap = r["gap"]
        cards += (
            f'<div style="display:flex;align-items:center;gap:12px;'
            f'background:rgba(22,22,26,.9);border:1px solid #1F2937;'
            f'border-right:3px solid #10B981;border-radius:10px;'
            f'padding:9px 13px;margin:6px 0;direction:rtl">'
            f'<div style="flex:1;min-width:0">'
            f'<div style="font-size:.95rem;font-weight:700;color:#E2E8F0;'
            f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis">'
            f'{_h(r["name"])}</div>'
            f'<div style="font-size:.72rem;color:#94A3B8">'
            f'سعرنا {r["our_price"]:,.0f} · المنافس {r["comp_price"]:,.0f}'
            f'{" · 🏬 " + _h(r["store"]) if r["store"] else ""}</div>'
            f'</div>'
            f'<div style="text-align:center;min-width:104px;flex-shrink:0">'
            f'<div style="font-size:1.35rem;font-weight:900;color:#10B981;'
            f'line-height:1">+{gap:,.0f}<small style="font-size:.55rem;'
            f'color:#94A3B8"> ر.س فرصة رفع</small></div></div>'
            f'</div>'
        )
    st.markdown(
        f'<div style="font-family:Tajawal,sans-serif;margin:2px 0 12px">{cards}</div>',
        unsafe_allow_html=True,
    )


def render(state: AppState, *, on_analyze: Optional[Callable[..., Any]] = None) -> None:
    """يعرض لوحة التحكم كاملة."""
    from ui.components.page_header import render_page_header

    render_page_header("لوحة التحكم", section="dashboard")
    _render_upload(state, on_analyze)
    _render_quality_report(state)
    _render_summary(state)
    _render_banner(state)
    _render_kpis(state)
    _render_urgent(state)
