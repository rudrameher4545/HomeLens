from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from .. import security
from ..app import client_ip, get_state

router = APIRouter(prefix="/api/auth")


class SetupIn(BaseModel):
    password: str
    username: str = "owner"


class LoginIn(BaseModel):
    password: str


class ChangePwIn(BaseModel):
    current: str
    new: str


def _set_cookie(resp: Response, st, token: str) -> None:
    resp.set_cookie(security.SESSION_COOKIE, token, max_age=st.cfg.session_hours * 3600, httponly=True,
                    samesite="strict", secure=st.cfg.secure_cookies, path="/")


@router.get("/status")
def status(request: Request):
    st = get_state(request)
    has_user = bool(st.db.scalar("SELECT COUNT(*) FROM users"))
    sess = security.get_session(st.db, request.cookies.get(security.SESSION_COOKIE))
    return {
        "setup_required": not has_user,
        "authenticated": bool(sess),
        "csrf": sess["csrf"] if sess else None,
        "loopback": security.is_loopback(client_ip(request)),
        "https": st.cfg.https_enabled,
    }


@router.post("/setup")
def setup(body: SetupIn, request: Request, response: Response):
    st = get_state(request)
    ip = client_ip(request)
    if not (security.is_loopback(ip)):
        raise HTTPException(403, "First-run setup is only allowed from the Mac itself (localhost).")
    try:
        security.validate_new_password(body.password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    with st.db.tx() as c:
        from sqlalchemy import text
        if c.execute(text("SELECT COUNT(*) FROM users")).scalar():
            raise HTTPException(409, "Already set up.")
        r = c.execute(text("INSERT INTO users(username,password_hash,created_at) VALUES(:u,:h,:t)"),
                      {"u": body.username[:64] or "owner", "h": security.hash_password(body.password), "t": time.time()})
        uid = r.lastrowid
    st.db.audit("auth.setup", ip=ip)
    token, csrf = security.create_session(st.db, uid, st.cfg.session_hours, ip, request.headers.get("user-agent"))
    _set_cookie(response, st, token)
    return {"ok": True, "csrf": csrf}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response):
    st = get_state(request)
    ip = client_ip(request)
    if not st.login_limiter.allow(ip):
        raise HTTPException(429, "Too many attempts. Try again in a few minutes.")
    user = st.db.one("SELECT * FROM users ORDER BY id LIMIT 1")
    if not user or not security.verify_password(user["password_hash"], body.password):
        st.db.audit("auth.login_failed", ip=ip)
        time.sleep(0.3)
        raise HTTPException(401, "Incorrect password.")
    st.login_limiter.reset(ip)
    token, csrf = security.create_session(st.db, user["id"], st.cfg.session_hours, ip, request.headers.get("user-agent"))
    _set_cookie(response, st, token)
    st.db.audit("auth.login", ip=ip)
    return {"ok": True, "csrf": csrf}


@router.post("/logout")
def logout(request: Request, response: Response):
    st = get_state(request)
    security.delete_session(st.db, request.cookies.get(security.SESSION_COOKIE))
    response.delete_cookie(security.SESSION_COOKIE, path="/")
    response.headers["Clear-Site-Data"] = '"cache", "storage"'
    return {"ok": True}


@router.post("/password")
def change_password(body: ChangePwIn, request: Request, response: Response):
    st = get_state(request)
    user = st.db.one("SELECT * FROM users ORDER BY id LIMIT 1")
    if not security.verify_password(user["password_hash"], body.current):
        raise HTTPException(401, "Current password is incorrect.")
    try:
        security.validate_new_password(body.new)
    except ValueError as e:
        raise HTTPException(400, str(e))
    st.db.exec("UPDATE users SET password_hash=:h WHERE id=:i", h=security.hash_password(body.new), i=user["id"])
    security.delete_all_sessions(st.db)  # sign out every device
    ip = client_ip(request)
    token, csrf = security.create_session(st.db, user["id"], st.cfg.session_hours, ip, request.headers.get("user-agent"))
    _set_cookie(response, st, token)
    st.db.audit("auth.password_changed", ip=ip)
    return {"ok": True, "csrf": csrf}
