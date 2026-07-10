"""ui/components/product_timeline.py — خط زمني بصري لحياة المنتج."""
# 🟡 RESERVED-KEEP (2026-07-10 — بقرار المالك: توثيق قابل للتراجع، لا حذف):
# مكوّن واجهة جديد قيد التنفيذ — صفر مستوردين في المستودع (اسم product_timeline في
# api/main.py:180 وtest_api.py:106 دالّة/اختبار مسار API مختلف تماماً، لا استيراد لهذا
# المكوّن). محجوز لدمج «الخط الزمني» مستقبلاً. لا يُحذف. التراجع = حذف هذا التعليق.
import streamlit as st
from datetime import datetime
from typing import Optional


def render_timeline(events: list[dict], *, title: str = "الخط الزمني") -> None:
    """يعرض خطاً زمنياً بصرياً لأحداث المنتج.
    
    كل حدث dict يحتوي:
    - timestamp: str (ISO format)
    - event_type: str
    - old_state: str (optional)
    - new_state: str (optional)
    - actor: str
    - data: dict
    """
    st.subheader(f"📅 {title}")
    
    if not events:
        st.info("لا توجد أحداث بعد.")
        return
    
    # Map event types to emojis
    EVENT_ICONS = {
        "state_change": "🔄",
        "price_update": "💰",
        "analysis": "🔍",
        "approval": "✅",
        "rejection": "❌",
        "rollback": "⏪",
        "anomaly": "⚠️",
        "auto_executed": "🤖",
        "feedback": "💬",
        "created": "🆕",
    }
    
    STATE_COLORS = {
        "discovered": "#9E9E9E",
        "analyzing": "#2196F3",
        "priced": "#4CAF50",
        "review": "#FF9800",
        "approved": "#8BC34A",
        "rejected": "#F44336",
        "published": "#00BCD4",
        "monitoring": "#673AB7",
        "archived": "#795548",
    }
    
    for i, event in enumerate(events):
        icon = EVENT_ICONS.get(event.get("event_type", ""), "📌")
        ts = event.get("timestamp", "")
        if isinstance(ts, str) and ts:
            try:
                dt = datetime.fromisoformat(ts)
                ts_display = dt.strftime("%Y-%m-%d %H:%M")
            except ValueError:
                ts_display = ts
        else:
            ts_display = str(ts)
        
        event_type = event.get("event_type", "unknown")
        actor = event.get("actor", "system")
        old_state = event.get("old_state", "")
        new_state = event.get("new_state", "")
        data = event.get("data", {})
        
        # Build display
        col1, col2 = st.columns([1, 4])
        with col1:
            st.caption(ts_display)
        with col2:
            if old_state and new_state:
                old_color = STATE_COLORS.get(old_state, "#9E9E9E")
                new_color = STATE_COLORS.get(new_state, "#9E9E9E")
                st.markdown(
                    f"{icon} **{event_type}**: "
                    f"<span style='color:{old_color}'>{old_state}</span> → "
                    f"<span style='color:{new_color}'>{new_state}</span> "
                    f"<small>({actor})</small>",
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(f"{icon} **{event_type}** <small>({actor})</small>", unsafe_allow_html=True)
            
            # Show additional data if present
            if data:
                if isinstance(data, str):
                    import json
                    try:
                        data = json.loads(data)
                    except (json.JSONDecodeError, TypeError):
                        data = {}
                if data:
                    with st.expander("تفاصيل", expanded=False):
                        for k, v in data.items():
                            st.text(f"{k}: {v}")
        
        # Separator (except last)
        if i < len(events) - 1:
            st.divider()


def render_state_badge(state: str) -> None:
    """يعرض شارة ملونة لحالة المنتج."""
    STATE_BADGES = {
        "discovered": ("🔍 مُكتشف", "gray"),
        "analyzing": ("⚙️ قيد التحليل", "blue"),
        "priced": ("💰 مُسعّر", "green"),
        "review": ("📝 مراجعة", "orange"),
        "pending_approval": ("⏳ بانتظار الموافقة", "orange"),
        "approved": ("✅ مُوافق", "green"),
        "rejected": ("❌ مرفوض", "red"),
        "published": ("📤 منشور", "blue"),
        "monitoring": ("👁️ مراقبة", "violet"),
        "archived": ("📦 مؤرشف", "gray"),
        "needs_review": ("⚠️ يحتاج مراجعة", "orange"),
        "escalated": ("🚨 مُصعّد", "red"),
    }
    label, color = STATE_BADGES.get(state, (f"❓ {state}", "gray"))
    st.markdown(f":{color}[{label}]")


def render_product_card(entity: dict) -> None:
    """يعرض بطاقة ملخص لكيان المنتج."""
    st.markdown(f"### {entity.get('name', 'منتج')}")
    
    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("السعر الحالي", f"{entity.get('current_price', 0):.2f} ر.س")
    with col2:
        suggested = entity.get('suggested_price')
        if suggested:
            delta = suggested - entity.get('current_price', 0)
            st.metric("السعر المقترح", f"{suggested:.2f} ر.س", f"{delta:+.2f}")
        else:
            st.metric("السعر المقترح", "—")
    with col3:
        confidence = entity.get('ai_confidence', 0)
        st.metric("ثقة AI", f"{confidence:.0%}")
    
    render_state_badge(entity.get('state', 'discovered'))
