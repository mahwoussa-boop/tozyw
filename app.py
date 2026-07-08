"""app.py — موجّه «مهووس v2» (Router + DI فقط).

≤150 سطراً، بلا منطق عمل. الملف الوحيد الذي يستورد Streamlit علوياً؛
كل وحدة أخرى تستورده كسولاً. الموجّه: شريط جانبي يوزّع على صفحات رفيعة،
وحاوية اعتماديات تحقن الخدمات. لا st.rerun خارج fragment.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))

import streamlit as st  # الاستيراد العلوي الوحيد لـ Streamlit في المشروع كله

from bootstrap import (
    Container,
    build_container,
    run_missing_analysis,
    run_pricing_analysis,
)
from ui.pages import (
    approved,
    dashboard,
    excluded,
    make_automation,
    missing,
    new_at_competitors,
    opportunity_radar,
    price_lower,
    price_raise,
    processed,
    product_factory,
    redistribute,
    review,
    scraper,
    settings,
    smart_automation,
    trash_bin,
)
from ui.reconcile import reconcile_state
from ui.state_manager import AppState, StateStore, StreamlitStore
from utils.access_gate import get_access_code, verify_code

st.set_page_config(
    page_title="مهووس — التسعير الذكي v2", page_icon="🧪", layout="wide",
)

# ── بوابة الدخول: APP_ACCESS_CODE (فشل-مفتوح عند الغياب كي لا يُقفل المالك) ──
_access_code = get_access_code()
if not _access_code:
    st.warning("⚠️ التطبيق يعمل بلا كود دخول — اضبط APP_ACCESS_CODE في .env أو secrets.toml")
elif st.session_state.get("_authed") is not True:
    st.markdown("### 🔒 «مهووس» — أدخل كود الدخول")
    _entered = st.text_input("كود الدخول", type="password", key="_access_input")
    if st.button("دخول", key="_access_btn", type="primary", use_container_width=True):
        if verify_code(_entered, _access_code):
            st.session_state["_authed"] = True
            st.rerun()
        else:
            st.error("❌ كود غير صحيح")
    st.stop()  # لا تُعرض أي صفحة قبل الدخول


@st.cache_resource(show_spinner=False)
def _container() -> Container:
    """حاوية الاعتماديات (تُبنى مرة واحدة لكل جلسة خادم)."""
    return build_container()


def _populate_our_catalog(our_df: Any) -> None:
    """يملأ جدول ``our_catalog`` من كتالوجنا المرفوع كي يعمل مطابق الملكية
    «لديك/ليس لديك» على مرجع حقيقي (بدونه يظهر كل منتج منافس «ليس لديك»).

    بيان-بيانات فقط: لا يغيّر منطق المطابقة ولا بطاقة «ليس لديك» — يملأ المصدر.
    يستخرج الأعمدة الفعلية عبر ``name_column`` وثوابت الكتالوج (لا يفترض الأسماء)؛
    إن غاب عمود الاسم لا يُدرِج شيئاً (كي لا يُفسد الجدول). أخطاؤه لا تُفشل الرفع.
    """
    try:
        from conf.constants import COL_OUR_ID, COL_OUR_PRICE
        from services.catalog_service import name_column
        from utils.db_manager import upsert_our_catalog

        ncol = name_column(our_df)
        if not ncol or ncol not in our_df.columns:
            return  # لا عمود اسم موثوق ⇒ لا إدراج (حارس ضد ملء فراغات)
        upsert_our_catalog(
            our_df,
            name_col=ncol,
            id_col=(COL_OUR_ID if COL_OUR_ID in our_df.columns else ""),
            price_col=(COL_OUR_PRICE if COL_OUR_PRICE in our_df.columns else ""),
        )
    except Exception as exc:  # الملء مساعد؛ فشله لا يوقف التحليل/الرفع
        import logging
        logging.getLogger(__name__).warning("تعذّر ملء our_catalog: %s", exc)


def _make_analyze(
    state: AppState, store: StateStore, container: Container,
) -> Callable[[Any], None]:
    """رد نداء التحليل الكامل: كتالوج → مفقودات → تسعير → v4 ذكاء → تخزين."""

    def _run(uploaded: Any) -> None:
        import time
        from core.enums import SectionType
        from services.catalog_service import load_catalog

        _t_start = time.time()
        try:
            with st.spinner("⏳ تحميل الكتالوج وكشف المفقودات (~دقيقتان لأول مرة)…"):
                our_df = load_catalog(uploaded)
                state.our_catalog = our_df
                # مرجع فحص الماركات = ماركات متجرنا الحقيقية (دقّة فحص «ماركة مفقودة»)
                from services.brand_manager import save_store_brands
                save_store_brands(our_df)
                # ملء our_catalog من نفس الكتالوج ليعمل مطابق الملكية على مرجع حقيقي.
                _populate_our_catalog(our_df)
                missing_df, mstats = run_missing_analysis(container, our_df)
            state.missing_df = missing_df

            with st.spinner("⏳ التحليل السعري الكامل: مطابقة المنافسين (~دقائق لأول مرة)…"):
                sections, result, missing_clean, astats = run_pricing_analysis(
                    container, our_df, missing_df=missing_df,
                )
            state.sections = sections
            state.missing_df = missing_clean
            try:
                result.duration_sec = round(time.time() - _t_start, 1)
            except Exception:
                pass
            state.analysis_results = result
            reconcile_state(state)

            # ── v4: تفعيل الذكاء الحقيقي بعد التحليل ──────────────────
            _run_v4_post_analysis(container, sections, result)

            state.persist_results()

            counts = result.section_counts
            recovered = int(astats.get("catalog_recovered", 0) or 0)
            recovered_txt = f" · ♻️ {recovered:,} مُستردّ" if recovered else ""
            st.toast(
                f"✅ تحليل مكتمل · 🔴 {counts.get(SectionType.PRICE_RAISE, 0):,} "
                f"· 🟢 {counts.get(SectionType.PRICE_LOWER, 0):,} "
                f"· 🔍 {mstats.get('confirmed_missing', 0):,} مفقود مؤكد"
                f"{recovered_txt}",
                icon="✅",
            )
        except Exception as exc:
            st.error(f"تعذّر التحليل: {exc}")
        state.save(store)

    return _run


def _run_v4_post_analysis(
    container: Container, sections: dict, result: Any,
) -> None:
    """يُشغّل خدمات v4 الحقيقية بعد كل تحليل — لا كود ميت.

    ⚠️ أسماء الأعمدة الرسمية (من conf.constants):
      المنتج / السعر / سعر_المنافس / المنافس / الفرق / نسبة_التطابق
    """
    import logging
    from conf.constants import (
        COL_OUR_NAME, COL_OUR_PRICE, COL_COMP_PRICE, COL_COMP_STORE,
    )
    logger = logging.getLogger("v4_pipeline")

    # 1) كشف الشذوذ: يفحص أسعار كل قسم سعري ويسجل الحالات الشاذة
    try:
        total_anomalies = 0
        for sec_name in ("price_raise", "price_lower"):
            sec_df = sections.get(sec_name)
            if sec_df is not None and not sec_df.empty:
                prices = []
                for row in sec_df.to_dict('records'):
                    our_p = float(row.get(COL_OUR_PRICE, 0) or 0)
                    comp_p = float(row.get(COL_COMP_PRICE, 0) or 0)
                    if our_p > 0:
                        prices.append(our_p)
                    if comp_p > 0:
                        prices.append(comp_p)
                if len(prices) >= 3:
                    anomalies = container.anomaly.detect(
                        prices, product_name=f"قسم_{sec_name}",
                    )
                    for a in anomalies:
                        container.anomaly.record_anomaly(a)
                    total_anomalies += len(anomalies)
        logger.info("✅ كشف الشذوذ: %d حالة شاذة من الأقسام السعرية", total_anomalies)
    except Exception as e:
        logger.warning("⚠️ كشف الشذوذ فشل: %s", e)

    # 2) تنبيهات: إشعار بنتائج التحليل
    try:
        from core.enums import SectionType
        counts = result.section_counts
        raise_n = counts.get(SectionType.PRICE_RAISE, 0)
        lower_n = counts.get(SectionType.PRICE_LOWER, 0)
        review_n = counts.get(SectionType("review"), 0)

        # طيّ إشعارات التحليل السابقة (read=1، بلا حذف) كي يظهر أحدث رقم فقط لكل فئة
        container.notifier.mark_category_read("analysis")

        if raise_n > 0:
            container.notifier.notify(
                title="🔴 منتجات تحتاج رفع سعر",
                body=f"تم رصد {raise_n} منتج بسعر أقل من المنافسين",
                severity="warning" if raise_n > 20 else "info",
                category="analysis",
            )
        if lower_n > 0:
            container.notifier.notify(
                title="🟢 منتجات بسعر أعلى",
                body=f"{lower_n} منتج سعرنا أعلى من المنافسين",
                severity="info",
                category="analysis",
            )
        if review_n > 0:
            container.notifier.notify(
                title="⚠️ منتجات تحت المراجعة",
                body=f"{review_n} منتج بحاجة لقرار يدوي",
                severity="warning",
                category="analysis",
            )
        logger.info(
            "✅ التنبيهات: raise=%d lower=%d review=%d",
            raise_n, lower_n, review_n,
        )
    except Exception as e:
        logger.warning("⚠️ التنبيهات فشلت: %s", e)

    # 3) لقطات أسعار: تسجيل وضع السوق الحالي
    try:
        snap_count = 0
        for sec_name in ("price_raise", "price_lower", "approved"):
            sec_df = sections.get(sec_name)
            if sec_df is not None and not sec_df.empty:
                for row in sec_df.head(100).to_dict('records'):
                    our_p = float(row.get(COL_OUR_PRICE, 0) or 0)
                    comp_p = float(row.get(COL_COMP_PRICE, 0) or 0)
                    comp_name = str(row.get(COL_COMP_STORE, "unknown"))
                    prod_name = str(row.get(COL_OUR_NAME, ""))
                    if our_p > 0 and comp_p > 0 and prod_name:
                        container.price_monitor.take_snapshot(
                            product_name=prod_name,
                            our_price=our_p,
                            competitor_prices={comp_name: comp_p},
                        )
                        snap_count += 1
        logger.info("✅ لقطات الأسعار: تم تسجيل %d لقطة", snap_count)
    except Exception as e:
        logger.warning("⚠️ لقطات الأسعار فشلت: %s", e)

    # 4) جودة البيانات: تقييم جودة الإدخال
    try:
        for sec_name, sec_df in sections.items():
            if sec_df is not None and not sec_df.empty:
                score = container.data_quality.score(sec_df)
                if score.overall < 50:  # مقياس 0–100
                    container.notifier.notify(
                        title=f"📊 جودة بيانات منخفضة: {sec_name}",
                        body=f"درجة الجودة {score.overall:.0f}/100 — تحقق من البيانات",
                        severity="warning",
                        category="quality",
                    )
        logger.info("✅ فحص الجودة: تم تقييم %d قسم", len(sections))
    except Exception as e:
        logger.warning("⚠️ فحص الجودة فشل: %s", e)



def _dashboard(state: AppState, store: StateStore, container: Container) -> None:
    dashboard.render(state, on_analyze=_make_analyze(state, store, container))


def _missing(state: AppState, store: StateStore, container: Container) -> None:
    missing.render(
        state, state.missing_df,
        ai_service=container.ai, export_service=container.export,
    )


def _processed(state: AppState, store: StateStore, container: Container) -> None:
    processed.render(state, ai_service=container.ai)


def _excluded_page(state: AppState, store: StateStore, container: Container) -> None:
    """غلاف المستبعد: يمرّر حاوية الاعتماديات لتمكين 🧠 الإحياء بالذكاء الاصطناعي."""
    excluded.render(
        state, state.sections if isinstance(state.sections, dict) else {},
        container=container,
    )


def _redistribute(state: AppState, store: StateStore, container: Container) -> None:
    """صفحة إعادة التوزيع بالذكاء الاصطناعي."""
    redistribute.render(state, container=container)


def _review_page(state: AppState, store: StateStore, container: Container) -> None:
    """قسم تحت المراجعة مع حقن خدمة AI لأزرار الحسم."""
    review.render(
        state, state.sections if isinstance(state.sections, dict) else {},
        ai_service=container.ai,
    )


def _scraper(state: AppState, store: StateStore, container: Container) -> None:
    scraper.render(state, container.scraper)


def _new_at_comp(state: AppState, store: StateStore, container: Container) -> None:
    """صفحة «جديد عند المنافسين» (+ نفذت) من مخزن الكشط مباشرةً."""
    new_at_competitors.render(state, container.scraper)


def _section(page: Any) -> Callable[..., None]:
    """مهايئ موحّد للأقسام السعرية/المراجعة/المستبعد."""

    def _render(state: AppState, store: StateStore, container: Container) -> None:
        # حماية: ضمان تمرير dict (لا None) لمنع انهيار البطاقات أثناء الانتقال.
        page.render(state, state.sections if isinstance(state.sections, dict) else {})

    return _render


def _settings_page(state: AppState, store: StateStore, container: Container) -> None:
    """صفحة الإعدادات."""
    settings.render(state, container=container)


def _trash_bin(state: AppState, store: StateStore, container: Container) -> None:
    """صفحة سلة المحذوفات."""
    trash_bin.render(state, container=container)


def _make_automation(state: AppState, store: StateStore, container: Container) -> None:
    """صفحة أتمتة Make."""
    make_automation.render(state, container=container)


def _smart_automation(state: AppState, store: StateStore, container: Container) -> None:
    """صفحة الأتمتة الذكية."""
    smart_automation.render(state, container=container)


def _product_factory(state: AppState, store: StateStore, container: Container) -> None:
    """صفحة مصنع المنتجات."""
    product_factory.render(state, container=container)


# إخفاء من القائمة فقط — لإعادة أي صفحة احذف اسمها من هنا (لا يحذف الصفحة ولا استيرادها).
HIDDEN_PAGES: frozenset[str] = frozenset({
    "⚡ أتمتة Make",
    "🔄 الأتمتة الذكية",
    "✨ مصنع المنتجات",
})


PAGES: dict[str, Callable[[AppState, StateStore, Container], None]] = {
    "📊 لوحة التحكم": _dashboard,
    "🆕 جديد عند المنافسين": _new_at_comp,
    "🔴 سعر أعلى": _section(price_raise),
    "🟢 سعر أقل": _section(price_lower),
    "✅ موافق عليها": _section(approved),
    "🔍 منتجات مفقودة": _missing,
    "⚠️ تحت المراجعة": _review_page,
    "⚪ مستبعد": _excluded_page,
    "🔄 إعادة التوزيع": _redistribute,
    "✅ تمت المعالجة": _processed,
    "🕷️ كشط المنافسين": _scraper,
    "🎯 رادار الفرص": opportunity_radar.render,
    "⚡ أتمتة Make": _make_automation,
    "🔄 الأتمتة الذكية": _smart_automation,
    "✨ مصنع المنتجات": _product_factory,
    "🗑️ سلة المحذوفات": _trash_bin,
    "⚙️ الإعدادات": _settings_page,
}



_NAV_KEY = "nav_page"  # مفتاح ربط الراديو بـ session_state


def _sync_nav() -> None:
    """on_change callback: يمزامن اختيار القائمة مع AppState فوراً *قبل* Rerun."""
    store = StreamlitStore()
    s = AppState.load(store)
    s.current_page = st.session_state[_NAV_KEY]
    s.save(store)


def _sidebar(state: AppState, container: Container) -> str:
    """شريط جانبي لاختيار القسم (أزرار متوسطة–كبيرة)."""
    from ui.components.page_header import sidebar_nav_css

    st.sidebar.markdown(sidebar_nav_css(), unsafe_allow_html=True)
    st.sidebar.title("🧪 مهووس v4")
    # الإشعارات: قابلة للعرض والمسح (ليست نصاً عالقاً) — تُسرد آخرها مع زرّ تحديد كمقروء.
    try:
        unread = container.notifier.unread_count()
        if unread > 0:
            _sev_icon = {"critical": "🔴", "warning": "🟡", "info": "🔵"}
            with st.sidebar.expander(f"🔔 {unread} إشعار جديد", expanded=False):
                for n in container.notifier.get_unread(limit=8):
                    st.caption(f"{_sev_icon.get(n.severity, '🔵')} **{n.title}** — {n.body}")
                if st.button("✓ تحديد الكل كمقروء", key="_notif_clear",
                             use_container_width=True):
                    container.notifier.mark_all_read()
                    st.rerun()
    except Exception as exc:
        import logging
        logging.getLogger("app").debug("شريط الإشعارات تعذّر عرضه: %s", exc)
    labels = [k for k in PAGES if k not in HIDDEN_PAGES]
    # تطهير التنقل: مفتاح محفوظ يشير لصفحة مُخفاة ⇒ أعِده للافتراضي المحروس (يمنع خطأ الراديو).
    if _NAV_KEY in st.session_state and st.session_state[_NAV_KEY] not in labels:
        st.session_state[_NAV_KEY] = labels[0]
    if state.current_page not in labels:  # لا تُبقِ الحالة مؤشِّرةً لصفحة مخفية
        state.current_page = labels[0]
    # نُهيّئ المفتاح إن لم يكن موجوداً (أول تشغيل / جلسة جديدة).
    if _NAV_KEY not in st.session_state:
        page = state.current_page if state.current_page in labels else labels[0]
        st.session_state[_NAV_KEY] = page
    return st.sidebar.radio(
        "الأقسام", labels, key=_NAV_KEY, on_change=_sync_nav,
        label_visibility="collapsed",
    )


def main() -> None:
    """نقطة الدخول: حمّل الحالة → وزّع على الصفحة → احفظ."""
    # إعادة تعيين أعلام حقن CSS لضمان تطبيق الأنماط عند كل إعادة تشغيل.
    # (session_state يبقى عبر Reruns لكن مخرجات st.markdown تُمحى — فيجب إعادة الحقن.)
    st.session_state.pop("_mhw_cmp_css", None)
    st.session_state.pop("_mhw_hdr_css", None)
    store = StreamlitStore()
    state = AppState.load(store)
    if state.restore_results():  # استعادة آخر تحليل محفوظ عند أول إقلاع للجلسة
        reconcile_state(state)  # طبّق مطابقة الفحص على اللقطة المُستعادة (idempotent)
        # مرجع فحص الماركات من الكتالوج المُستعاد (يُصحّح الفحص فوراً بلا إعادة تحليل)
        try:
            from services.brand_manager import save_store_brands
            save_store_brands(state.our_catalog)
        except Exception as exc:
            import logging
            logging.getLogger("app").debug(
                "تعذّر تحديث مرجع الماركات على الاستعادة: %s", exc,
            )
        state.save(store)
    container = _container()
    choice = _sidebar(state, container)
    state.current_page = choice
    PAGES[choice](state, store, container)
    state.save(store)


if __name__ == "__main__":
    main()
