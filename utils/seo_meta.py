"""utils/seo_meta.py — توليد بيانات SEO للمنتج (عنوان/وصف) لحمولة سلة.

نمط مطابق للوصف الذهبي: **يستخدم حقول الذكاء الصناعي إن وُجدت** (``seo_title`` /
``seo_description`` من ``ai_engine.enhance_competitor_product_for_salla``)، وإلا
يولّد بديلاً حتمياً دائماً صالحاً ضمن حدود سلة:
  • ``metadata_title``       ≤ 60 حرفاً  → مفتاح الحمولة «عنوان السيو»
  • ``metadata_description`` ≤ 160 حرفاً → مفتاح الحمولة «وصف السيو»

خالص بلا أي نداء شبكة/AI — قابل للاختبار، ويضمن امتلاء الحقلين دائماً.
"""
from __future__ import annotations

from typing import Dict, Optional

TITLE_MAX = 60
DESC_MAX = 160

_STORE = "مهووس"

# مفاتيح القراءة (عربي/إنجليزي/مخرجات الكاشط).
_NAME_KEYS = ("name", "أسم المنتج", "اسم المنتج", "المنتج", "منتج_المنافس",
              "cleaned_title", "product_name", "title")
_BRAND_KEYS = ("الماركة", "brand", "brand_name", "الماركة_الرسمية")
_FAMILY_KEYS = ("العائلة_العطرية", "fragrance_family", "family")


def _val(d: Dict, keys) -> str:
    for k in keys:
        v = d.get(k)
        if v is not None and str(v).strip().lower() not in ("", "nan", "none", "غير متوفر"):
            return str(v).strip()
    return ""


def _clamp(text: str, limit: int) -> str:
    """يقصّ النص إلى ``limit`` عند حدّ كلمة (دون قطع كلمة) مع تنظيف الذيل."""
    t = " ".join(str(text or "").split())
    if len(t) <= limit:
        return t
    cut = t[:limit]
    if " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(" -|،,.").strip()


def _brand_in_name(name: str, brand: str) -> bool:
    """هل الماركة مذكورة أصلاً في الاسم؟ (تطبيع خفيف لتفادي التكرار)."""
    if not brand:
        return True
    n, b = name.lower(), brand.lower()
    return b in n or any(part in n for part in b.split() if len(part) >= 3)


def build_seo_title(name: str, brand: str = "") -> str:
    """عنوان SEO ≤ 60 حرفاً: اسم المنتج (+ الماركة إن غابت) + «| مهووس» إن اتّسع."""
    name = " ".join(str(name or "").split())
    if not name:
        name = brand or _STORE
    base = name if _brand_in_name(name, brand) else f"{name} {brand}".strip()
    base = _clamp(base, TITLE_MAX)
    suffix = f" | {_STORE}"
    if len(base) + len(suffix) <= TITLE_MAX:
        base += suffix
    return base


def build_seo_description(name: str, brand: str = "", family: str = "") -> str:
    """وصف SEO ≤ 160 حرفاً: تشجيع نقر + أصالة + فئة + شحن سريع."""
    name = " ".join(str(name or "").split()) or "المنتج"
    brand_part = f" من {brand}" if brand and not _brand_in_name(name, brand) else ""
    family_part = f" — {family}" if family else ""
    tail = " ضمان الأصالة وشحن سريع داخل السعودية."
    head = f"اشترِ {name} الأصلي{brand_part} في متجر {_STORE}{family_part}."
    # إن تجاوز الإجمالي الحدّ، قلّص الرأس واحتفظ بالذيل إن أمكن.
    if len(head) + len(tail) <= DESC_MAX:
        return head + tail
    if len(head) <= DESC_MAX:
        room = DESC_MAX - len(head)
        return head + (tail if len(tail) <= room else "")
    return _clamp(head, DESC_MAX)


def seo_fields(
    product: Dict,
    *,
    name: Optional[str] = None,
    brand: Optional[str] = None,
) -> Dict[str, str]:
    """يبني مفاتيح الحمولة «عنوان السيو»/«وصف السيو».

    يُفضّل ``seo_title``/``seo_description`` المُولَّدين بالـAI إن كانا حاضرين
    (مع قصّهما للحدود)، وإلا يولّد بديلاً حتمياً. ``name``/``brand`` يتجاوزان
    الاستنتاج من القاموس (لتطابق الماركة المُرسَلة في الحمولة).
    """
    nm = name if name is not None else _val(product, _NAME_KEYS)
    br = brand if brand is not None else _val(product, _BRAND_KEYS)
    fam = _val(product, _FAMILY_KEYS)

    ai_title = str(product.get("seo_title", "") or "").strip()
    ai_desc = str(product.get("seo_description", "") or "").strip()

    title = _clamp(ai_title, TITLE_MAX) if ai_title else build_seo_title(nm, br)
    desc = _clamp(ai_desc, DESC_MAX) if ai_desc else build_seo_description(nm, br, fam)
    return {"عنوان السيو": title, "وصف السيو": desc}
