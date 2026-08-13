from datetime import datetime, timedelta
from pathlib import Path
import os, json, uuid
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Depends, Request
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from sqlmodel import SQLModel, Field, Session, create_engine, select
from passlib.context import CryptContext
from jose import jwt, JWTError
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
import httpx

DATABASE_URL=os.getenv("DATABASE_URL","sqlite:///./sendit.db")
SECRET_KEY=os.getenv("SECRET_KEY","dev-secret")
engine=create_engine(DATABASE_URL,connect_args={"check_same_thread":False} if DATABASE_URL.startswith("sqlite") else {})
UPLOAD_DIR=Path("uploads"); UPLOAD_DIR.mkdir(exist_ok=True)
MAX_SIZE=int(os.getenv("MAX_UPLOAD_SIZE","5242880"))
ALLOWED={".pdf",".jpg",".jpeg",".png",".docx"}
ALLOWED_ROLES={"admin","manager","staff"}

class User(SQLModel,table=True):
    id:int|None=Field(default=None,primary_key=True)
    username:str=Field(unique=True,index=True)
    email:str=Field(unique=True,index=True)
    hashed_password:str
    full_name:str
    role:str="staff"
    is_active:bool=True

class Document(SQLModel,table=True):
    id:int|None=Field(default=None,primary_key=True)
    filename:str
    original_filename:str
    file_size:int
    file_type:str
    status:str="uploaded"
    city:str
    country:str="Kenya"
    weather_data:str|None=None
    weather_fetched_at:datetime|None=None
    description:str|None=None
    uploader_id:int
    file_path:str
    uploaded_at:datetime=Field(default_factory=datetime.utcnow)

class UserCreate(SQLModel):
    username:str
    email:str
    password:str
    full_name:str
    role:str="staff"

pwd=CryptContext(schemes=["bcrypt"],deprecated="auto")
oauth=OAuth2PasswordBearer(tokenUrl="login")
app=FastAPI(title="SendIt API",version="1.0.0")

limiter=Limiter(key_func=get_remote_address)
app.state.limiter=limiter
app.add_exception_handler(RateLimitExceeded,_rate_limit_exceeded_handler)

def db(): return Session(engine)
def token(u): return jwt.encode({"sub":u,"exp":datetime.utcnow()+timedelta(minutes=30)},SECRET_KEY,algorithm="HS256")
def current_user(t:str=Depends(oauth)):
    try: username=jwt.decode(t,SECRET_KEY,algorithms=["HS256"]).get("sub")
    except JWTError: raise HTTPException(401,"Invalid or expired token")
    with db() as s:
        u=s.exec(select(User).where(User.username==username)).first()
        if not u: raise HTTPException(401,"User not found")
        if not u.is_active: raise HTTPException(403,"User is inactive")
        return u

def current_manager(user:User=Depends(current_user)):
    if user.role not in {"admin","manager"}: raise HTTPException(403,"Manager or admin access required")
    return user

async def weather(city,country="Kenya"):
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            g=await c.get("https://geocoding-api.open-meteo.com/v1/search",params={"name":city,"count":1,"language":"en","format":"json"})
            g.raise_for_status(); results=g.json().get("results",[])
            if not results: return {"error":"Could not find city coordinates"}
            r=results[0]
            w=await c.get("https://api.open-meteo.com/v1/forecast",params={"latitude":r["latitude"],"longitude":r["longitude"],"current_weather":"true","temperature_unit":"celsius","timezone":"Africa/Nairobi"})
            w.raise_for_status(); cur=w.json().get("current_weather",{})
            return {"city":city,"country":country,"temperature":cur.get("temperature"),"windspeed":cur.get("windspeed"),"weathercode":cur.get("weathercode"),"time":cur.get("time"),"source":"Open-Meteo"}
    except Exception as e: return {"error":str(e)}

@app.on_event("startup")
def startup(): SQLModel.metadata.create_all(engine)

@app.post("/register",status_code=201)
@limiter.limit("5/minute")
def register(request:Request,data:UserCreate):
    if data.role not in ALLOWED_ROLES:
        raise HTTPException(400,"Invalid role")
    with db() as s:
        if s.exec(select(User).where(User.username==data.username)).first():
            raise HTTPException(409,"Username already exists")
        if s.exec(select(User).where(User.email==data.email)).first():
            raise HTTPException(409,"Email already exists")
        u=User(username=data.username,email=data.email,hashed_password=pwd.hash(data.password),full_name=data.full_name,role=data.role)
        s.add(u);s.commit();s.refresh(u);return {"id":u.id,"username":u.username,"role":u.role}

@app.post("/login")
@limiter.limit("5/minute")
def login(request:Request,form:OAuth2PasswordRequestForm=Depends()):
    with db() as s:
        u=s.exec(select(User).where(User.username==form.username)).first()
        if not u or not pwd.verify(form.password,u.hashed_password): raise HTTPException(401,"Invalid credentials")
        if not u.is_active: raise HTTPException(403,"User is inactive")
        return {"access_token":token(u.username),"token_type":"bearer","role":u.role}

@app.post("/documents/upload")
@limiter.limit("10/hour")
async def upload(request:Request,file:UploadFile=File(...),city:str=Form(...),country:str=Form("Kenya"),description:str|None=Form(None),user=Depends(current_user)):
    ext=Path(file.filename).suffix.lower()
    if ext not in ALLOWED: raise HTTPException(400,f"File type not allowed. Allowed: {', '.join(sorted(ALLOWED))}")
    content=await file.read()
    if len(content)>MAX_SIZE: raise HTTPException(400,"File too large. Max size: 5 MB")
    safe=f"{uuid.uuid4().hex}{ext}"; path=UPLOAD_DIR/safe; path.write_bytes(content)
    d=Document(filename=safe,original_filename=file.filename,file_size=len(content),file_type=file.content_type or "application/octet-stream",status="processing",city=city,country=country,description=description,uploader_id=user.id,file_path=str(path))
    with db() as s:
        s.add(d);s.commit();s.refresh(d)
        data=await weather(city,country);d.weather_data=json.dumps(data);d.weather_fetched_at=datetime.utcnow();d.status="enriched" if "error" not in data else "uploaded"
        s.add(d);s.commit();s.refresh(d)
        return {"message":"Document uploaded successfully","document_id":d.id,"filename":d.original_filename,"status":d.status,"weather":data}

@app.get("/documents")
@limiter.limit("30/minute")
def list_documents(request:Request,status:str|None=None,city:str|None=None,user=Depends(current_user)):
    with db() as s:
        q=select(Document)
        if user.role not in {"admin","manager"}: q=q.where(Document.uploader_id==user.id)
        if status:q=q.where(Document.status==status)
        if city:q=q.where(Document.city==city)
        return s.exec(q).all()

@app.get("/documents/{document_id}")
@limiter.limit("30/minute")
def get_document(request:Request,document_id:int,user=Depends(current_user)):
    with db() as s:
        d=s.get(Document,document_id)
        if not d: raise HTTPException(404,"Document not found")
        if user.role not in {"admin","manager"} and d.uploader_id!=user.id: raise HTTPException(403,"Access denied")
        return d

@app.delete("/documents/{document_id}")
def delete_document(document_id:int,user=Depends(current_manager)):
    with db() as s:
        d=s.get(Document,document_id)
        if not d: raise HTTPException(404,"Document not found")
        p=Path(d.file_path)
        if p.exists(): p.unlink()
        s.delete(d);s.commit();return {"message":"Document deleted successfully"}

@app.post("/documents/{document_id}/enrich")
@limiter.limit("5/minute")
async def enrich_document(request:Request,document_id:int,user=Depends(current_manager)):
    """Manually trigger weather enrichment (for documents that failed initial enrichment)."""
    with db() as s:
        d=s.get(Document,document_id)
        if not d: raise HTTPException(404,"Document not found")
        if d.status=="enriched":
            return {"message":"Document already enriched"}
        data=await weather(d.city,d.country)
        if "error" not in data:
            d.weather_data=json.dumps(data)
            d.weather_fetched_at=datetime.utcnow()
            d.status="enriched"
            s.add(d);s.commit()
            return {"message":"Document enriched successfully","weather":data}
        else:
            d.status="failed"
            s.add(d);s.commit()
            raise HTTPException(500,"Failed to enrich document with weather data")

@app.get("/documents/{document_id}/weather")
@limiter.limit("10/minute")
def get_document_weather(request:Request,document_id:int,user=Depends(current_user)):
    """Get the weather data associated with a document."""
    with db() as s:
        d=s.get(Document,document_id)
        if not d: raise HTTPException(404,"Document not found")
        if user.role not in {"admin","manager"} and d.uploader_id!=user.id:
            raise HTTPException(403,"Access denied")
        if not d.weather_data:
            raise HTTPException(404,"No weather data available for this document")
        return {"document_id":d.id,"city":d.city,"country":d.country,"weather":json.loads(d.weather_data)}

@app.get("/health")
def health(): return {"status":"healthy","service":"SendIt"}