import argparse
import csv
import json
from pathlib import Path
from .db import ensure_schema, SessionLocal
from .models import Restaurant, Dish


def val(row, *keys, default=None):
    for k in keys:
        if k in row and row[k] not in (None, ""):
            return row[k]
    return default


def boolean(v, default=False):
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "y", "veg", "vegetarian")


def parse_list(v):
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    if not v or str(v).strip().lower() in ("none", "n/a", "null"):
        return []
    if str(v).strip().lower() == "unknown":
        return []
    try:
        parsed = json.loads(v)
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
    except Exception:
        pass
    return [x.strip() for x in str(v).split(",") if x.strip()]


def load(restaurants_path: str, dishes_path: str, replace: bool = False):
    ensure_schema()
    db = SessionLocal()
    try:
        if replace:
            db.query(Dish).delete()
            db.query(Restaurant).delete()
            db.commit()

        raw = json.loads(Path(restaurants_path).read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw = raw.get("restaurants", [])

        seen_rids = set()
        dup_r = 0
        for x in raw:
            rid = str(val(x, "id", "restaurant_id", default="")).strip()
            if not rid:
                continue
            if rid in seen_rids:
                dup_r += 1
                continue
            seen_rids.add(rid)
            db.merge(
                Restaurant(
                    id=rid,
                    name=str(val(x, "name", "restaurant_name", default=rid)),
                    description=str(val(x, "description", default="")),
                    city=str(val(x, "city", default="Hyderabad")),
                    cuisines=parse_list(val(x, "cuisines", "cuisine", default=[])),
                    rating=float(val(x, "rating", default=4.0)),
                    is_open=boolean(val(x, "is_open", "open", default=True), default=True),
                    price_range=str(val(x, "price_range", default="₹₹")),
                    latitude=float(val(x, "latitude", "lat", default=17.385)),
                    longitude=float(val(x, "longitude", "lng", "lon", default=78.4867)),
                )
            )
        db.flush()

        valid_rids = {r[0] for r in db.query(Restaurant.id).all()}
        seen_dids = set()
        dup_d = 0
        orphan_d = 0
        with open(dishes_path, newline="", encoding="utf-8-sig") as f:
            for i, row in enumerate(csv.DictReader(f)):
                did = str(val(row, "id", "dish_id", default=f"dish-{i}")).strip()
                rid = str(val(row, "restaurant_id", "restaurantId", default="")).strip()
                if did in seen_dids:
                    dup_d += 1
                    continue
                if rid not in valid_rids:
                    orphan_d += 1
                    continue
                seen_dids.add(did)
                raw_allergens = val(row, "allergens", default="")
                allergens_known_raw = val(row, "allergens_known", default=None)
                if allergens_known_raw is not None:
                    allergens_known = boolean(allergens_known_raw, default=True)
                else:
                    allergens_known = str(raw_allergens).strip().lower() != "unknown"
                db.merge(
                    Dish(
                        id=did,
                        restaurant_id=rid,
                        name=str(val(row, "name", "dish_name", default=did)),
                        description=str(val(row, "description", default="")),
                        cuisine=str(val(row, "cuisine", default="Indian")),
                        is_veg=boolean(val(row, "is_veg", "veg", "vegetarian", default=True), default=True),
                        is_vegan=boolean(val(row, "is_vegan", "vegan", default=False), default=False),
                        jain_friendly=boolean(val(row, "jain_friendly", "jain", default=False), default=False),
                        spice_level=int(float(val(row, "spice_level", "spice", default=1))),
                        allergens=parse_list(raw_allergens) if allergens_known else [],
                        allergens_known=allergens_known,
                        price=float(val(row, "price", "cost", default=0)),
                        prep_time_minutes=int(float(val(row, "prep_time_minutes", "prep_time", "preparation_time", default=20))),
                        rating=float(val(row, "rating", default=4.0)),
                        is_available=boolean(val(row, "is_available", "available", default=True), default=True),
                    )
                )
        db.commit()
        r_count = db.query(Restaurant).count()
        d_count = db.query(Dish).count()
        print(
            f"Seed complete: {r_count} restaurants, {d_count} dishes "
            f"(skipped duplicate_restaurants={dup_r}, duplicate_dishes={dup_d}, orphan_dishes={orphan_d})"
        )
    finally:
        db.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Seed Twiggy Genie restaurants and dishes")
    p.add_argument("--restaurants", required=True)
    p.add_argument("--dishes", required=True)
    p.add_argument("--replace", action="store_true", help="Clear existing catalog before importing")
    args = p.parse_args()
    load(args.restaurants, args.dishes, replace=args.replace)
