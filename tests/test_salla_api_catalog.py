"""tests/test_salla_api_catalog.py — سحب كتالوج المتجر من Salla (بلا شبكة).

يحقن دالة GET مزيّفة فيختبر التطبيع + ترقيم الصفحات + الأمان (بلا توكن/خطأ).
"""
import pytest

from utils import salla_api


class _Resp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        return self._payload


def _two_page_get(pages):
    """يبني GET مزيّفاً يعيد صفحات حسب params['page']."""
    def _get(url, **kw):
        page = int(kw.get("params", {}).get("page", 1))
        return pages.get(page, _Resp({"data": []}))
    return _get


# ════════════════════════════════════════════════════════════════════
#  التطبيع
# ════════════════════════════════════════════════════════════════════
def test_norm_product_brand_dict() -> None:
    row = salla_api._norm_product(
        {"id": 5, "name": "ديور سوفاج 100مل", "sku": "D-1",
         "brand": {"id": 1, "name": "Dior"}, "barcode": "3348901250197"}
    )
    assert row["أسم المنتج"] == "ديور سوفاج 100مل"
    assert row["الماركة"] == "Dior"
    assert row["رمز المنتج sku"] == "D-1"
    assert row["الباركود"] == "3348901250197"
    assert row["id"] == 5


def test_norm_product_brand_string_and_gtin_fallback() -> None:
    row = salla_api._norm_product({"name": "x", "brand": "Lattafa", "gtin": "999999"})
    assert row["الماركة"] == "Lattafa"
    assert row["الباركود"] == "999999"


def test_norm_product_missing_name_is_none() -> None:
    assert salla_api._norm_product({"sku": "x"}) is None
    assert salla_api._norm_product("not a dict") is None


# ════════════════════════════════════════════════════════════════════
#  السحب + الترقيم
# ════════════════════════════════════════════════════════════════════
def test_fetch_no_token_returns_empty(monkeypatch) -> None:
    monkeypatch.delenv("SALLA_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("SALLA_API_TOKEN", raising=False)
    assert salla_api.fetch_store_products(_get=lambda *a, **k: _Resp({})) == []


def test_fetch_paginates_until_last_page(monkeypatch) -> None:
    monkeypatch.setenv("SALLA_ACCESS_TOKEN", "tkn")
    pages = {
        1: _Resp({"data": [{"name": "A"}, {"name": "B"}],
                  "pagination": {"currentPage": 1, "totalPages": 2}}),
        2: _Resp({"data": [{"name": "C"}],
                  "pagination": {"currentPage": 2, "totalPages": 2}}),
    }
    rows = salla_api.fetch_store_products(_get=_two_page_get(pages))
    assert [r["أسم المنتج"] for r in rows] == ["A", "B", "C"]


def test_fetch_stops_on_empty_data(monkeypatch) -> None:
    monkeypatch.setenv("SALLA_ACCESS_TOKEN", "tkn")
    pages = {1: _Resp({"data": [{"name": "A"}],
                       "pagination": {"currentPage": 1, "totalPages": 9}}),
             2: _Resp({"data": []})}
    rows = salla_api.fetch_store_products(_get=_two_page_get(pages))
    assert len(rows) == 1


def test_fetch_non_200_breaks(monkeypatch) -> None:
    monkeypatch.setenv("SALLA_ACCESS_TOKEN", "tkn")
    rows = salla_api.fetch_store_products(_get=lambda *a, **k: _Resp({}, status=401))
    assert rows == []


def test_store_catalog_dataframe(monkeypatch) -> None:
    monkeypatch.setenv("SALLA_ACCESS_TOKEN", "tkn")
    pages = {1: _Resp({"data": [{"name": "ديور سوفاج 100مل", "brand": {"name": "Dior"}}],
                       "pagination": {"currentPage": 1, "totalPages": 1}})}
    df = salla_api.store_catalog_dataframe(_get=_two_page_get(pages))
    assert df is not None
    assert list(df["أسم المنتج"]) == ["ديور سوفاج 100مل"]
    assert "الماركة" in df.columns


def test_store_catalog_dataframe_empty_is_none(monkeypatch) -> None:
    monkeypatch.setenv("SALLA_ACCESS_TOKEN", "tkn")
    assert salla_api.store_catalog_dataframe(_get=lambda *a, **k: _Resp({"data": []})) is None


# ════════════════════════════════════════════════════════════════════
#  update_product — تعديل موجّه (PUT) لمنتج قائم
# ════════════════════════════════════════════════════════════════════
def _capturing_put(store):
    def _put(url, **kw):
        store["url"] = url
        store["json"] = kw.get("json")
        return _Resp({"data": {"id": 7, "updated": True}})
    return _put


def test_update_product_sends_only_given_fields(monkeypatch) -> None:
    monkeypatch.setenv("SALLA_ACCESS_TOKEN", "tkn")
    cap = {}
    out = salla_api.update_product(
        7, _put=_capturing_put(cap),
        brand_id=12, metadata_title="عنوان", metadata_description="وصف",
    )
    assert out == {"id": 7, "updated": True}
    assert cap["url"].endswith("/products/7")
    assert cap["json"] == {"brand_id": 12, "metadata_title": "عنوان", "metadata_description": "وصف"}


def test_update_product_drops_empty_fields(monkeypatch) -> None:
    """التعديل الموجّه يُسقط الفارغ كي لا يمحو بيانات قائمة."""
    monkeypatch.setenv("SALLA_ACCESS_TOKEN", "tkn")
    cap = {}
    salla_api.update_product(7, _put=_capturing_put(cap), brand_id=12, metadata_title="", category_id=None)
    assert cap["json"] == {"brand_id": 12}          # الفارغ مُسقَط


def test_update_product_all_empty_is_noop(monkeypatch) -> None:
    monkeypatch.setenv("SALLA_ACCESS_TOKEN", "tkn")
    called = {"n": 0}
    def _put(*a, **k):
        called["n"] += 1
        return _Resp({})
    assert salla_api.update_product(7, _put=_put, metadata_title="", brand_id=None) is None
    assert called["n"] == 0                          # لا نداء شبكة أصلاً


def test_update_product_no_token(monkeypatch) -> None:
    monkeypatch.delenv("SALLA_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("SALLA_API_TOKEN", raising=False)
    assert salla_api.update_product(7, brand_id=12, _put=lambda *a, **k: _Resp({})) is None
