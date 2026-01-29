import csv
import json
from pathlib import Path
from collections import Counter, defaultdict

import scrapy


class ZaraEsSpider(scrapy.Spider):
    name = "zara_es"
    allowed_domains = ["zara.com"]
    handle_httpstatus_all = True

    custom_settings = {
        "FEEDS": {
            "out/products.jsonl": {"format": "jsonlines", "encoding": "utf8", "overwrite": True},
            "out/products.csv": {"format": "csv", "encoding": "utf8", "overwrite": True},
        },
        "JOBDIR": "out/jobdir_zara_es",

        "FEED_EXPORT_FIELDS": [
            "Original Full Price",
            "Current Price",
            "Discount / Sales Price",
            "Discount percentage",
            "SKUs available (colors for each reference)",
            "Currently in stock",
            "Description of SKU",
            "Retailer ID",
            "Retailer",
            "Brand",
            "Gender",
            "Picture",
            "Category ID",
            "Reference",
            "Color",
            "Source URL",
        ],

        "CONCURRENT_REQUESTS": 8,
        "CONCURRENT_REQUESTS_PER_DOMAIN": 8,

        "DNSCACHE_ENABLED": True,
        "DNSCACHE_SIZE": 10000,

        "RETRY_ENABLED": True,
        "RETRY_TIMES": 3,
        "RETRY_HTTP_CODES": [500, 502, 503, 504, 522, 524],

        "HTTPERROR_ALLOWED_CODES": [400],
        "LOG_LEVEL": "INFO",
    }

    # ---------- helpers ----------
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # global dedup across ALL categories
        self.seen_variant_keys = set()

    def headers(self):
        return {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
            "Referer": "https://www.zara.com/es/es/",
            "Origin": "https://www.zara.com",
        }

    def clean_text(self, s) -> str:
        if not s:
            return ""
        return " ".join(str(s).replace("\n", " ").replace("\r", " ").split())

    def fmt_price(self, v) -> str:
        # 8995 -> 89,95
        if v is None:
            return ""
        if isinstance(v, str):
            s = v.strip()
            if s == "":
                return ""
            if s.isdigit():
                v = int(s)
            else:
                try:
                    f = float(s)
                    return str(f).replace(".", ",")
                except Exception:
                    return s

        if isinstance(v, float):
            if v < 1000:
                return str(v).replace(".", ",")
            v = int(v)

        if isinstance(v, int):
            euros, cents = divmod(v, 100)
            return f"{euros},{cents:02d}"

        return str(v)

    def fmt_percent(self, v) -> str:
        # "60%" -> "60"
        if v is None:
            return ""
        if isinstance(v, str):
            s = v.strip()
            if s == "":
                return ""
            s = s.replace("%", "")
            return s.replace(".", ",")
        if isinstance(v, (int, float)):
            fv = float(v)
            if fv.is_integer():
                return str(int(fv))
            return str(fv).replace(".", ",")
        return str(v)

    def join_pictures(self, pics) -> str:
        # CSV bozulmasın diye virgül değil | ile birleştir
        if not pics:
            return ""
        return "|".join([p for p in pics if p])

    def extract_product_ids(self, data):
        # products-details sadece productId ile çalışır
        ids = set()

        def dfs(x):
            if isinstance(x, dict):
                for k, v in x.items():
                    if str(k).lower() == "productid":
                        if isinstance(v, (int, str)) and str(v).isdigit():
                            ids.add(str(v))
                    dfs(v)
            elif isinstance(x, list):
                for i in x:
                    dfs(i)

        dfs(data)
        return ids

    def pick_winner_genders(self, path: Path) -> dict:
        # cid -> gender çoğunluk oyu
        votes = defaultdict(Counter)

        with path.open("r", encoding="utf8") as f:
            r = csv.DictReader(f)
            for row in r:
                cid = (
                    (row.get("crawl_category_id") or "")
                    or (row.get("category_id") or "")
                    or (row.get("node_id") or "")
                    or (row.get("id") or "")
                ).strip()
                if not cid:
                    continue
                g = (row.get("gender") or "").strip()
                if g:
                    votes[cid][g] += 1

        out = {}
        for cid, cnt in votes.items():
            out[cid] = cnt.most_common(1)[0][0] if cnt else ""
        return out

    def infer_gender_from_product(self, product: dict, detail: dict, fallback: str) -> str:
        candidates = [
            (product or {}).get("sectionName"),
            (product or {}).get("section"),
            (detail or {}).get("sectionName"),
            (detail or {}).get("section"),
            (detail or {}).get("key"),
            (product or {}).get("key"),
        ]
        txt = " ".join([str(x) for x in candidates if x]).upper()

        if "WOMAN" in txt or "MUJER" in txt:
            return "Women"
        if "MAN" in txt or "HOMBRE" in txt:
            return "Men"
        if "KID" in txt or "NIÑ" in txt or "NINO" in txt or "NIÑO" in txt or "NIÑA" in txt:
            return "Kids"
        if "TRF" in txt:
            return "Women"
        return fallback or ""

    def extract_best_description(self, detail: dict) -> str:
        candidates = [
            detail.get("rawDescription"),
            detail.get("description"),
            detail.get("longDescription"),
            detail.get("shortDescription"),
            (detail.get("seo") or {}).get("description"),
        ]
        for c in candidates:
            s = self.clean_text(c)
            if s:
                return s
        return ""

    def dfs_find_first_text(self, data, keys=("rawDescription", "description", "longDescription", "shortDescription")) -> str:
        def dfs(x):
            if isinstance(x, dict):
                for k, v in x.items():
                    if str(k) in keys:
                        s = self.clean_text(v)
                        if s:
                            return s
                    r = dfs(v)
                    if r:
                        return r
            elif isinstance(x, list):
                for it in x:
                    r = dfs(it)
                    if r:
                        return r
            return ""
        return dfs(data)

    def build_product_page_url(self, product_id: str, cid: str, reference: str) -> str:
        # reference: "03046036-V2026" -> "03046036"
        base_ref = (reference or "").split("-")[0].strip()
        if not base_ref:
            return ""
        return f"https://www.zara.com/es/es/-p{base_ref}.html?v1={product_id}&v2={cid}&ajax=true"

    # ---------- crawl ----------
    def start_requests(self):
        path = Path("out/categories.csv")
        if not path.exists():
            self.logger.error("out/categories.csv yok. Önce zara_categories çalıştır.")
            return

        cid_to_gender = self.pick_winner_genders(path)
        self.logger.info("Loaded %d unique cids", len(cid_to_gender))

        for cid, gender in cid_to_gender.items():
            url = f"https://www.zara.com/es/es/category/{cid}/products?ajax=true"
            yield scrapy.Request(
                url=url,
                callback=self.parse_category,
                headers=self.headers(),
                meta={"category_id": cid, "gender": gender},
                dont_filter=True,
            )

    def parse_category(self, response):
        cid = response.meta["category_id"]

        try:
            data = json.loads(response.text)
        except Exception:
            self.logger.info("listing not json: cid=%s status=%s", cid, response.status)
            return

        pids = self.extract_product_ids(data)
        self.logger.info("cid=%s status=%s product_ids=%d", cid, response.status, len(pids))
        if not pids:
            return

        batch_size = 40
        pids = list(pids)

        for i in range(0, len(pids), batch_size):
            chunk = pids[i:i + batch_size]
            qs = "&".join([f"productIds={pid}" for pid in chunk])
            url = f"https://www.zara.com/es/es/products-details?{qs}&ajax=true"

            yield scrapy.Request(
                url=url,
                callback=self.parse_products_details,
                headers=response.request.headers,
                meta={"category_id": cid, "gender": response.meta.get("gender") or "", "pid_chunk": chunk},
                dont_filter=True,
            )

    def parse_products_details(self, response):
        cid = response.meta.get("category_id") or ""
        category_gender = response.meta.get("gender") or ""
        chunk = response.meta.get("pid_chunk") or []

        # 400 -> chunk split
        if response.status == 400:
            if len(chunk) <= 1:
                return
            mid = len(chunk) // 2
            for part in (chunk[:mid], chunk[mid:]):
                qs = "&".join([f"productIds={pid}" for pid in part])
                url = f"https://www.zara.com/es/es/products-details?{qs}&ajax=true"
                yield scrapy.Request(
                    url=url,
                    callback=self.parse_products_details,
                    headers=response.request.headers,
                    meta={"category_id": cid, "gender": category_gender, "pid_chunk": part},
                    dont_filter=True,
                )
            return

        if response.status != 200:
            return

        try:
            data = json.loads(response.text)
        except Exception:
            return

        # products normalize
        products = []
        if isinstance(data, list):
            products = data
        elif isinstance(data, dict):
            for key in ("products", "productDetails", "results", "data"):
                v = data.get(key)
                if isinstance(v, list):
                    products = v
                    break
            if not products:
                products = [v for v in data.values() if isinstance(v, dict)]

        if not products:
            return

        for prod in products:
            if not isinstance(prod, dict):
                continue

            product = prod.get("product") or prod.get("data") or prod
            if not isinstance(product, dict):
                continue

            detail = product.get("detail") or {}
            colors = detail.get("colors") or []
            if not colors:
                continue

            product_gender = self.infer_gender_from_product(product, detail, category_gender)

            product_id = (
                product.get("productId")
                or prod.get("productId")
                or product.get("id")
                or prod.get("id")
                or ""
            )
            product_id = str(product_id).strip()
            if not product_id:
                continue

            reference = str(detail.get("reference") or detail.get("ref") or "").strip()

            # ---- Description of SKU: Title + Description ----
            title = (detail.get("name") or product.get("name") or "").strip()
            desc = self.extract_best_description(detail)
            full_desc = self.clean_text((title + " - " + desc).strip(" -"))

            # ---- Source URL: ürün sayfası ajax ----
            product_page = self.build_product_page_url(product_id, cid, reference) or response.url

            # ---- Colors for each reference: stoklu renk/total renk ----
            def color_has_stock(color_obj: dict) -> bool:
                sizes = color_obj.get("sizes") or []
                for s in sizes:
                    avail = s.get("availability") or s.get("available") or s.get("stock")
                    if avail in (True, "in_stock", "available", 1):
                        return True
                return False

            total_colors = len(colors)
            available_colors = sum(1 for cobj in colors if color_has_stock(cobj))
            colors_ratio = f"{available_colors}/{total_colors}" if total_colors else "0/0"

            # Eğer description boşsa: sadece bu ürün için product page ajax'tan doldur
            if not full_desc and product_page and product_page != response.url:
                yield scrapy.Request(
                    url=product_page,
                    callback=self.parse_product_page_fill_desc,
                    headers=response.request.headers,
                    meta={
                        "cid": cid,
                        "category_gender": category_gender,
                        "product_gender": product_gender,
                        "product_id": product_id,
                        "reference": reference,
                        "title": title,
                        "colors": colors,
                        "colors_ratio": colors_ratio,
                        "product_page": product_page,
                    },
                    dont_filter=True,
                )
                continue

            # Normal durumda: direkt row’ları yaz
            for c in colors:
                color_name = (c.get("name") or c.get("colorName") or "").strip()
                variant_key = (product_id, reference, color_name.lower())
                if variant_key in self.seen_variant_keys:
                    continue
                self.seen_variant_keys.add(variant_key)

                price = c.get("price")
                old = c.get("oldPrice")
                orig = c.get("originalPrice")
                disc = c.get("discountPercentage")

                discount_calc = None
                if (disc is None) or (str(disc).strip() == ""):
                    if isinstance(old, (int, float)) and isinstance(price, (int, float)) and float(old) > 0:
                        discount_calc = round((float(old) - float(price)) / float(old) * 100, 2)

                # Currently in stock: bu renk için beden stok kontrol
                sizes = c.get("sizes") or []
                in_stock = 0
                for s in sizes:
                    avail = s.get("availability") or s.get("available") or s.get("stock")
                    if avail in (True, "in_stock", "available", 1):
                        in_stock += 1

                # pictures
                pics = []
                for key2 in ("mainImgs", "xmedia", "images"):
                    arr = c.get(key2) or []
                    for it in arr:
                        if isinstance(it, dict) and it.get("url"):
                            pics.append(it["url"].replace("{width}", "1024"))

                uniq = []
                seen = set()
                for u in pics:
                    if u and u not in seen:
                        seen.add(u)
                        uniq.append(u)

                row = {
                    "Original Full Price": self.fmt_price(orig or old or price),
                    "Current Price": self.fmt_price(price),
                    "Discount / Sales Price": self.fmt_price(price),
                    "Discount percentage": self.fmt_percent(disc if (disc is not None and str(disc).strip() != "") else discount_calc),
                    "SKUs available (colors for each reference)": colors_ratio,
                    "Currently in stock": "yes" if in_stock > 0 else "no",
                    "Description of SKU": full_desc,
                    "Retailer ID": product_id,
                    "Retailer": "Zara (ES)",
                    "Brand": "Zara",
                    "Gender": product_gender or category_gender,
                    "Picture": self.join_pictures(uniq),
                    "Category ID": cid,
                    "Reference": reference,
                    "Color": color_name,
                    "Source URL": product_page,
                }
                yield row

    def parse_product_page_fill_desc(self, response):
        cid = response.meta.get("cid") or ""
        category_gender = response.meta.get("category_gender") or ""
        product_gender = response.meta.get("product_gender") or ""
        product_id = response.meta.get("product_id") or ""
        reference = response.meta.get("reference") or ""
        title = response.meta.get("title") or ""
        colors = response.meta.get("colors") or []
        colors_ratio = response.meta.get("colors_ratio") or "0/0"
        product_page = response.meta.get("product_page") or response.url

        # ajax json içinde description bul
        desc = ""
        try:
            data = json.loads(response.text)
            desc = self.dfs_find_first_text(data)
        except Exception:
            desc = ""

        full_desc = self.clean_text((title + " - " + desc).strip(" -"))

        for c in colors:
            color_name = (c.get("name") or c.get("colorName") or "").strip()
            variant_key = (product_id, reference, color_name.lower())
            if variant_key in self.seen_variant_keys:
                continue
            self.seen_variant_keys.add(variant_key)

            price = c.get("price")
            old = c.get("oldPrice")
            orig = c.get("originalPrice")
            disc = c.get("discountPercentage")

            discount_calc = None
            if (disc is None) or (str(disc).strip() == ""):
                if isinstance(old, (int, float)) and isinstance(price, (int, float)) and float(old) > 0:
                    discount_calc = round((float(old) - float(price)) / float(old) * 100, 2)

            sizes = c.get("sizes") or []
            in_stock = 0
            for s in sizes:
                avail = s.get("availability") or s.get("available") or s.get("stock")
                if avail in (True, "in_stock", "available", 1):
                    in_stock += 1

            pics = []
            for key2 in ("mainImgs", "xmedia", "images"):
                arr = c.get(key2) or []
                for it in arr:
                    if isinstance(it, dict) and it.get("url"):
                        pics.append(it["url"].replace("{width}", "1024"))

            uniq = []
            seen = set()
            for u in pics:
                if u and u not in seen:
                    seen.add(u)
                    uniq.append(u)

            row = {
                "Original Full Price": self.fmt_price(orig or old or price),
                "Current Price": self.fmt_price(price),
                "Discount / Sales Price": self.fmt_price(price),
                "Discount percentage": self.fmt_percent(disc if (disc is not None and str(disc).strip() != "") else discount_calc),
                "SKUs available (colors for each reference)": colors_ratio,
                "Currently in stock": "yes" if in_stock > 0 else "no",
                "Description of SKU": full_desc,  # artık dolmaya çalıştı
                "Retailer ID": product_id,
                "Retailer": "Zara (ES)",
                "Brand": "Zara",
                "Gender": product_gender or category_gender,
                "Picture": self.join_pictures(uniq),
                "Category ID": cid,
                "Reference": reference,
                "Color": color_name,
                "Source URL": product_page,
            }
            yield row
