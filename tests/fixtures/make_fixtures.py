"""픽스처 3개를 다시 만든다. tools/를 import하지 않는다(정답지가 구현을 따라가면 안 된다).

python tests/fixtures/make_fixtures.py

설계된 성질 (test_diagnose가 기대하는 값):
- 60행. 마지막 행은 description이 비어 있다 → note="empty"
- electronics 22, apparel 18, home 14, other 5 (8.3%), toys 0 → 빈 카테고리 1개
- 1위−2위 < 0.20 인 행은 8개이고 전부 (electronics, home) → 겹침 쌍 1개
- confidence는 1위 확률과 같다
"""

import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
LABELS = ["electronics", "apparel", "home", "toys", "other"]
THRESHOLD = 0.75
BRANDS = ["Northwind", "Kestrel", "Oakline", "Brightside", "Halden", "Mori"]

CONFIG = {
    "job_type": "product_taxonomy",
    "questions": [
        {
            "key": "category",
            "instructions": "Which product category does this listing belong to",
            "criteria": {
                "electronics": "Devices, appliances, computer accessories, cables",
                "apparel": "Clothing, footwear, bags, jewelry",
                "home": "Furniture, kitchen, bedding, decor, tools",
                "toys": "Toys, games and puzzles for children",
                "other": "Does not fit any category above",
            },
        }
    ],
    "text_col": "description",
    "context_cols": ["title", "brand"],
    "review_threshold": THRESHOLD,
    "language": "en",
}

ELECTRONICS = [
    ("Wireless Earbuds", "Bluetooth 5.3 earbuds with noise cancelling and a charging case"),
    ("USB-C Cable 2m", "Braided USB-C to USB-C cable, 100W fast charging"),
    ("Mechanical Keyboard", "Hot-swappable 75% keyboard with RGB backlight"),
    ("27 Inch Monitor", "QHD IPS display, 144Hz, HDMI and DisplayPort"),
    ("Power Bank 20000mAh", "Portable charger with two USB ports and a USB-C port"),
    ("HD Webcam", "1080p webcam with built-in microphone for video calls"),
    ("Bluetooth Speaker", "Waterproof portable speaker, 12 hour battery"),
    ("HDMI Switch", "3-in-1-out HDMI switcher with remote, 4K 60Hz"),
    ("WiFi 6 Router", "Dual band router covering up to 2000 sq ft"),
    ("External SSD 1TB", "Pocket-size solid state drive, USB 3.2"),
    ("Gaming Mouse", "Wired optical mouse, 16000 DPI, six buttons"),
    ("Smartwatch Charger", "Magnetic charging dock for smartwatches"),
    ("Laptop Docking Station", "USB-C dock with dual HDMI, ethernet and card reader"),
    ("Noise Cancelling Headphones", "Over-ear wireless headphones with 30 hour playback"),
]
BETWEEN_ELECTRONICS_AND_HOME = [
    ("Electric Kettle", "1.7L stainless steel kettle with auto shut-off for the kitchen"),
    ("Air Fryer", "5 quart digital air fryer with eight cooking presets"),
    ("Robot Vacuum", "Self-charging vacuum that maps your floors over WiFi"),
    ("LED Desk Lamp", "Dimmable lamp with USB charging port for home office"),
    ("Smart Plug", "WiFi outlet that schedules lamps and appliances"),
    ("Electric Blanket", "Heated throw blanket with three heat settings"),
    ("Coffee Grinder", "Electric burr grinder for the kitchen counter"),
    ("Humidifier", "Ultrasonic cool mist humidifier for bedrooms"),
]
APPAREL = [
    ("Cotton T-Shirt", "Crew neck tee in heavyweight organic cotton"),
    ("Running Shoes", "Lightweight road running shoes with cushioned sole"),
    ("Leather Belt", "Full grain leather belt with brass buckle"),
    ("Canvas Tote Bag", "Large tote with inner pocket and zip closure"),
    ("Silver Necklace", "Sterling silver chain with small pendant"),
    ("Wool Socks", "Three pack of merino wool hiking socks"),
    ("Denim Jacket", "Classic fit jacket in washed blue denim"),
    ("Rain Boots", "Waterproof rubber boots with non-slip sole"),
    ("Baseball Cap", "Adjustable cotton cap with curved brim"),
    ("Yoga Leggings", "High waist leggings with side pocket"),
    ("Silk Scarf", "Printed square scarf, 100% silk"),
    ("Daypack", "20L backpack with padded laptop sleeve"),
    ("Leather Sandals", "Slip-on sandals with cork footbed"),
    ("Zip Hoodie", "Fleece lined hoodie with full zip"),
    ("Stud Earrings", "Gold plated stud earrings, hypoallergenic"),
    ("Winter Gloves", "Insulated gloves with touchscreen fingertips"),
    ("Slim Chinos", "Stretch cotton chinos, tapered leg"),
    ("Linen Sundress", "Sleeveless midi dress in breathable linen"),
]
HOME = [
    ("Oak Bookshelf", "Five tier solid oak bookshelf for living room"),
    ("Cast Iron Skillet", "Pre-seasoned 12 inch skillet, oven safe"),
    ("Duvet Cover Set", "Queen size cotton duvet cover with two pillowcases"),
    ("Wall Mirror", "Round mirror with thin black metal frame"),
    ("Claw Hammer Set", "Hammer and screwdriver kit for household repairs"),
    ("Throw Pillow", "Velvet cushion cover with insert, 18 inch"),
    ("Bamboo Cutting Board", "Large board with juice groove"),
    ("Blackout Curtains", "Pair of thermal insulated curtains, 84 inch"),
    ("Area Rug", "5x7 woven rug with geometric pattern"),
    ("Storage Baskets", "Set of three woven baskets with handles"),
    ("Dining Chair", "Upholstered chair with solid wood legs"),
    ("Knife Set", "Six piece stainless steel kitchen knives with block"),
    ("Picture Frames", "Set of five wooden frames for gallery wall"),
    ("Ceramic Planter", "Glazed indoor plant pot with drainage tray"),
]
OTHER = [
    ("Gift Card", "Digital gift card, delivered by email, any amount"),
    ("Streaming Subscription", "Twelve month membership to a video streaming service"),
    ("Paperback Novel", "Bestselling mystery novel, 384 pages"),
    ("Concert Ticket", "General admission ticket to a summer music festival"),
    ("Engine Oil 5W-30", "Full synthetic motor oil for passenger cars, 5 quart"),
]

# (1위 확률, 2위 확률). 행마다 돌아가며 쓴다. 전부 1위−2위 >= 0.20.
CLEAR = [(0.97, 0.01), (0.93, 0.03), (0.88, 0.06), (0.95, 0.02), (0.81, 0.10), (0.72, 0.15), (0.91, 0.04)]
CLOSE = [(0.48, 0.40), (0.51, 0.38), (0.46, 0.41), (0.55, 0.37)]
OTHER_PROBS = [(0.84, 0.07), (0.66, 0.18), (0.78, 0.10), (0.58, 0.22), (0.90, 0.04)]


def probabilities(top, second, p_top, p_second):
    rest = [label for label in LABELS if label not in (top, second)]
    share = round((1 - p_top - p_second) / len(rest), 3)
    probs = {top: p_top, second: p_second, **dict.fromkeys(rest, share)}
    return {label: probs[label] for label in LABELS}


def build_rows():
    groups = [
        (ELECTRONICS, "electronics", "home", CLEAR),
        (BETWEEN_ELECTRONICS_AND_HOME, "electronics", "home", CLOSE),
        (APPAREL, "apparel", "home", CLEAR),
        (HOME, "home", "electronics", CLEAR),
        (OTHER, "other", "home", OTHER_PROBS),
    ]
    rows = []
    for items, top, second, patterns in groups:
        for i, (title, description) in enumerate(items):
            p_top, p_second = patterns[i % len(patterns)]
            rows.append((title, description, top, p_top, probabilities(top, second, p_top, p_second)))
    return rows


def main():
    inputs, outputs = [], []
    for n, (title, description, label, confidence, probs) in enumerate(build_rows(), start=1):
        source = {"id": f"P{n:03d}", "title": title, "brand": BRANDS[n % len(BRANDS)], "description": description}
        inputs.append(source)
        outputs.append(
            {
                **source,
                "label": label,
                "confidence": f"{confidence:.3f}",
                "needs_review": int(confidence < THRESHOLD or label == "other"),
                "note": "",
                "probs_json": json.dumps({"category": probs}),
            }
        )
    blank = {"id": "P060", "title": "Untitled listing", "brand": BRANDS[0], "description": ""}
    inputs.append(blank)
    outputs.append({**blank, "label": "", "confidence": "", "needs_review": 1, "note": "empty", "probs_json": "{}"})
    assert len(inputs) == 60

    for name, rows in (("sample_input.csv", inputs), ("sample_output.csv", outputs)):
        with open(HERE / name, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    (HERE / "sample_config.json").write_text(json.dumps(CONFIG, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
