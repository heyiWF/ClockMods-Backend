"""Read-only WSGI API and local publication CLI. Python >= 3.11."""
import argparse
import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from wsgiref.simple_server import make_server

if __package__:
    from .contract import PRODUCT, validate
else:
    from contract import PRODUCT, validate

DB = os.getenv("THEME_DB", f"{PRODUCT}.sqlite3")
MAX_BYTES = 1024 * 1024


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate JSON property")
    return data


def initialize(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
        empty = encode(dict(product=PRODUCT, revision=0, schemaVersion=1, items=[]))
        db.execute("INSERT OR IGNORE INTO catalog VALUES (1, ?, 0, ?)", (PRODUCT, empty))
        if db.execute("SELECT product FROM catalog").fetchone()[0] != PRODUCT:
            raise ValueError("database belongs to a different app")


def snapshot(db):
    rows = db.execute("""
        SELECT r.manifest, r.assets, t.listed FROM themes t
        JOIN releases r ON r.id=t.id AND r.version=t.version ORDER BY t.id
    """)
    items = [dict(manifest=json.loads(m), assets=json.loads(a), listed=bool(visible))
             for m, a, visible in rows]
    revision = db.execute("SELECT revision FROM catalog").fetchone()[0] + 1
    body = encode(dict(product=PRODUCT, revision=revision, schemaVersion=1, items=items))
    if len(items) > 200 or len(body) > MAX_BYTES or revision > 2147483647:
        raise ValueError("catalog exceeds client limits")
    db.execute("UPDATE catalog SET revision=?, body=?", (revision, body))
    return revision


@contextmanager
def writer(target):
    """Join a caller's transaction so a review and its publication commit together."""
    if isinstance(target, sqlite3.Connection):
        if not target.in_transaction:
            raise ValueError("expected an active write transaction")
        db = target
        if db.execute("SELECT product FROM catalog").fetchone()[0] != PRODUCT:
            raise ValueError("wrong database")
        yield db
        return
    with closing(sqlite3.connect(target, timeout=15)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT product FROM catalog").fetchone()[0] != PRODUCT:
            raise ValueError("wrong database")
        yield db


def inspect_package(manifest, files=None):
    files = files or {}
    slots = validate(manifest)
    if set(files) != set(slots):
        raise ValueError(f"expected asset slots {sorted(slots)}")
    if len(encode(manifest)) > 32768:
        raise ValueError("manifest too large")
    metadata = {}
    for key, data in files.items():
        if not 0 < len(data) <= slots[key]:
            raise ValueError(f"invalid size for {key}")
        if key.startswith("font.") and data[:4] not in (b"OTTO", b"\x00\x01\x00\x00"):
            raise ValueError("expected TTF/OTF font")
        if key == "image" and not (data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))
                                   or (data.startswith(b"RIFF") and data[8:12] == b"WEBP")):
            raise ValueError("expected PNG, JPEG or WebP")
        metadata[key] = dict(size=len(data), sha256=hashlib.sha256(data).hexdigest())
    if sum(len(data) for key, data in files.items() if key.startswith("font.")) > 32 * MAX_BYTES:
        raise ValueError("font budget exceeded")

    return metadata


def publish(path, manifest, files=None):
    files = files or {}
    metadata = inspect_package(manifest, files)
    theme_id, version = manifest["id"], manifest["version"]
    with writer(path) as db:
        old = db.execute("SELECT version, renderer FROM themes WHERE id=?", (theme_id,)).fetchone()
        if old and (old[0] >= version or old[1] != manifest["renderer"]):
            raise ValueError("increase version and retain the renderer")
        for key, data in files.items():
            db.execute("INSERT OR IGNORE INTO assets VALUES (?, ?)", (metadata[key]["sha256"], data))
        db.execute("INSERT INTO releases(id,version,manifest,assets) VALUES (?,?,?,?)",
                   (theme_id, version, encode(manifest), encode(metadata)))
        db.execute("""INSERT INTO themes(id,version,renderer,listed) VALUES(?,?,?,1)
                      ON CONFLICT(id) DO UPDATE SET version=excluded.version, listed=1""",
                   (theme_id, version, manifest["renderer"]))
        return snapshot(db)


def visibility(path, theme_id, listed):
    with writer(path) as db:
        if not db.execute("UPDATE themes SET listed=? WHERE id=? AND listed<>?",
                          (listed, theme_id, listed)).rowcount:
            raise ValueError("unknown theme or unchanged visibility")
        return snapshot(db)


def api(path):
    def application(env, respond):
        def reply(status, data=b"", headers=()):
            respond(status, list(headers) + [("Content-Length", str(len(data)))])
            return [data] if env["REQUEST_METHOD"] == "GET" else []

        if env["REQUEST_METHOD"] not in ("GET", "HEAD"):
            return reply("405 Method Not Allowed", headers=[("Allow", "GET, HEAD")])
        name = env["PATH_INFO"]
        with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if name == "/v1/catalog":
                db.execute("BEGIN")
                revision = db.execute("SELECT revision FROM catalog WHERE product=?", (PRODUCT,)).fetchone()[0]
                etag = f'"{PRODUCT}-{revision}"'
                tags = [tag.strip().removeprefix("W/") for tag in env.get("HTTP_IF_NONE_MATCH", "").split(",")]
                headers = [("ETag", etag), ("Cache-Control", "no-cache")]
                if etag in tags or "*" in tags:
                    respond("304 Not Modified", headers)
                    return []
                data = db.execute("SELECT body FROM catalog").fetchone()[0]
                return reply("200 OK", data, headers + [("Content-Type", "application/json; charset=utf-8")])
            design = re.fullmatch(r"/v1/designs/([a-z0-9.-]{1,120})/([1-9][0-9]{0,9})", name)
            if design:
                row = db.execute("""SELECT d.document FROM design_releases d JOIN themes t
                    ON t.id=d.id AND t.version=d.version
                    WHERE t.listed=1 AND d.id=? AND d.version=?""", design.groups()).fetchone()
                if not row:
                    return reply("404 Not Found", headers=[("Cache-Control", "no-store")])
                etag = '"' + hashlib.sha256(row[0]).hexdigest() + '"'
                headers = [("ETag", etag), ("Cache-Control", "no-cache")]
                tags = [t.strip().removeprefix("W/") for t in env.get("HTTP_IF_NONE_MATCH", "").split(",")]
                if etag in tags or "*" in tags:
                    respond("304 Not Modified", headers)
                    return []
                return reply("200 OK", row[0], headers + [("Content-Type", "application/json; charset=utf-8")])
            match = re.fullmatch(r"/v1/assets/([a-f0-9]{64})", name)
            if match:
                row = db.execute("SELECT bytes FROM assets WHERE sha256=?", (match[1],)).fetchone()
                if row:
                    return reply("200 OK", row[0], [("Content-Type", "application/octet-stream"),
                        ("Cache-Control", "public, max-age=31536000, immutable"),
                        ("X-Content-Type-Options", "nosniff")])
        return reply("404 Not Found")
    return application


application = api(DB)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=DB)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    server = commands.add_parser("serve")
    server.add_argument("--port", type=int, default=8765)
    upload = commands.add_parser("publish")
    upload.add_argument("manifest", type=Path)
    upload.add_argument("--asset", action="append", default=[], metavar="SLOT=FILE")
    for name in ("withdraw", "relist"):
        commands.add_parser(name).add_argument("id")
    args = parser.parse_args()
    initialize(args.db)
    if args.command == "serve":
        with make_server("127.0.0.1", args.port, api(args.db)) as http:
            print(f"Serving {PRODUCT} at http://127.0.0.1:{args.port}", flush=True)
            http.serve_forever()
    elif args.command == "publish":
        if args.manifest.stat().st_size > 32768:
            parser.error("manifest exceeds 32 KiB")
        data = json.loads(args.manifest.read_text(encoding="utf-8"), object_pairs_hook=unique)
        slots = validate(data)
        files = {}
        for spec in args.asset:
            key, _, path = spec.partition("=")
            if key not in slots or key in files or Path(path).stat().st_size > slots[key]:
                parser.error(f"invalid asset {key}")
            with open(path, "rb") as file:
                files[key] = file.read(slots[key] + 1)
        print("revision", publish(args.db, data, files))
    elif args.command != "init":
        print("revision", visibility(args.db, args.id, args.command == "relist"))


if __name__ == "__main__":
    main()
