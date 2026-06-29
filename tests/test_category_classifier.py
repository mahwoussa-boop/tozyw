"""tests/test_category_classifier.py — تصنيف المنتج لشجرة متجر مهووس الحقيقية.

يثبت إصلاح الخلل: لم يعد كل منتج «عطور رجالية» — العناية/الجسم/المكياج تأخذ
تصنيفها الصحيح، والعطور تُصنَّف حسب النوع/الجنس.
"""
import pytest

from services.category_classifier import classify_category


# ── الاختبارات القاطعة: المنتجات التي ظهرت خاطئة عند المستخدم ──
def test_body_butter_is_body_moisturizer() -> None:
    assert classify_category("زبدة لترطيب الجسم باشن فروت من سوما - 350 مل") == "مرطبات الجسم"


def test_schwarzkopf_hot_oil_is_care_not_perfume() -> None:
    # لا يحوي الاسم «شعر»، لكن «علاج+زيت» + ماركة Schwarzkopf ⇒ عناية لا عطر
    name = "بوناويل علاج الزيت الساخن بالقمح من شوارزكوف 225مل"
    assert classify_category(name) == "العناية"                      # بالاسم وحده (علاج+زيت)
    assert classify_category(name, brand="Schwarzkopf") == "العناية"  # بإشارة الماركة


def test_care_brand_signal_overrides_perfume_default() -> None:
    # اسم غامض + ماركة عناية ⇒ عناية (لا عطور رجالية الافتراضية)
    assert classify_category("منتج بلا كلمات دالّة", brand="Pantene") == "العناية"


@pytest.mark.parametrize("name,expected", [
    # عناية وجسم ومكياج
    ("لوشن ترطيب الجسم بالشيا 250مل", "مرطبات الجسم"),
    ("بودرة الجسم المعطرة", "بودرة الجسم"),
    ("أحمر شفاه مات من ماك", "المكياج"),
    ("ماسكرا لتطويل الرموش", "المكياج"),
    ("شامبو للشعر بالكيراتين", "العناية"),          # عناية شعر ⇒ العناية
    ("بلسم مرطّب للشعر التالف", "العناية"),
    ("حمام كريم بزيت الأرغان", "العناية"),
    ("غسول وجه منظّف عميق", "العناية"),
    ("مقشر سكر للجسم", "العناية"),
    ("مست شعر برائحة منعشة", "عطور الشعر"),         # عطر شعر ⇒ عطور الشعر
    ("بخور فاخر كمبودي", "بخور فاخر"),
    ("شمعة معطرة برائحة الفانيلا", "شموع معطرة"),
    ("معطر جو للمنزل لافندر", "معطرات هواء"),
    ("بادي مست فيكتوريا سيكريت", "عطور الجسم"),
])
def test_non_perfume_categories(name, expected) -> None:
    assert classify_category(name) == expected


@pytest.mark.parametrize("name,gender,expected", [
    ("عطر سوفاج للرجال او دو بارفيوم 100مل", "", "عطور رجالية"),
    ("عطر نسائي جذّاب", "", "عطور نسائية"),
    ("عطر ديور", "نسائي", "عطور نسائية"),
    ("عطر نيش زيرجوف للرجال", "", "عطور النيش رجالية"),
    ("تستر عطر شانيل نسائي", "", "عطور التستر نسائية"),
    ("عطر أطفال لطيف", "", "عطور الأطفال"),
    ("بديل عطر فاخر رجالي", "", "بدائل العطور رجالية"),
    ("عطر فرموني للجنسين", "", "عطور فرمونية للجنسين"),
])
def test_perfume_categories(name, gender, expected) -> None:
    assert classify_category(name, gender) == expected


def test_unknown_perfume_defaults_to_a_real_category() -> None:
    # افتراضي يجب أن يكون تصنيفاً موجوداً في شجرة المتجر (قابلاً لمطابقة Make)
    assert classify_category("عطر غامض بلا إشارات") == "عطور رجالية"
