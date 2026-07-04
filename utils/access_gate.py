"""utils/access_gate.py — بوابة كود الدخول للواجهة.

الكود يُقرأ من APP_ACCESS_CODE (متغير بيئة أولاً ثم st.secrets) — لا سرّ في الكود أبداً.
غياب الكود = فشل-مفتوح مقصود (تحذير فقط) كي لا يُقفل المالك قبل ضبط السر.
"""
import hmac
import os


def _read_st_secrets() -> str:
    """APP_ACCESS_CODE من st.secrets (استيراد كسول)؛ "" عند الغياب أو خارج Streamlit."""
    try:
        import streamlit as st
        return str(st.secrets.get("APP_ACCESS_CODE", "") or "").strip()
    except Exception:
        return ""


def get_access_code() -> str:
    """كود الدخول المضبوط: البيئة أولاً ثم st.secrets؛ "" عند الغياب."""
    return (os.environ.get("APP_ACCESS_CODE") or "").strip() or _read_st_secrets()


def verify_code(entered: str, expected: str) -> bool:
    """مقارنة ثابتة الزمن (hmac.compare_digest)؛ False دوماً عند غياب الكود المتوقع."""
    if not expected:
        return False
    return hmac.compare_digest(
        str(entered or "").encode("utf-8"), str(expected).encode("utf-8"),
    )
