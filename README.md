# AI Face Attendance System
Face recognition attendance using OpenCV YuNet (detection) and SFace (recognition): hands-free live scan with face boxes and passive anti-spoofing (facenox/face-antispoof-onnx, Apache-2.0), CCTV (RTSP), Excel present/absent report.

## Run
    cd backend
    python3 -m venv venv
    source venv/bin/activate
    python -m pip install -r requirements.txt
    cp .env.example .env
    python -m uvicorn main:app --reload
Open http://localhost:8000. Models download on the first run.

## Limits
- Anti-spoofing is automatic but not bank-grade; test it with a printed photo and a phone screen.
- Distant or CCTV faces may be read wrongly, so a teacher should check the list.
- Face data is sensitive: register students only with their consent.
