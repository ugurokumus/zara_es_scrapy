import json
import scrapy

class ZaraCategoriesSpider(scrapy.Spider):
    name = "zara_categories"
    allowed_domains = ["zara.com"]

    custom_settings = {
        "FEEDS": {
            "out/categories.jsonl": {"format": "jsonlines", "encoding": "utf8", "overwrite": True},
            "out/categories.csv": {"format": "csv", "encoding": "utf8", "overwrite": True},
        },
        "LOG_LEVEL": "INFO",
    }

    def headers(self):
        return {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
            "Referer": "https://www.zara.com/es/es/",
            "Origin": "https://www.zara.com",
        }

    def infer_gender(self, section: str, key: str, name: str) -> str:
        s = (section or "").upper()
        k = (key or "").upper()
        n = (name or "").lower()

        if any(t in s for t in ["WOMAN", "MUJER"]):
            return "Women"
        if any(t in s for t in ["MAN", "HOMBRE"]):
            return "Men"
        if any(t in s for t in ["KID", "NIÑ", "NINO", "NIÑO", "NIÑA"]):
            return "Kids"
        if "TRF" in k:
            return "Women"
        if any(t in k for t in ["KID", "KIDS", "BOY", "GIRL"]):
            return "Kids"
        if any(x in n for x in ["woman", "mujer", "women", "trf"]):
            return "Women"
        if any(x in n for x in ["man", "hombre", "men"]):
            return "Men"
        if any(x in n for x in ["kid", "niñ", "niño", "niña", "kids", "boy", "girl"]):
            return "Kids"
        return ""

    def start_requests(self):
        url = "https://www.zara.com/es/es/categories?ajax=true"
        yield scrapy.Request(url=url, callback=self.parse_categories_json, headers=self.headers(), dont_filter=True)

    def parse_categories_json(self, response):
        try:
            data = json.loads(response.text)
        except Exception:
            self.logger.error("Categories JSON parse edilemedi! status=%s first120=%r", response.status, response.text[:120])
            return

        seen_node_ids = set()
        all_nodes = 0
        crawl_ids = set()

        def as_id(v):
            if isinstance(v, (int, str)) and str(v).isdigit():
                return str(v)
            return None

        def dfs(node, inherited_gender=""):
            nonlocal all_nodes

            if isinstance(node, dict):
                node_id = as_id(node.get("id"))
                redirect_id = as_id(node.get("redirectCategoryId"))

                if node_id and node_id not in seen_node_ids:
                    seen_node_ids.add(node_id)
                    all_nodes += 1

                layout = node.get("layout")
                name = node.get("name") or ""
                key = node.get("key") or ""
                section = node.get("sectionName") or node.get("section") or ""
                menu_level = node.get("menuLevel")
                is_redirected = node.get("isRedirected")
                irrelevant = node.get("irrelevant")
                seo_hidden = ((node.get("seo") or {}).get("seoExtraInfo") or {}).get("isHiddenInMenu")

                g_self = self.infer_gender(section, key, name)
                g = g_self or inherited_gender

                crawl_id = redirect_id or node_id
                if crawl_id and (layout == "products-category-view" or redirect_id):
                    crawl_ids.add(crawl_id)
                    yield {
                        "node_id": node_id,
                        "crawl_category_id": crawl_id,
                        "redirect_category_id": redirect_id,
                        "name": name,
                        "key": key,
                        "section": section,
                        "menu_level": menu_level,
                        "layout": layout,
                        "gender": g,
                        "is_redirected": is_redirected,
                        "irrelevant": irrelevant,
                        "seo_hidden": seo_hidden,
                        "source": response.url,
                    }

                for v in node.values():
                    yield from dfs(v, g)

            elif isinstance(node, list):
                for x in node:
                    yield from dfs(x, inherited_gender)

        for row in dfs(data, ""):
            yield row

        self.logger.info("TOTAL_NODES=%d", all_nodes)
        self.logger.info("CRAWL_IDS=%d", len(crawl_ids))
