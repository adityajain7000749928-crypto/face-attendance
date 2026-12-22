import os, io, base64, random, secrets, sqlite3, threading
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import cv2, httpx, numpy as np, onnxruntime as ort
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Depends
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from openpyxl import Workbook
from pydantic import BaseModel, Field

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")
KEY = os.getenv("ADMIN_KEY", "").strip().strip(chr(34))
ZONE = ZoneInfo(os.getenv("TIMEZONE", "Asia/Kolkata"))
MATCH = float(os.getenv("MATCH_THRESHOLD", "0.40"))

def model(folder, name):
    path = BASE / "models" / name
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        r = httpx.get(f"https://github.com/opencv/opencv_zoo/raw/main/models/{folder}/{name}", follow_redirects=True, timeout=300)
        r.raise_for_status()
        path.write_bytes(r.content)
    return str(path)

detector = cv2.FaceDetectorYN.create(model("face_detection_yunet", "face_detection_yunet_2023mar.onnx"), "", (320, 320), 0.8)
recognizer = cv2.FaceRecognizerSF.create(model("face_recognition_sface", "face_recognition_sface_2021dec.onnx"), "")
lock = threading.Lock()

def spoof_model():
    path = BASE / "models" / "antispoof.onnx"
    if not path.exists():
        r = httpx.get("https://raw.githubusercontent.com/facenox/face-antispoof-onnx/2f8dd93dd0fd9d120f08e83d9020719f67ffdb68/models/best_model_quantized.onnx", follow_redirects=True, timeout=120)
        r.raise_for_status()
        path.write_bytes(r.content)
    return ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])

spoof = spoof_model()

def is_real(img, f):
    x, y, w, h = f[:4]
    side = int(max(w, h) * 1.5)
    left, top = int(x + w / 2 - side / 2), int(y + h / 2 - side / 2)
    pad = cv2.copyMakeBorder(img, side, side, side, side, cv2.BORDER_REFLECT_101)
    crop = pad[top + side:top + 2 * side, left + side:left + 2 * side]
    crop = cv2.cvtColor(cv2.resize(crop, (128, 128)), cv2.COLOR_BGR2RGB)
    out = spoof.run(None, {spoof.get_inputs()[0].name: crop.transpose(2, 0, 1)[None].astype(np.float32) / 255})[0][0]
    return bool(out[0] >= out[1])

def db():
    c = sqlite3.connect(BASE / "attendance.db")
    c.execute("create table if not exists students(roll text primary key, name text, emb blob)")
    c.execute("create table if not exists marks(roll text, day text, session text, time text, method text, unique(roll, day, session))")
    return c

def auth(x_key: str = Header("")):
    if not KEY or not secrets.compare_digest(x_key.encode(), KEY.encode()):
        raise HTTPException(401, "Wrong teacher key" if KEY else "ADMIN_KEY is not set on the server")

app = FastAPI(title="Face Attendance", dependencies=[])

def decode(data):
    try:
        raw = base64.b64decode(data.split(",")[-1])
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        img = None
    if img is None: raise HTTPException(400, "Image could not be read")
    return img

def faces(img):
    with lock:
        detector.setInputSize((img.shape[1], img.shape[0]))
        found = detector.detect(img)[1]
        out = []
        for f in (found if found is not None else []):
            e = recognizer.feature(recognizer.alignCrop(img, f)).flatten()
            out.append((f, e / np.linalg.norm(e)))
    return out

def one(img):
    f = faces(img)
    if len(f) != 1: raise HTTPException(400, f"Need exactly one face, found {len(f)}")
    return f[0]

def match(emb, known):
    best = max(known, key=lambda k: float(emb @ k[2]), default=None)
    return best if best and float(emb @ best[2]) >= MATCH else None

def known(c):
    return [(r, n, np.frombuffer(e, np.float32)) for r, n, e in c.execute("select * from students")]

def mark(c, roll, session, method):
    now = datetime.now(ZONE)
    cur = c.execute("insert or ignore into marks values(?,?,?,?,?)",
                    (roll, now.strftime("%Y-%m-%d"), session, now.strftime("%H:%M:%S"), method))
    c.commit()
    return cur.rowcount == 1

class Student(BaseModel):
    roll: str = Field(min_length=1)
    name: str = Field(min_length=1)
    image: str

@app.post("/api/students", dependencies=[Depends(auth)])
def register(s: Student):
    _, emb = one(decode(s.image))
    c = db()
    dup = match(emb, known(c))
    if dup: raise HTTPException(400, f"This face is already registered as {dup[1]} ({dup[0]})")
    try:
        c.execute("insert into students values(?,?,?)", (s.roll, s.name, emb.astype(np.float32).tobytes()))
    except sqlite3.IntegrityError:
        raise HTTPException(400, "Roll number already exists")
    c.commit()
    return {"message": f"Registered {s.name}"}

streak = {}  # (session, roll) -> (count, last seen)

def recognise(img, session, method, c, people):
    boxes = []
    for f, e in faces(img):
        x, y, w, h = (int(v) for v in f[:4])
        who = match(e, people)
        if w < 60: status, label = "unknown", "Come closer"
        elif not is_real(img, f): status, label = "fake", "Photo or screen"
        elif not who: status, label = "unknown", "Not registered"
        else:
            roll, label = who[0], who[1]
            now = datetime.now(ZONE)
            n, last = streak.get((session, roll), (0, now))
            n = n + 1 if (now - last).total_seconds() < 15 else 1
            streak[(session, roll)] = (n, now)
            status = "checking"
            if n >= 3:
                mark(c, roll, session, method)
                status = "present"
        boxes.append({"x": x, "y": y, "w": w, "h": h, "label": label, "status": status})
    return boxes

class Frame(BaseModel):
    session: str = Field(min_length=1)
    image: str

@app.post("/api/scan", dependencies=[Depends(auth)])
def scan(x: Frame):
    c = db()
    return {"boxes": recognise(decode(x.image), x.session, "Camera", c, known(c))}

@app.get("/api/present", dependencies=[Depends(auth)])
def present(session: str):
    q = "select s.roll, s.name, m.time from marks m join students s on s.roll=m.roll where m.session=? and m.day=? order by m.time desc"
    rows = db().execute(q, (session, datetime.now(ZONE).strftime("%Y-%m-%d")))
    return [{"roll": r, "name": n, "time": t} for r, n, t in rows]

class Cctv(BaseModel):
    session: str = Field(min_length=1)
    url: str

@app.post("/api/cctv", dependencies=[Depends(auth)])
def cctv(x: Cctv):
    if not x.url.startswith("rtsp://"): raise HTTPException(400, "Enter an rtsp:// camera address")
    cap, frames = cv2.VideoCapture(x.url), []
    for i in range(60):
        ok, frame = cap.read()
        if not ok: break
        if i % 15 == 0: frames.append(frame)
    cap.release()
    if not frames: raise HTTPException(502, "Could not read the camera")
    c = db()
    people = known(c)
    for frame in frames: recognise(frame, x.session, "CCTV", c, people)
    done = present(x.session)
    return {"message": f"CCTV scan done. Present now: {len(done)}"}
@app.get("/api/report", dependencies=[Depends(auth)])
def report(session: str, day: str = ""):
    day = day or datetime.now(ZONE).strftime("%Y-%m-%d")
    wb = Workbook()
    ws = wb.active
    ws.append(["Roll", "Name", "Status", "Date", "Time", "Method", "Session"])
    q = "select s.roll, s.name, m.time, m.method from students s left join marks m on m.roll=s.roll and m.day=? and m.session=? order by s.roll"
    for roll, name, time, method in db().execute(q, (day, session)):
        row = [roll, name, "Present" if time else "Absent", day, time or "", method or "", session]
        ws.append(row)
        for cell in ws[ws.max_row]: cell.data_type = "s"  # never run text as a formula
    for col in "ABCDEFG": ws.column_dimensions[col].width = 18
    buf = io.BytesIO(); wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

@app.get("/api/students", dependencies=[Depends(auth)])
def students():
    return [{"roll": r, "name": n} for r, n in db().execute("select roll, name from students order by roll")]

@app.delete("/api/students/{roll:path}", dependencies=[Depends(auth)])
def remove_student(roll: str):
    c = db()
    c.execute("delete from marks where roll=?", (roll,))
    c.execute("delete from students where roll=?", (roll,))
    c.commit()
    return {"message": "Student and attendance records deleted"}

@app.get("/api/summary", dependencies=[Depends(auth)])
def summary(session: str, day: str = ""):
    day = day or datetime.now(ZONE).strftime("%Y-%m-%d")
    q = "select s.roll, s.name, m.time from students s left join marks m on m.roll=s.roll and m.day=? and m.session=? order by s.roll"
    return [{"roll": r, "name": n, "time": t} for r, n, t in db().execute(q, (day, session))]

app.mount("/", StaticFiles(directory=BASE.parent / "frontend", html=True))
