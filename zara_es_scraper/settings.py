

BOT_NAME = "zara_es_scraper"
SPIDER_MODULES = ["zara_es_scraper.spiders"]
NEWSPIDER_MODULE = "zara_es_scraper.spiders"

FEEDS = {
    "out/zara_es.jsonl": {"format": "jsonlines", "encoding": "utf8", "overwrite": True},
    "out/zara_es.csv": {"format": "csv", "encoding": "utf8", "overwrite": True},
}


