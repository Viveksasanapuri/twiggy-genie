import argparse, csv, json, re
from pathlib import Path
from .db import Base, engine, SessionLocal
from .models import Restaurant, Dish

def val(row,*keys,default=None):
    for k in keys:
        if k in row and row[k] not in (None,""): return row[k]
    return default

def boolean(v): return str(v).strip().lower() in ("1","true","yes","y","veg","vegetarian")
def allergens(v):
    if isinstance(v,list): return v
    if not v: return []
    try:
        parsed=json.loads(v)
        if isinstance(parsed,list): return parsed
    except Exception: pass
    return [x.strip() for x in str(v).split(",") if x.strip()]

def load(restaurants_path,dishes_path):
    Base.metadata.create_all(engine); db=SessionLocal()
    try:
        raw=json.loads(Path(restaurants_path).read_text())
        if isinstance(raw,dict): raw=raw.get("restaurants",[])
        for x in raw:
            rid=str(val(x,"id","restaurant_id",default=""))
            if not rid: continue
            db.merge(Restaurant(id=rid,name=val(x,"name","restaurant_name",default=rid),description=val(x,"description",default=""),city=val(x,"city",default="Hyderabad"),cuisines=allergens(val(x,"cuisines","cuisine",default=[])),rating=float(val(x,"rating",default=4)),is_open=boolean(val(x,"is_open","open",default=True)),latitude=float(val(x,"latitude","lat",default=17.385)),longitude=float(val(x,"longitude","lng","lon",default=78.4867))))
        db.flush()
        with open(dishes_path,newline="",encoding="utf-8-sig") as f:
            for i,row in enumerate(csv.DictReader(f)):
                did=str(val(row,"id","dish_id",default=f"dish-{i}")); rid=str(val(row,"restaurant_id","restaurantId",default=""))
                if not db.get(Restaurant,rid): continue
                db.merge(Dish(id=did,restaurant_id=rid,name=val(row,"name","dish_name",default=did),description=val(row,"description",default=""),cuisine=val(row,"cuisine",default="Indian"),is_veg=boolean(val(row,"is_veg","veg","vegetarian",default=True)),jain_friendly=boolean(val(row,"jain_friendly","jain",default=False)),spice_level=int(float(val(row,"spice_level","spice",default=1))),allergens=allergens(val(row,"allergens",default=[])),price=float(val(row,"price","cost",default=0)),prep_time_minutes=int(float(val(row,"prep_time_minutes","prep_time","preparation_time",default=20))),rating=float(val(row,"rating",default=4))))
        db.commit(); print(f"Loaded {db.query(Restaurant).count()} restaurants and {db.query(Dish).count()} dishes")
    finally: db.close()

if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("--restaurants",required=True); p.add_argument("--dishes",required=True); a=p.parse_args(); load(a.restaurants,a.dishes)
