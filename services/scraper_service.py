"""services/scraper_service.py — إدارة روابط المنافسين + الكشط.

يدير ملف `competitors_list_v30.json` (سرد/إضافة عبر رابط محلي/حذف) ويلتفّ على
`engines.mahally_scraper.MahallyScraper` للكشط والتحقّق (لا يُعاد كتابة المحرّك).

الجزء النقي (استخراج المعرّف + إدارة JSON) قابل للاختبار دون شبكة؛ النداءات
الشبكية (تحقّق/كشط) مفصولة في دوال تستورد المحرّك كسولاً.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from conf.constants import COMPETITORS_FILE, COMPETITOR_DB_PATH, PROJECT_ROOT
from core.exceptions import PricingError, RepositoryError
from utils.data_paths import get_data_dir

_STORE_ID_RE = re.compile(r"/stores/(\d+)")
_SCRAPE_LOCK_TTL = 3 * 3600  # ثوانٍ — قفل أقدم من ذلك يُعدّ يتيماً فيُكسَر


@dataclass(frozen=True)
class Competitor:
    """متجر منافس مُعرَّف محلياً."""

    name: str
    store_url: str
    mahally_store_id: int
    sitemap_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name, "store_url": self.store_url,
            "sitemap_url": self.sitemap_url,
            "mahally_store_id": self.mahally_store_id,
        }


def extract_store_id(url: str) -> Optional[int]:
    """يستخرج معرّف متجر محلي من رابط `mahally.com/stores/ID`. خالص."""
    match = _STORE_ID_RE.search(url or "")
    return int(match.group(1)) if match else None


class ScraperService:
    """خدمة كشط المنافسين وإدارة روابطهم."""

    def __init__(
        self,
        links_file: Path = COMPETITORS_FILE,
        competitor_db: Path = COMPETITOR_DB_PATH,
    ) -> None:
        self._file = Path(links_file)
        self._db = str(competitor_db)

    def _load_raw(self) -> list[dict[str, Any]]:
        if not self._file.exists():
            return []
        try:
            with open(self._file, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, list) else []
        except Exception as exc:
            raise RepositoryError("تعذّرت قراءة ملف المنافسين", error=str(exc)) from exc

    def _save_raw(self, data: list[dict[str, Any]]) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._file.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        tmp.replace(self._file)

    def list_competitors(self) -> list[Competitor]:
        """يسرد المتاجر المُعرَّفة."""
        out: list[Competitor] = []
        for entry in self._load_raw():
            sid = entry.get("mahally_store_id")
            if sid:
                out.append(Competitor(
                    name=entry.get("name", f"store_{sid}"),
                    store_url=entry.get("store_url", ""),
                    mahally_store_id=int(sid),
                    sitemap_url=entry.get("sitemap_url", ""),
                ))
        return out

    def list_unlinked(self) -> list[dict[str, Any]]:
        """منافسون مُعرَّفون **بلا** ``mahally_store_id`` (يحتاجون رابط mahally للكشط).

        يُعيد ``[{"name", "store_url"}]`` كي تُظهرهم الواجهة بلون مميّز وتنبّه أنهم
        يحتاجون كشطاً يدوياً. خالص (قراءة JSON فقط).
        """
        return [
            {"name": e.get("name", ""), "store_url": e.get("store_url", "")}
            for e in self._load_raw()
            if not e.get("mahally_store_id")
        ]

    def add_competitor(self, name: str, url: str) -> Competitor:
        """يضيف متجراً (يستخرج المعرّف من الرابط، يمنع التكرار، يحفظ)."""
        store_id = extract_store_id(url)
        if not store_id:
            raise PricingError("رابط غير صالح — استخدم mahally.com/stores/ID")
        if not (name or "").strip():
            raise PricingError("اسم المتجر مطلوب")
        data = self._load_raw()
        if any(e.get("mahally_store_id") == store_id for e in data):
            raise PricingError(f"المتجر موجود مسبقاً (#{store_id})")
        competitor = Competitor(name.strip(), url.strip(), store_id)
        data.append(competitor.to_dict())
        self._save_raw(data)
        return competitor

    def remove_competitor(self, store_id: int) -> bool:
        """يحذف متجراً بمعرّفه. يعيد True إن حُذف."""
        data = self._load_raw()
        kept = [e for e in data if e.get("mahally_store_id") != store_id]
        if len(kept) == len(data):
            return False
        self._save_raw(kept)
        return True

    def _scraper(self) -> Any:
        """يحمّل MahallyScraper كسولاً (استيراد من جذر المشروع)."""
        if str(PROJECT_ROOT) not in sys.path:
            sys.path.insert(0, str(PROJECT_ROOT))
        try:
            from engines.mahally_scraper import MahallyScraper  # type: ignore

            return MahallyScraper(db_path=self._db)
        except Exception as exc:  # pragma: no cover - يحتاج المحرّك
            raise RepositoryError("تعذّر تحميل محرّك محلي", error=str(exc)) from exc

    def validate_store(self, store_id: int) -> dict[str, Any]:
        """يتحقّق من متجر عبر MahallyScraper.get_store_info (شبكي)."""
        return self._scraper().get_store_info(store_id)

    def scrape_and_save(self, store_id: int, name: str) -> int:
        """يكشط متجراً ويحفظه في قاعدة المنافسين (شبكي). يعيد عدد المنتجات."""
        scraper = self._scraper()
        products = scraper.scrape_store(store_id, name)
        if not products:
            return 0
        return scraper.save_to_db(products, name)

    def scraped_stats(self) -> dict[str, dict[str, Any]]:
        """عدد المنتجات وآخر تحديث لكل متجر من قاعدة المنافسين.

        آمن تماماً: قاعدة غائبة/جدول مفقود ⇒ ``{}``. استعلام تجميعي واحد خفيف
        (``GROUP BY competitor``) — لا يثقل الصفحة.
        """
        import sqlite3

        if not Path(self._db).exists():
            return {}
        try:
            con = sqlite3.connect(self._db)
            try:
                rows = con.execute(
                    "SELECT competitor, COUNT(*), MAX(updated_at) "
                    "FROM competitor_products_store GROUP BY competitor"
                ).fetchall()
            finally:
                con.close()
        except Exception:
            return {}
        return {
            str(name): {"count": int(cnt), "last": str(last or "")}
            for name, cnt, last in rows
        }

    def _ensure_schema(self) -> None:
        """يضمن عمود ``availability`` وجدول ``scrape_runs`` (ترقية idempotent).

        يجعل ميزتَي «جديد/نفذت» تعملان فوراً دون انتظار كشطة جديدة. additive
        وآمن تماماً (يطابق نمط الترقية في ``MahallyScraper.save_to_db``).
        """
        if getattr(self, "_schema_ok", False) or not Path(self._db).exists():
            return
        import sqlite3

        try:
            con = sqlite3.connect(self._db)
            try:
                cols = [
                    r[1] for r in con.execute(
                        "PRAGMA table_info(competitor_products_store)"
                    )
                ]
                if cols and "availability" not in cols:
                    con.execute(
                        "ALTER TABLE competitor_products_store "
                        "ADD COLUMN availability INTEGER DEFAULT 1"
                    )
                con.execute(
                    "CREATE TABLE IF NOT EXISTS scrape_runs ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, competitor TEXT NOT NULL, "
                    "run_at TEXT NOT NULL, total_seen INTEGER DEFAULT 0, "
                    "new_count INTEGER DEFAULT 0, oos_count INTEGER DEFAULT 0)"
                )
                con.commit()
            finally:
                con.close()
            self._schema_ok = True
        except Exception as exc:
            logging.getLogger("scraper_service").warning(
                "تعذّر تهيئة مخطط قاعدة الكشط: %s", exc,
            )

    def _query(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        """تنفيذ استعلام قراءة آمن على قاعدة المنافسين ⇒ قائمة قواميس.

        آمن تماماً: قاعدة/جدول مفقود أو أي خطأ ⇒ ``[]`` (لا يكسر الصفحة).
        """
        import sqlite3

        self._ensure_schema()
        if not Path(self._db).exists():
            return []
        try:
            con = sqlite3.connect(self._db)
            con.row_factory = sqlite3.Row
            try:
                rows = con.execute(sql, params).fetchall()
            finally:
                con.close()
        except Exception:
            return []
        return [dict(r) for r in rows]

    def competitor_names(self) -> list[str]:
        """أسماء المتاجر الموجودة في مخزن الكشط (لفلتر الصفحات)."""
        rows = self._query(
            "SELECT DISTINCT competitor FROM competitor_products_store "
            "ORDER BY competitor"
        )
        return [str(r["competitor"]) for r in rows if r.get("competitor")]

    def new_products(
        self, competitor: Optional[str] = None,
        since_days: Optional[int] = None, limit: int = 500,
    ) -> list[dict[str, Any]]:
        """منتجات المنافسين الجديدة (لم تكن في كشطة سابقة).

        الوضع الافتراضي (``since_days=None``): الجديد منذ **آخر كشطة** لكل متجر
        (عبر ``scrape_runs``). إن لم يُسجَّل أي كشط بعد ⇒ يرجع لفترة 7 أيام كمعاينة.
        ``since_days``: يتجاوز ذلك بفترة زمنية صريحة (3/7/14/30 يوم).
        """
        where = ["price > 0", "availability != 0"]
        params: list[Any] = []
        if competitor:
            where.append("competitor = ?")
            params.append(competitor)

        if since_days is not None:
            where.append("first_seen_at >= datetime('now','localtime',?)")
            params.append(f"-{int(since_days)} days")
        else:
            has_runs = self._query("SELECT 1 FROM scrape_runs LIMIT 1")
            if has_runs:
                # الجديد = ظهر أول مرة في آخر كشطة لمتجره.
                where.append(
                    "first_seen_at >= (SELECT MAX(run_at) FROM scrape_runs sr "
                    "WHERE sr.competitor = competitor_products_store.competitor)"
                )
            else:  # لا سجلّ كشطات بعد — معاينة آخر 7 أيام
                where.append("first_seen_at >= datetime('now','localtime','-7 days')")

        sql = (
            "SELECT competitor, product_name, price, image_url, product_url, "
            "brand, first_seen_at FROM competitor_products_store "
            f"WHERE {' AND '.join(where)} ORDER BY first_seen_at DESC LIMIT ?"
        )
        params.append(int(limit))
        return self._query(sql, tuple(params))

    def out_of_stock(
        self, competitor: Optional[str] = None, limit: int = 500,
    ) -> list[dict[str, Any]]:
        """منتجات المنافسين التي نفذت (سُحبت أو علّمها المتجر غير متوفرة)."""
        where = ["availability = 0"]
        params: list[Any] = []
        if competitor:
            where.append("competitor = ?")
            params.append(competitor)
        sql = (
            "SELECT competitor, product_name, price, image_url, product_url, "
            "brand, first_seen_at, updated_at FROM competitor_products_store "
            f"WHERE {' AND '.join(where)} ORDER BY updated_at DESC LIMIT ?"
        )
        params.append(int(limit))
        return self._query(sql, tuple(params))

    def out_of_stock_count(self, competitor: Optional[str] = None) -> int:
        """عدد منتجات المنافسين النافذة (COUNT مباشر — بلا سقف ولا materialize).

        نفس شرط WHERE في ``out_of_stock`` بالضبط، لكن يُرجع العدد الحقيقي (لا يُقتطع
        عند 10000) ويُسقط جلب/بناء آلاف القواميس لمجرّد العدّ في شريط العدّادات.
        """
        where = ["availability = 0"]
        params: list[Any] = []
        if competitor:
            where.append("competitor = ?")
            params.append(competitor)
        rows = self._query(
            "SELECT COUNT(*) AS n FROM competitor_products_store "
            f"WHERE {' AND '.join(where)}",
            tuple(params),
        )
        return int(rows[0]["n"]) if rows else 0

    def last_scrape_run(self, competitor: str) -> dict[str, Any]:
        """آخر كشطة لمتجر من ``scrape_runs`` (جديد/نفذ/إجمالي). ``{}`` إن لا سجلّ.

        يُستخدم لإظهار «X جديد · Y محدّث · Z نفذت» بعد كل كشطة. آمن تماماً.
        """
        rows = self._query(
            "SELECT run_at, total_seen, new_count, oos_count FROM scrape_runs "
            "WHERE competitor=? ORDER BY id DESC LIMIT 1",
            (competitor,),
        )
        return rows[0] if rows else {}

    def scrape_all(self, progress_cb: Optional[Any] = None) -> dict[str, int]:
        """يكشط كل المتاجر المُعرَّفة (التي لها معرّف). شبكي.

        يعيد ``{اسم المتجر: عدد المنتجات}`` (``-1`` عند فشل متجر — لا يوقف البقية).
        ``progress_cb(index, total, name)`` اختياري للتقدّم الحيّ.
        """
        lock = os.path.join(get_data_dir(), ".scrape.lock")
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            age = time.time() - os.path.getmtime(lock)
            if age <= _SCRAPE_LOCK_TTL:
                raise PricingError(f"⏳ كشط آخر قيد التشغيل منذ {int(age // 60)} دقيقة — انتظر انتهاءه.")
            logging.getLogger("scraper_service").warning("كسر قفل كشط يتيم (عمر %.0f دقيقة): %s", age / 60, lock)
            os.remove(lock)
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, f"{os.getpid()},{time.time():.0f}".encode())
        os.close(fd)
        try:
            comps = [c for c in self.list_competitors() if c.mahally_store_id]
            results: dict[str, int] = {}
            for i, comp in enumerate(comps):
                if progress_cb is not None:
                    progress_cb(i, len(comps), comp.name)
                try:
                    results[comp.name] = self.scrape_and_save(
                        comp.mahally_store_id, comp.name,
                    )
                except Exception:
                    results[comp.name] = -1
            return results
        finally:
            try:
                os.remove(lock)
            except OSError:
                pass
