# Оновлення rozetka.xml: ціни, залишки і наявність з Prom ЗАТИШОК (Prom API, токен у секреті PROM_TOKEN).
# Назви, описи, фото, характеристики в rozetka.xml не змінюються — їх збирають окремо (build_rz.py).
# Запускається GitHub Actions щогодини (.github/workflows/update.yml).
# З 30.11.2026 (власник): ціна Розетки = max(ціна Prom ЗАТИШОК, ціна сайту ÷ (1 − ставка Розетки з ПДВ) → 0/5/9),
# тобто на Розетці ніколи не дешевше, ніж на Prom. Ставки — rz_rates.json {"rates": {offer id: %}, "off": [offer id]};
# "off" — тимчасово вимкнені товари (available=false, 0 шт) незалежно від Prom.
# З 18.12.2026 (власник): для offer id з prom_rates ще й не менше, ніж Prom × (1 − комісія Prom) ÷ (1 − ставка Розетки);
# min_price — найнижча ціна на Розетці для окремих offer id.
import json, math, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta

TOKEN = os.environ.get("PROM_TOKEN", "").strip()
FEED = "rozetka.xml"
if not TOKEN:
    sys.exit("Немає PROM_TOKEN")
CFG = json.load(open("rz_rates.json", encoding="utf-8")) if os.path.exists("rz_rates.json") else {"rates": {}, "off": []}
RATES, OFF = CFG.get("rates", {}), set(CFG.get("off", []))
PROM_RATES, MIN_PRICE = CFG.get("prom_rates", {}), CFG.get("min_price", {})


def r059(v):
    """вгору до найближчої ціни на 0, 5 або 9 (як для Prom)"""
    v = math.ceil(round(v, 2))
    m = v % 10
    return v if m == 0 else v + (5 if m <= 5 else 9) - m


def site_prices(skus):
    """ціни сайту supermag.in.ua (WooCommerce Store API, публічно); при помилці — {} (тоді лишається ціна Prom)"""
    res = {}
    try:
        for i in range(0, len(skus), 40):
            q = ",".join(urllib.parse.quote(s) for s in skus[i:i + 40])
            req = urllib.request.Request(f"https://supermag.in.ua/wp-json/wc/store/v1/products?per_page=100&sku={q}",
                                         headers={"User-Agent": "Mozilla/5.0"})
            for p in json.load(urllib.request.urlopen(req, timeout=60)):
                res[p["sku"]] = int(p["prices"]["price"]) / 10 ** p["prices"]["currency_minor_unit"]
    except Exception as e:
        print("Сайт не відповідає — ціни Розетки = ціни Prom:", e)
        return {}
    return res


def api(path):
    for a in range(5):
        try:
            req = urllib.request.Request("https://my.prom.ua/api/v1/" + path,
                                         headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/json"})
            return json.load(urllib.request.urlopen(req, timeout=60))
        except Exception as e:
            err = e
            time.sleep(5 * (a + 1))
    raise SystemExit(f"Prom API не відповідає: {err}")


def final_price(p):
    price = float(p.get("price") or 0)
    d = p.get("discount") or {}
    if d.get("value"):
        today = datetime.now(timezone(timedelta(hours=2))).strftime("%d.%m.%Y")
        def to_iso(s): return "-".join(reversed(s.split("."))) if s else None
        start, end, now = to_iso(d.get("date_start")), to_iso(d.get("date_end")), to_iso(today)
        if (not start or start <= now) and (not end or now <= end):
            v = float(d["value"])
            price = price * (1 - v / 100) if d.get("type") == "percent" else price - v
    return int(round(price))


# усі товари кабінету (сторінки по 100, last_id)
items, last = {}, None
while True:
    page = api("products/list?limit=100" + (f"&last_id={last}" if last else ""))
    prods = page.get("products", [])
    if not prods:
        break
    for p in prods:
        for q in [p] + list(p.get("variations") or []):
            if q.get("sku"):
                items[q["sku"].strip()] = q
    last = min(p["id"] for p in prods)
    if len(prods) < 100:
        break
print("Prom API: товарів", len(items))

xml = open(FEED, encoding="utf-8").read()
offers = re.findall(r"<offer .*?</offer>", xml, re.S)
if len(items) < len(offers) * 0.5:
    sys.exit(f"Підозріло мало товарів з API ({len(items)} на {len(offers)} у файлі) — файл не змінюю")

SITE = site_prices([re.search(r"<article>(.*?)</article>", o).group(1).replace("&amp;", "&") for o in offers])
print("Сайт: цін", len(SITE))

changed, missing, jumps = 0, [], []
for o in offers:
    oid = re.search(r'<offer id="([^"]+)"', o).group(1)
    sku = re.search(r"<article>(.*?)</article>", o).group(1).replace("&amp;", "&")
    p = items.get(sku)
    if not p:
        missing.append(sku)
        # немає в Prom API (напр. картку видалила модерація) — min_price все одно діє
        n = re.sub(r"<price>(\d+)</price>", lambda m: f"<price>{max(int(m.group(1)), MIN_PRICE.get(oid, 0))}</price>", o, count=1)
        if n != o:
            changed += 1
            print(f"  {sku}: ціна {MIN_PRICE[oid]} (min_price)")
            xml = xml.replace(o, n, 1)
        continue
    price = prom_price = final_price(p)
    if SITE.get(sku) and oid in RATES:
        price = max(price, r059(SITE[sku] / (1 - RATES[oid] / 100)))
    if oid in PROM_RATES and oid in RATES:
        price = max(price, r059(prom_price * (1 - PROM_RATES[oid] / 100) / (1 - RATES[oid] / 100)))
    price = max(price, MIN_PRICE.get(oid, 0))
    qty = p.get("quantity_in_stock")
    on = p.get("status") in (None, "on_display") and p.get("presence") in ("available", "order", None)
    if oid in OFF:
        on, qty = False, 0
    old_price = int(re.search(r"<price>(\d+)</price>", o).group(1))
    old_qty = int(re.search(r"<stock_quantity>(\d+)</stock_quantity>", o).group(1))
    if qty is None:
        qty = old_qty if on else 0
    qty = max(int(qty), 0)
    avail = "true" if on and qty > 0 else "false"
    if price <= 0:
        price = old_price
    if price >= old_price * 2 or price * 2 <= old_price:
        jumps.append(f"{sku}: {old_price} → {price}")
    n = re.sub(r'available="\w+"', f'available="{avail}"', o, count=1)
    n = re.sub(r"<price>\d+</price>", f"<price>{price}</price>", n, count=1)
    n = re.sub(r"<stock_quantity>\d+</stock_quantity>", f"<stock_quantity>{qty}</stock_quantity>", n, count=1)
    if n != o:
        changed += 1
        print(f"  {sku}: ціна {old_price}→{price}, залишок {old_qty}→{qty}, {avail}")
        xml = xml.replace(o, n, 1)

if missing:
    print("Немає на Prom ЗАТИШОК (лишив як було):", ", ".join(missing))
if jumps:
    print("УВАГА, різка зміна ціни (Rozetka може вимкнути товар до підтвердження):", "; ".join(jumps))
print("Змінено товарів:", changed)
if changed:
    now = datetime.now(timezone(timedelta(hours=2))).strftime("%Y-%m-%d %H:%M")
    xml = re.sub(r'<yml_catalog date="[^"]*">', f'<yml_catalog date="{now}">', xml, count=1)
    open(FEED, "w", encoding="utf-8", newline="\n").write(xml)
