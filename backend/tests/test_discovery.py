from __future__ import annotations

import hashlib
import io
import json
from datetime import datetime

import numpy as np
from PIL import Image

from rudra_gallery import claude
from rudra_gallery.discovery import index_discovery, nearby_place, rank_scenes

from conftest import run_jobs


def make_photo(path, year, lat_deg, lon_deg):
    exif = Image.Exif()
    exif[0x0132] = f"{year}:12:09 12:00:00"
    exif[0x8825] = {1: "N", 2: (*lat_deg, 0), 3: "E", 4: (*lon_deg, 0)}
    Image.new("RGB", (64, 48), (70, 100, 140)).save(path, exif=exif)


def test_offline_map_memory_edit_and_claude_boundaries(client, app_env, tmp_path, monkeypatch):
    app, _ = app_env
    st = app.state.rg
    root = tmp_path / "Trip"
    root.mkdir()
    goa, other = root / "private-file.jpg", root / "second.jpg"
    make_photo(goa, 2023, (15, 29), (73, 50))
    make_photo(other, datetime.now().year, (48, 51), (2, 21))
    original_hash = hashlib.sha256(goa.read_bytes()).digest()
    client.post("/api/folders", json={"path": str(root)}).raise_for_status()
    run_jobs(app, kinds={"scan"})
    assert nearby_place(15.49, 73.83).split("|")[-2:] == ["Goa", "India"]
    assert index_discovery(st.db, st.cfg.thumbs_dir, st.worker.clip, lambda: False, lambda: None, lambda *_: None)["places"] == 2
    photo_id = st.db.scalar("SELECT id FROM images WHERE filename='private-file.jpg'")
    other_id = st.db.scalar("SELECT id FROM images WHERE filename='second.jpg'")
    db = st.db
    db.exec("INSERT INTO people(id,name,created_at,updated_at) VALUES(1,'Maa',0,0),(2,'Other',0,0)")
    db.exec("""INSERT INTO faces(id,image_id,model_id,x1,y1,x2,y2,det_score,landmarks,quality,blur,yaw,roll,size_px,created_at,smile)
               VALUES(1,:i,'fake',0,0,32,32,1,'[]',1,0,0,0,32,0,1),
                     (2,:j,'fake',0,0,32,32,1,'[]',1,0,0,0,32,0,0),
                     (3,:j,'fake',0,0,32,32,1,'[]',1,0,0,0,32,0,1)""", i=photo_id, j=other_id)
    db.exec("""INSERT INTO face_assignments VALUES
        (1,1,'confirmed',NULL,NULL,'user',0),(2,1,'confirmed',NULL,NULL,'user',0),(3,2,'confirmed',NULL,NULL,'user',0)""")

    pins = client.get("/api/discovery/map", params={"bounds": "14,72,16,75", "cell": 0.5}).raise_for_status().json()["points"]
    assert len(pins) == 1 and pins[0]["count"] == 1
    photos = client.get("/api/images", params={"geo": ",".join(map(str, pins[0]["bounds"]))}).json()["items"]
    assert [x["id"] for x in photos] == [photo_id]
    assert [p["id"] for p in client.get("/api/images?memory_day=12-09").json()["items"]] == [photo_id]
    assert client.get("/api/images?geo=0,0,NaN,3").status_code == 400
    assert [p["id"] for p in client.get("/api/images?people=1&smile=1").json()["items"]] == [photo_id]

    edit_route = f"/api/images/{photo_id}/edited-copy"
    edited = client.post(edit_route, json={"brightness": 1.4, "rotation": 90}).raise_for_status()
    im = Image.open(io.BytesIO(edited.content))
    assert im.format == "JPEG" and len(im.getexif()) == 0 and im.getpixel((0, 0))[0] > 70
    assert im.size == (48, 64) and client.get(f"/api/images/{photo_id}").json()["rotation"] == 0
    assert client.post(edit_route, json={"rotation": 45}).status_code == 422
    assert hashlib.sha256(goa.read_bytes()).digest() == original_hash

    calls = []
    outputs = iter([{"person": "mother", "place": "Goa", "year": 2023, "expression": "smile"},
                    {"title": "Goa, 2023", "story": "The album holds one photo of Maa in Goa."}])

    class FakeHTTPS:
        def __init__(self, host, **_):
            assert host == "api.anthropic.com"

        def request(self, method, path, payload, headers):
            assert (method, path) == ("POST", "/v1/messages")
            assert headers["x-api-key"] == "test-key"
            calls.append(json.loads(payload))

        def getresponse(self):
            result = {"content": [{"type": "text", "text": json.dumps(next(outputs))}], "stop_reason": "end_turn"}
            response = io.BytesIO(json.dumps(result).encode())
            response.status = 200
            return response

        def close(self):
            pass

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(claude.http.client, "HTTPSConnection", FakeHTTPS)
    query = "2023 mein Goa mein maa ke saath hasti hui photos"
    route = "/api/discovery/interpret"
    assert client.post(route, json={"query": query}).status_code == 422 and not calls
    filters = client.post(route, json={"query": query, "consent": True}).raise_for_status().json()["filters"]
    assert calls[0]["messages"] == [{"role": "user", "content": query}]
    assert filters["people"] == [1]
    filters.update(people="1", smile="1")
    assert [p["id"] for p in client.get("/api/images", params=filters).json()["items"]] == [photo_id]

    album = client.post("/api/albums", json={"name": "Private name", "image_ids": [photo_id]}).raise_for_status().json()
    story_route = f"/api/discovery/albums/{album['id']}/story"
    preview = client.get(story_route).raise_for_status().json()
    assert preview["metadata"] == {"photo_count": 1, "first_date": "2023-12-09", "last_date": "2023-12-09",
                                   "places": ["Taleigao, Goa, India"], "people": ["Maa"]}
    assert client.post(story_route, json={"preview_key": "0" * 64, "consent": True}).status_code == 409
    response = client.post(story_route, json={"preview_key": preview["preview_key"], "consent": True})
    assert response.raise_for_status().json()["title"] == "Goa, 2023"
    assert len(calls) == 2
    assert json.loads(calls[1]["messages"][0]["content"]) == preview["metadata"]
    assert "Private name" not in json.dumps(calls) and "private-file.jpg" not in json.dumps(calls)


def test_semantic_ranking_and_pagination(client, app_env, tmp_path):
    app, _ = app_env
    st = app.state.rg
    root = tmp_path / "Index"
    root.mkdir()
    for n in range(3):
        make_photo(root / f"photo-{n}.jpg", 2023, (15, 29), (73, 50))
    client.post("/api/folders", json={"path": str(root)}).raise_for_status()
    run_jobs(app, kinds={"scan"})
    db = st.db
    ids = [r["id"] for r in db.all("SELECT id FROM images ORDER BY id")]
    query = np.zeros(512, dtype=np.float32)
    query[0] = 1
    for image_id, relevance in zip(ids, (0.3, 0.8, 0.6)):
        db.exec("""INSERT INTO scene_embeddings SELECT id,sha256,:vec FROM images WHERE id=:id""",
                id=image_id, vec=(query * relevance).astype("<f2").tobytes())
    rank = rank_scenes(db, query)
    assert rank == [ids[1], ids[2], ids[0]]
    params = {"sort": "relevance", "ids": ",".join(map(str, rank)), "limit": 1}
    first = client.get("/api/images", params=params).json()
    assert first["items"][0]["id"] == ids[1]
    assert client.get("/api/images", params={**params, "cursor": first["next_cursor"]}).json()["items"][0]["id"] == ids[2]
    db.exec("UPDATE images SET sha256='changed' WHERE id=:i", i=ids[2])
    assert rank_scenes(db, query) == [ids[1], ids[0]]
