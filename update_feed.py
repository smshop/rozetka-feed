# Оновлення rozetka.xml: ціни, залишки і наявність із сайту supermag.in.ua (WooCommerce Store API, публічно, без токена).
# З 19.12.2026 (власник): Розетку відв'язано від Prom. Ціна = (ціна сайту + markup ₴) ÷ (1 − ставка Розетки з ПДВ) → вгору до 0/5/9.
# Назви, описи, фото, характеристики в rozetka.xml не змінюються — їх збирають окремо (build_rz.py).
# Запускається GitHub Actions щогодини (.github/workflows/update.yml).
# rz_rates.json: "rates" {offer id: %}, "markup" ₴, "fixed_price" {offer id: фіксована ціна на Розетці},
# "off" [offer id] — тимчасово вимкнені товари (available=false, 0 шт) незалежно від сайту.
# Захист: сайт не відповідає, віддає замало товарів або раптом «усе закінчилось» — файл не змінюється.
import json, math, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta

FEED = "rozetka.xml"
CFG = json.load(open("rz_rates.json", encoding="utf-8"))
RATES, OFF = CFG["rates"], set(CFG.get("off", []))
MARKUP, FIXED = CFG["markup"], CFG.get("fixed_price", {})
NO_LIMIT = 9999  # стільки віддає сайт, коли кількість товару не ведеться


def r059(v):
    """вгору до найближчої ціни на 0, 5 або 9"""
    v = math.ceil(round(v, 2))
    m = v % 10
    return v if m == 0 else v + (5 if m <= 5 else 9) - m


def get(url):
    err = None
    for a in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            return json.load(urllib.request.urlopen(req, timeout=60))
        except Exception as e:
            err = e
            time.sleep(5 * (a + 1))
    sys.exit(f"Сайт не відповідає, файл не змінюю: {err}")


def field(o, pat):
    return re.search(pat, o).group(1)


xml = open(FEED, encoding="utf-8").read()
offers = re.findall(r"<offer .*?</offer>", xml, re.S)
skus = [field(o, r"<article>(.*?)</article>").replace("&amp;", "&") for o in offers]

SITE = {}
for i in range(0, len(skus), 40):
    q = ",".join(urllib.parse.quote(s) for s in skus[i:i + 40])
    for p in get(f"https://supermag.in.ua/wp-json/wc/store/v1/products?per_page=100&sku={q}"):
        SITE[p["sku"]] = p
print("Товарів у файлі:", len(offers), "| знайдено на сайті:", len(SITE))
if len(SITE) < len(offers) * 0.8:
    sys.exit("Підозріло мало товарів із сайту — файл не змінюю")

changed, missing, manual, jumps, was_on, now_on = 0, [], [], [], 0, 0
for o, sku in zip(offers, skus):
    oid = field(o, r'<offer id="([^"]+)"')
    old_price, old_qty = int(field(o, r"<price>(\d+)</price>")), int(field(o, r"<stock_quantity>(\d+)</stock_quantity>"))
    old_avail = field(o, r'available="(\w+)"')
    price, qty, on = old_price, old_qty, old_avail == "true"
    p = SITE.get(sku)
    if not p:
        missing.append(sku)
    else:
        site = int(p["prices"]["price"] or 0) / 10 ** p["prices"]["currency_minor_unit"]
        if site > 0 and oid in RATES:
            price = r059((site + MARKUP) / (1 - RATES[oid] / 100))
        else:
            manual.append(f"{sku} (ціна)")
        if not p["is_in_stock"]:
            on, qty = False, 0
        elif p["type"] == "variable" or p["add_to_cart"]["maximum"] >= NO_LIMIT:
            manual.append(f"{sku} (кількість)")
        else:
            on, qty = True, int(p["add_to_cart"]["maximum"])
    price = FIXED.get(oid, price)
    if oid in OFF:
        on, qty = False, 0
    avail = "true" if on and qty > 0 else "false"
    was_on += old_avail == "true"
    now_on += avail == "true"
    if price >= old_price * 2 or price * 2 <= old_price:
        jumps.append(f"{sku}: {old_price} → {price}")
    n = re.sub(r'available="\w+"', f'available="{avail}"', o, count=1)
    n = re.sub(r"<price>\d+</price>", f"<price>{price}</price>", n, count=1)
    n = re.sub(r"<stock_quantity>\d+</stock_quantity>", f"<stock_quantity>{qty}</stock_quantity>", n, count=1)
    if n != o:
        changed += 1
        print(f"  {sku}: ціна {old_price}→{price}, залишок {old_qty}→{qty}, {avail}")
        xml = xml.replace(o, n, 1)

print("В наявності було / стало:", was_on, "/", now_on)
if now_on < was_on * 0.5:
    sys.exit("Підозріло багато товарів раптом зникло — файл не змінюю")
if missing:
    print("Немає на сайті (лишив як було):", ", ".join(missing))
if manual:
    print("Сайт не дав ціни, ставки або кількості (лишив як було):", ", ".join(manual))
if jumps:
    print("УВАГА, різка зміна ціни (Rozetka може вимкнути товар до підтвердження):", "; ".join(jumps))
print("Змінено товарів:", changed)
if changed:
    now = datetime.now(timezone(timedelta(hours=2))).strftime("%Y-%m-%d %H:%M")
    xml = re.sub(r'<yml_catalog date="[^"]*">', f'<yml_catalog date="{now}">', xml, count=1)
    open(FEED, "w", encoding="utf-8", newline="\n").write(xml)
