import os, re, time, secrets, hashlib
from urllib.parse import urlparse
from fastapi import APIRouter, HTTPException, Request
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ReturnDocument

# The main application injects its shared Motor database handle here.
# Keeping one client per process avoids duplicate connection pools.
db = None

def configure_database(database):
 global db
 db = database
router=APIRouter(prefix="/api/user",tags=["user"])
COOKIE="cg_dashboard_session"
THEMES=[
{"id":"nebula","name":"السديم","description":"الثيم الأساسي الهادئ","price":0,"colors":["#a78bfa","#74dce7"],"icon":"✦"},
{"id":"aurora","name":"الشفق","description":"ألوان الشفق القطبي","price":250,"colors":["#5eead4","#60a5fa"],"icon":"☄"},
{"id":"crimson","name":"الكسوف القرمزي","description":"وهج قرمزي جريء","price":450,"colors":["#fb7185","#f97316"],"icon":"◈"},
{"id":"ocean","name":"المحيط العميق","description":"درجات بحرية مضيئة","price":650,"colors":["#38bdf8","#818cf8"],"icon":"≈"},
{"id":"gold","name":"الذهب النجمي","description":"لمسة ذهبية نادرة","price":900,"colors":["#fbbf24","#f59e0b"],"icon":"♛"}]
BY_ID={t["id"]:t for t in THEMES}
async def user(request):
 sid=request.cookies.get(COOKIE)
 if not sid: raise HTTPException(401,"LOGIN_REQUIRED")
 sid_hash=hashlib.sha256(sid.encode()).hexdigest()
 session=await db["dashboard_sessions"].find_one({"_id":sid_hash,"expires":{"$gt":int(time.time())}})
 if not session:
  # One-time migration for sessions created before IDs were hashed.
  legacy=await db["dashboard_sessions"].find_one({"_id":sid,"expires":{"$gt":int(time.time())}})
  if legacy:
   session=dict(legacy); session["_id"]=sid_hash
   await db["dashboard_sessions"].insert_one(session)
   await db["dashboard_sessions"].delete_one({"_id":sid})
 if not session: raise HTTPException(401,"LOGIN_REQUIRED")
 u=session.get("user") or {}; uid=str(u.get("id",""))
 if not uid.isdigit(): raise HTTPException(401,"LOGIN_REQUIRED")
 return uid,u
def origin(request):
 o=request.headers.get("origin")
 if o and urlparse(o).netloc!=request.headers.get("host"): raise HTTPException(403,"Origin check failed")
async def account(uid):
 now=int(time.time())
 await db["user_accounts"].update_one({"_id":uid},{"$setOnInsert":{"credits":0,"bio":"","display_name":"","accent":"#a78bfa","owned_themes":["nebula"],"equipped_theme":"nebula","daily_last_claim":0,"created_at":now},"$set":{"updated_at":now}},upsert=True)
 return await db["user_accounts"].find_one({"_id":uid})
def clean(d):
 tid=d.get("equipped_theme","nebula")
 if tid not in BY_ID: tid="nebula"
 owned=[x for x in d.get("owned_themes",["nebula"]) if x in BY_ID]
 if "nebula" not in owned: owned.insert(0,"nebula")
 accent=str(d.get("accent","#a78bfa"))
 if not re.fullmatch(r"#[0-9a-fA-F]{6}",accent): accent="#a78bfa"
 return {"credits":max(0,int(d.get("credits",0))),"bio":str(d.get("bio",""))[:140],"display_name":str(d.get("display_name",""))[:24],"accent":accent,"owned_themes":owned,"equipped_theme":tid,"daily_last_claim":int(d.get("daily_last_claim",0)),"created_at":int(d.get("created_at",0))}
@router.get("/profile")
async def profile(request:Request):
 uid,u=await user(request); d=clean(await account(uid))
 avatar=("https://cdn.discordapp.com/avatars/"+uid+"/"+str(u["avatar"])+".png?size=128") if u.get("avatar") else None
 return {"user":{"id":uid,"username":u.get("username","Discord User"),"global_name":u.get("global_name") or u.get("username","Discord User"),"avatar":avatar},"account":d,"themes":THEMES,"daily_reward":"50–200","daily_cooldown":86400,"server_time":int(time.time())}
@router.patch("/profile")
async def edit_profile(request:Request,payload:dict):
 origin(request); uid,_=await user(request); updates={}
 if "display_name" in payload:
  v=str(payload.get("display_name","")).strip()
  if len(v)>24: raise HTTPException(400,"اسم العرض لازم يكون 24 حرف أو أقل")
  updates["display_name"]=v
 if "bio" in payload:
  v=str(payload.get("bio","")).strip()
  if len(v)>140: raise HTTPException(400,"النبذة لازم تكون 140 حرف أو أقل")
  updates["bio"]=v
 if "accent" in payload:
  v=str(payload.get("accent",""))
  if not re.fullmatch(r"#[0-9a-fA-F]{6}",v): raise HTTPException(400,"لون غير صالح")
  updates["accent"]=v.lower()
 if not updates: raise HTTPException(400,"لا توجد تغييرات للحفظ")
 await account(uid); updates["updated_at"]=int(time.time())
 await db["user_accounts"].update_one({"_id":uid},{"$set":updates})
 return {"ok":True,"account":clean(await db["user_accounts"].find_one({"_id":uid}))}
@router.post("/daily")
async def daily(request:Request):
 origin(request); uid,_=await user(request); now=int(time.time()); reward=secrets.randbelow(151)+50; await account(uid)
 d=await db["user_accounts"].find_one_and_update({"_id":uid,"$or":[{"daily_last_claim":{"$exists":False}},{"daily_last_claim":{"$lte":now-86400}}]},{"$inc":{"credits":reward},"$set":{"daily_last_claim":now,"updated_at":now}},return_document=ReturnDocument.AFTER)
 if d is None:
  old=await db["user_accounts"].find_one({"_id":uid},{"daily_last_claim":1}); last=int((old or {}).get("daily_last_claim",now))
  return {"ok":False,"claimed":False,"remaining":max(1,86400-(now-last)),"account":clean(await db["user_accounts"].find_one({"_id":uid}))}
 return {"ok":True,"claimed":True,"reward":reward,"account":clean(d)}
@router.get("/shop")
async def shop(request:Request):
 uid,_=await user(request); return {"themes":THEMES,"account":clean(await account(uid))}
@router.post("/shop/{tid}/buy")
async def buy(request:Request,tid:str):
 origin(request); uid,_=await user(request); t=BY_ID.get(tid)
 if not t: raise HTTPException(404,"الثيم غير موجود")
 await account(uid)
 if t["price"]==0: return {"ok":True,"account":clean(await db["user_accounts"].find_one({"_id":uid}))}
 d=await db["user_accounts"].find_one_and_update({"_id":uid,"credits":{"$gte":t["price"]},"owned_themes":{"$ne":tid}},{"$inc":{"credits":-t["price"]},"$addToSet":{"owned_themes":tid},"$set":{"updated_at":int(time.time())}},return_document=ReturnDocument.AFTER)
 if d is None:
  old=await db["user_accounts"].find_one({"_id":uid})
  if tid in (old or {}).get("owned_themes",[]): raise HTTPException(409,"أنت تمتلك الثيم بالفعل")
  raise HTTPException(402,"رصيد الشظايا غير كافٍ")
 return {"ok":True,"account":clean(d)}
@router.post("/shop/{tid}/equip")
async def equip(request:Request,tid:str):
 origin(request); uid,_=await user(request)
 if tid not in BY_ID: raise HTTPException(404,"الثيم غير موجود")
 await account(uid); result=await db["user_accounts"].update_one({"_id":uid,"owned_themes":tid},{"$set":{"equipped_theme":tid,"updated_at":int(time.time())}})
 if not result.matched_count: raise HTTPException(403,"لازم تشتري الثيم الأول")
 return {"ok":True,"account":clean(await db["user_accounts"].find_one({"_id":uid}))}
