from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.errors import ApiError
from app.session.manager import SessionManager
from app.validation import parse_body, validate_event

app = FastAPI(title="Night Watch")
manager = SessionManager()


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request):
    try:
        event = parse_body(await request.body())
        validate_event(event)
        status, body = await manager.handle(event)
    except ApiError as e:
        return JSONResponse({"error": e.code}, status_code=e.status)
    return JSONResponse(body, status_code=status)
