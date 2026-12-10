"""'Edit with ChatGPT' on the Mac: the server copies the photo to the clipboard and opens ChatGPT."""
from __future__ import annotations

import subprocess

from conftest import make_client, run_jobs


def test_chatgpt_mac_copies_photo_and_opens_chatgpt(client, app_env, library, monkeypatch):
    app, cfg = app_env
    root, _ = library
    client.post("/api/folders", json={"path": str(root)})
    run_jobs(app, kinds={"scan"})
    img = client.get("/api/images?limit=1").json()["items"][0]

    calls = []
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: calls.append(args) or subprocess.CompletedProcess(args, 0, "", ""))
    monkeypatch.delenv("RG_CHATGPT_EXPORT", raising=False)
    assert client.post(f"/api/images/{img['id']}/chatgpt-mac", json={}).status_code == 403
    assert not calls
    monkeypatch.setenv("RG_CHATGPT_EXPORT", "1")
    r = client.post(f"/api/images/{img['id']}/chatgpt-mac", json={})
    assert r.status_code == 200, r.text
    out = cfg.data_dir / "tmp" / "chatgpt.png"
    assert out.exists() and out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert calls[0][0] == "osascript" and str(out) in calls[0][-1]       # clipboard <- photo
    assert calls[1][0] == "open"                                          # ChatGPT app or chatgpt.com


def test_chatgpt_mac_refused_from_other_devices(client, app_env, library, monkeypatch):
    monkeypatch.setenv("RG_CHATGPT_EXPORT", "1")
    app, _ = app_env
    root, _ = library
    client.post("/api/folders", json={"path": str(root)})
    run_jobs(app, kinds={"scan"})
    img = client.get("/api/images?limit=1").json()["items"][0]
    with make_client(app, ip="192.168.50.77") as phone:
        phone.cookies = client.cookies
        phone.headers["x-csrf-token"] = client.headers["x-csrf-token"]
        r = phone.post(f"/api/images/{img['id']}/chatgpt-mac", json={})
    assert r.status_code in (401, 403)
