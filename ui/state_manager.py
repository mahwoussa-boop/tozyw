"""ui/state_manager.py — مدير حالة موحّد ومُنمَّط (بديل st.session_state الفوضوي).

يغلّف ``st.session_state`` خلف ``AppState`` مُنمّط + ``StateStore`` قابل للحقن،
فتُختبر منطق الحالة بقاموس عادي دون تشغيل Streamlit.

#PRESERVED_LOGIC: المفاتيح الثابتة للحذف الناعم بصيغة ``softdel_{اسم}``
(app.py soft-delete) — تبقى مستقرّة لإتاحة التراجع.
"""
from __future__ import annotations

import io
import json
import os
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol

import pandas as pd

from conf.constants import DATA_DIR

_STATE_KEY = "_app_state_v2"
_SNAPSHOT_PATH = DATA_DIR / "ui_session.json"


def _serialize_snapshot(snapshot: dict) -> dict:
    """Convert snapshot to JSON-serializable dict."""
    result = {}
    # force_ascii=False: افتراضي باندا يحوّل كل حرف عربي إلى ‎\uXXXX (تضخيم ~3×
    # لبيانات عربية الأغلب — قياس 2026-07-09: كتالوجنا 187MB⇒84MB بدورة مطابقة).
    for key, value in snapshot.items():
        if isinstance(value, pd.DataFrame):
            result[key] = {"__type__": "DataFrame", "data": value.to_json(orient="split", force_ascii=False)}
        elif isinstance(value, dict):
            result[key] = {}
            for k, v in value.items():
                if isinstance(v, pd.DataFrame):
                    result[key][k] = {"__type__": "DataFrame", "data": v.to_json(orient="split", force_ascii=False)}
                else:
                    result[key][k] = v
        elif isinstance(value, set):
            result[key] = {"__type__": "set", "data": list(value)}
        elif hasattr(value, "model_dump"):
            result[key] = {"__type__": "pydantic", "class": value.__class__.__name__, "data": value.model_dump(mode="json")}
        else:
            result[key] = value
    return result


def _deserialize_snapshot(data: dict) -> dict:
    """Convert JSON-serialized dict back to original types."""
    result = {}
    for key, value in data.items():
        if isinstance(value, dict):
            type_tag = value.get("__type__")
            if type_tag == "DataFrame":
                result[key] = pd.read_json(io.StringIO(value["data"]), orient="split")
            elif type_tag == "set":
                result[key] = set(value["data"])
            elif type_tag == "pydantic":
                class_name = value["class"]
                raw_data = value["data"]
                if class_name == "AnalysisResult":
                    from core.models import AnalysisResult
                    result[key] = AnalysisResult.model_validate(raw_data)
                else:
                    result[key] = raw_data
            else:
                result[key] = {}
                for k, v in value.items():
                    if isinstance(v, dict) and v.get("__type__") == "DataFrame":
                        result[key][k] = pd.read_json(io.StringIO(v["data"]), orient="split")
                    else:
                        result[key][k] = v
        elif isinstance(value, list):
            result[key] = list(value)
        else:
            result[key] = value
    return result

# رموز روابط غير صالحة: لا تُعدّ «رابط منتج مُعالَج». str(NaN)=="nan" لرابط مفقود،
# ولو دخلت المجموعة لطابقت كل صفّ بلا رابط فأخفت كل المفقودات.
_JUNK_LINK_TOKENS = frozenset({"", "nan", "none", "null", "na", "0", "-"})


def row_image_url(row: Any) -> str:
    """أول رابط صورة صالح من صفّ منتج (نفس مفاتيح الإرسال:
    ``صورة_المنافس`` / ``صورة المنتج`` / ``image_url``). خالص — يعيد "" إن غاب.

    يُمرَّر إلى ``log_action(image=...)`` كي تعرض بطاقة «تمت المعالجة» صورة المنتج.
    """
    get = getattr(row, "get", None)
    if not callable(get):
        return ""
    for k in ("صورة_المنافس", "صورة المنتج", "image_url"):
        v = get(k)
        if v is None:
            continue
        s = str(v).strip()
        if s and s.lower() not in ("nan", "none"):
            return s
    return ""


def stable_key(product_name: str) -> str:
    """مفتاح حذف ناعم مستقرّ لمنتج. #PRESERVED_LOGIC softdel_{product_name}."""
    return f"softdel_{str(product_name).strip()}"


class StateStore(Protocol):
    """واجهة مخزن حالة (get/set/contains)."""

    def get(self, key: str, default: Any = None) -> Any: ...
    def set(self, key: str, value: Any) -> None: ...


class DictStore:
    """مخزن قاموسي للاختبار (بلا Streamlit)."""

    def __init__(self, data: Optional[dict[str, Any]] = None) -> None:
        self._data: dict[str, Any] = data if data is not None else {}

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value


class StreamlitStore:
    """مخزن يغلّف ``st.session_state`` (استيراد كسول)."""

    def __init__(self) -> None:
        import streamlit as st

        self._ss = st.session_state

    def get(self, key: str, default: Any = None) -> Any:
        return self._ss.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._ss[key] = value


@dataclass
class AppState:
    """حالة التطبيق المُنمّطة. تُحمَّل/تُحفَظ عبر ``StateStore``."""

    our_catalog: Optional[pd.DataFrame] = None
    competitor_catalogs: dict[str, pd.DataFrame] = field(default_factory=dict)
    analysis_results: Optional[Any] = None
    job_id: Optional[str] = None
    is_analysis_running: bool = False
    hidden_products: set[str] = field(default_factory=set)
    processed_price_skus: set[str] = field(default_factory=set)
    processed_missing_urls: set[str] = field(default_factory=set)
    # سجلّ شفّاف لكل إجراء منفّذ (لعرض «تمت المعالجة» مع تفصيل التعديل).
    processed_log: list[dict] = field(default_factory=list)
    current_page: str = "dashboard"
    # نتائج التحليل الجاهزة للعرض (يملؤها الموجّه بعد run_analysis).
    sections: dict[str, Any] = field(default_factory=dict)
    missing_df: Optional[pd.DataFrame] = None

    # ── الحذف الناعم (مفاتيح مستقرّة) ──
    def hide(self, product_name: str) -> None:
        self.hidden_products.add(stable_key(product_name))

    def unhide(self, product_name: str) -> None:
        self.hidden_products.discard(stable_key(product_name))

    def is_hidden(self, product_name: str) -> bool:
        return stable_key(product_name) in self.hidden_products

    # ── تتبّع المعالجة ──
    def mark_price_processed(self, sku: str) -> None:
        self.processed_price_skus.add(str(sku).strip())

    def mark_missing_processed(self, url: str) -> None:
        # حماية: لا تُخزّن روابط فارغة/غير صالحة ("nan"/"none"/"") — وإلا تطابق
        # active_missing كلَّ صف بلا رابط (str(NaN)=="nan") فتختفي كل المفقودات.
        u = str(url).strip()
        if u.lower() in _JUNK_LINK_TOKENS:
            return
        self.processed_missing_urls.add(u)

    def is_price_processed(self, sku: str) -> bool:
        return str(sku).strip() in self.processed_price_skus

    # ── سجلّ الإجراءات (لصفحة «تمت المعالجة» مع تفصيل التعديل) ──
    def log_action(
        self, *, key: str, name: str, action: str, detail: str = "", kind: str = "",
        row_data: dict | None = None, image: str = "",
    ) -> None:
        """يسجّل إجراءً منفّذاً على منتج (أحدث أولاً، بلا تكرار لنفس المفتاح+الإجراء).

        ``kind`` ∈ {price, missing, hidden} يحدّد كيفية التراجع. لا انهيار على قيمة فارغة.
        ``row_data`` بيانات بصرية اختيارية: {image, price, brand, section, comp_name, comp_price}.
        ``image`` رابط صورة المنتج — يُخزَّن في ``row_data["image"]`` لتعرضه بطاقة
        «تمت المعالجة»؛ إن غاب تبقى الأيقونة الافتراضية (لا كسر).
        """
        from datetime import datetime

        normalized_key = str(key).strip()
        self.processed_log = [
            entry for entry in self.processed_log
            if not (entry.get("key") == normalized_key and entry.get("action") == action)
        ]
        entry: dict = {
            "key": normalized_key, "name": str(name).strip(), "action": str(action),
            "detail": str(detail), "kind": str(kind),
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
        rd = dict(row_data) if isinstance(row_data, dict) else {}
        if image and not rd.get("image"):
            rd["image"] = str(image)
        if rd:
            entry["row_data"] = rd
        self.processed_log.insert(0, entry)

    def remove_log(self, key: str) -> None:
        """يحذف كل سجلّات مفتاح (يُستخدم عند التراجع)."""
        normalized_key = str(key).strip()
        self.processed_log = [
            entry for entry in self.processed_log if entry.get("key") != normalized_key
        ]

    # ── الحفظ الدائم على القرص (يَنجو من إعادة التشغيل) ──
    def persist_results(self) -> bool:
        """يحفظ نتائج التحليل الثقيلة على القرص: كتالوج + أقسام + مفقودات + نتيجة.

        كتابة ذرّية (ملف مؤقت ثم استبدال). يُستدعى مرة بعد كل تحليل ناجح فقط
        (لا في كل تفاعل) كي لا يُبطئ الواجهة. يُرجع True عند نجاح الكتابة.
        """
        if not self.sections:
            return False
        # تخسيس اللقطة: عمودا الوصف («الوصف» ~95MB، «وصف صفحة المنتج» ~73MB —
        # grep 2026-07-09: صفر قرّاء في المستودع) يُسقَطان من النسخة المُسلسَلة فقط —
        # drop يعيد نسخة والكتالوج الحي لا يُمَس، وإعادة رفع الكتالوج تعيدهما.
        oc = self.our_catalog
        _slim = [c for c in ("الوصف", "وصف صفحة المنتج")
                 if c in getattr(oc, "columns", ())]
        if oc is not None and _slim:
            oc = oc.drop(columns=_slim)
        snapshot = {
            "our_catalog": oc,
            "sections": self.sections,
            "missing_df": self.missing_df,
            "analysis_results": self.analysis_results,
            "processed_price_skus": self.processed_price_skus,
            "processed_missing_urls": self.processed_missing_urls,
            "hidden_products": self.hidden_products,
            "processed_log": self.processed_log,
        }
        tmp = f"{_SNAPSHOT_PATH}.tmp"
        try:
            os.makedirs(os.path.dirname(_SNAPSHOT_PATH), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(_serialize_snapshot(snapshot), handle, ensure_ascii=False)
            os.replace(tmp, _SNAPSHOT_PATH)
            return True
        except Exception:
            import logging
            logging.getLogger("state_manager").exception("persist_results فشل حفظ اللقطة")
            return False

    def restore_results(self) -> bool:
        """يستعيد آخر نتائج محفوظة من القرص إن خلت الجلسة منها. يُرجع True عند الاستعادة."""
        if self.sections or not os.path.exists(_SNAPSHOT_PATH):
            return False
        try:
            with open(_SNAPSHOT_PATH, "r", encoding="utf-8") as handle:
                snap = _deserialize_snapshot(json.load(handle))
        except Exception:
            return False
        if not isinstance(snap, dict) or not snap.get("sections"):
            return False
        self.our_catalog = snap.get("our_catalog")
        self.sections = snap.get("sections") or {}
        self.missing_df = snap.get("missing_df")
        self.analysis_results = snap.get("analysis_results")
        self.processed_price_skus = set(snap.get("processed_price_skus") or set())
        self.processed_missing_urls = {
            str(u).strip() for u in (snap.get("processed_missing_urls") or set())
            if str(u).strip().lower() not in _JUNK_LINK_TOKENS
        }
        self.hidden_products = set(snap.get("hidden_products") or set())
        self.processed_log = list(snap.get("processed_log") or [])
        self._reconcile_section_counts()
        return True

    def _reconcile_section_counts(self) -> None:
        """يُصلح عدّاد لوحة التحكم إن تجمّد عن الأقسام الحيّة (لقطة قديمة).

        لقطة أُنتِجت قبل مزامنة العدّاد قد تحمل ``section_counts`` قديماً لا يطابق
        ``sections`` (مثال: زر إنقاذ قديم نقل صفوفاً ولم يحدّث العدّاد). نُعيد بناء
        عدّاد الأقسام الخمسة من الطول الحيّ ونُبقي ``missing`` كما هو. محروس.
        """
        ar = self.analysis_results
        secs = self.sections
        if ar is None or not hasattr(ar, "section_counts") or not isinstance(secs, dict):
            return
        try:
            from core.enums import SectionType
            for key in ("price_raise", "price_lower", "approved", "review", "excluded"):
                df = secs.get(key)
                if df is not None:
                    ar.section_counts[SectionType(key)] = len(df)
        except Exception:  # noqa: BLE001 — العدّاد تجميلي؛ فشله لا يمنع الاستعادة
            pass

    def save(self, store: StateStore) -> None:
        """يحفظ الحالة في المخزن (مفتاح واحد يحمل الكائن)."""
        store.set(_STATE_KEY, self)

    @classmethod
    def load(cls, store: StateStore) -> "AppState":
        """يحمّل الحالة أو ينشئ جديدة مع تطبيع الأنواع."""
        existing = store.get(_STATE_KEY)
        if isinstance(existing, cls):
            existing._normalize()
            return existing
        state = cls()
        state.save(store)
        return state

    def _normalize(self) -> None:
        """يضمن أنواع المجموعات (حماية من حالة قديمة تالفة)."""
        self.hidden_products = set(self.hidden_products or set())
        self.processed_price_skus = set(self.processed_price_skus or set())
        # تنظيف الروابط الملوّثة من حالة قديمة ("nan"/""/...) — تُخفي كل المفقودات.
        self.processed_missing_urls = {
            str(u).strip() for u in (self.processed_missing_urls or set())
            if str(u).strip().lower() not in _JUNK_LINK_TOKENS
        }
        self.processed_log = list(self.processed_log or [])
