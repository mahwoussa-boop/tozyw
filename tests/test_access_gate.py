"""اختبارات بوابة الدخول (utils/access_gate.py) — منطق بحت عبر البيئة، بلا Streamlit."""
from utils import access_gate


def test_verify_code_correct():
    """كود صحيح ⇒ True."""
    assert access_gate.verify_code("code-123", "code-123") is True


def test_verify_code_wrong():
    """كود خاطئ ⇒ False."""
    assert access_gate.verify_code("wrong", "code-123") is False


def test_get_access_code_absent(monkeypatch):
    """غياب APP_ACCESS_CODE (بيئة وسر) ⇒ سلسلة فارغة (فشل-مفتوح)."""
    monkeypatch.delenv("APP_ACCESS_CODE", raising=False)
    monkeypatch.setattr(access_gate, "_read_st_secrets", lambda: "")
    assert access_gate.get_access_code() == ""
