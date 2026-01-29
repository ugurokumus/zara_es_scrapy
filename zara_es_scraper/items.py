import scrapy

class ZaraEsItem(scrapy.Item): #Scrapy Item : Row Schema
    # Kimlik / izleme
    retailer = scrapy.Field()         # "Zara (ES)"
    brand = scrapy.Field()            # "Zara"
    category_id = scrapy.Field()
    source_url = scrapy.Field()

    # Ürün kimliği
    retailer_id = scrapy.Field()      # productId / v1
    reference = scrapy.Field()        # Zara reference (varsa)
    color = scrapy.Field()            # renk adı / kodu

    # Fiyatlar
    original_full_price = scrapy.Field()
    current_price = scrapy.Field()
    discount_sales_price = scrapy.Field()
    discount_percentage = scrapy.Field()

    # Stok
    skus_available = scrapy.Field()   # "in_stock/total"
    currently_in_stock = scrapy.Field()  # "yes/no"

    # İçerik
    description_of_sku = scrapy.Field()
    pictures = scrapy.Field()         # list[str]

    # Opsiyonel (Word’de varsa/istiyorsan)
    gender = scrapy.Field()
