"""tests/test_seo_meta.py — توليد عنوان/وصف SEO ضمن حدود سلة.

يضمن: الحقلان ممتلئان دائماً، ضمن ≤60/≤160، يحترمان حقول الـAI إن وُجدت،
ولا يكرّران الماركة المذكورة أصلاً في الاسم.
"""
from utils.seo_meta import (
    DESC_MAX,
    TITLE_MAX,
    build_seo_description,
    build_seo_title,
    seo_fields,
)


def test_title_within_limit_and_has_store() -> None:
    t = build_seo_title("ديور سوفاج او دو بارفيوم 100مل", "Dior")
    assert len(t) <= TITLE_MAX
    assert "مهووس" in t


def test_title_long_name_clamped_no_word_cut() -> None:
    long_name = "عطر فاخر بمكونات نادرة " * 6
    t = build_seo_title(long_name, "Brand")
    assert len(t) <= TITLE_MAX
    assert not t.endswith(" ")


def test_brand_not_duplicated_when_in_name() -> None:
    t = build_seo_title("Dior Sauvage EDP 100ml", "Dior")
    assert t.lower().count("dior") == 1


def test_brand_appended_when_absent() -> None:
    t = build_seo_title("سوفاج 100مل", "Dior")
    assert "Dior" in t


def test_description_within_limit() -> None:
    d = build_seo_description("ديور سوفاج", "Dior", "عطري خشبي")
    assert len(d) <= DESC_MAX
    assert "مهووس" in d


def test_description_very_long_name_clamped() -> None:
    d = build_seo_description("منتج " * 80, "ماركة", "عائلة")
    assert len(d) <= DESC_MAX


def test_seo_fields_keys_present_and_nonempty() -> None:
    out = seo_fields({"أسم المنتج": "لطافة اخلاص 100مل", "الماركة": "Lattafa"})
    assert set(out) == {"عنوان السيو", "وصف السيو"}
    assert out["عنوان السيو"] and out["وصف السيو"]
    assert len(out["عنوان السيو"]) <= TITLE_MAX
    assert len(out["وصف السيو"]) <= DESC_MAX


def test_seo_fields_honors_ai_values() -> None:
    out = seo_fields({
        "name": "x", "seo_title": "عنوان من الذكاء الصناعي",
        "seo_description": "وصف من الذكاء الصناعي يشجّع النقر.",
    })
    assert out["عنوان السيو"] == "عنوان من الذكاء الصناعي"
    assert out["وصف السيو"] == "وصف من الذكاء الصناعي يشجّع النقر."


def test_seo_fields_clamps_overlong_ai_values() -> None:
    out = seo_fields({
        "name": "x",
        "seo_title": "ع" * 120,
        "seo_description": "و" * 300,
    })
    assert len(out["عنوان السيو"]) <= TITLE_MAX
    assert len(out["وصف السيو"]) <= DESC_MAX


def test_seo_fields_explicit_overrides() -> None:
    out = seo_fields({"أسم المنتج": "اسم مهمل"}, name="سوفاج 100مل", brand="Dior")
    assert "Dior" in out["عنوان السيو"]
