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


def publish(path, manifest, files=None, description=""):
    if not isinstance(description, str) or len(description) > 500:
        raise ValueError("description exceeds 500 characters")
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
        if description:
            db.execute("INSERT INTO release_notes VALUES (?,?,?)", (theme_id, version, description))
        return snapshot(db)


def visibility(path, theme_id, listed):
    with writer(path) as db:
        if not db.execute("UPDATE themes SET listed=? WHERE id=? AND listed<>?",
                          (listed, theme_id, listed)).rowcount:
            raise ValueError("unknown theme or unchanged visibility")
        return snapshot(db)


def font_items(db, include_hidden=False):
    query = """SELECT f.sha256,f.title,f.author,f.license,length(a.bytes),f.revision,f.listed
               FROM font_shelf f JOIN assets a USING(sha256)
               WHERE f.listed=1 OR ? ORDER BY f.title,f.sha256"""
    return [dict(sha256=d, title=t, author=a, license=l, size=n, revision=r, listed=bool(v))
            for d, t, a, l, n, r, v in db.execute(query, (include_hidden,))]


def font_catalog(db):
    items = font_items(db)
    data = encode(dict(product=PRODUCT, schemaVersion=1, items=items))
    if len(items) > 500 or len(data) > MAX_BYTES:
        raise ValueError("font catalog exceeds client limits")
    return data


def publish_font(target, data, title, author, license_text):
    """A new face has a new digest. Never replace bytes underneath a published design."""
    for text, limit in ((title, 80), (author, 80), (license_text, 240)):
        if not text.strip() or len(text) > limit or not text.isprintable():
            raise ValueError("invalid title, author or redistribution license")
    if not 12 <= len(data) <= 16 * MAX_BYTES or data[:4] not in (b"OTTO", b"\x00\x01\x00\x00"):
        raise ValueError("expected a single TTF or OTF file up to 16 MiB")
    count = int.from_bytes(data[4:6], "big")
    if not 1 <= count <= 256 or 12+16*count > len(data):
        raise ValueError("invalid OpenType directory")
    tables = set()
    for i in range(12, 12+16*count, 16):
        start, size = (int.from_bytes(data[j:j+4], "big") for j in (i+8, i+12))
        if start + size > len(data):
            raise ValueError("invalid OpenType table")
        if size:
            tables.add(data[i:i+4])
    if not {b"cmap", b"head", b"name"} <= tables:
        raise ValueError("incomplete OpenType font")
    digest = hashlib.sha256(data).hexdigest()
    with writer(target) as db:
        if db.execute("SELECT 1 FROM font_shelf WHERE sha256=?", (digest,)).fetchone():
            raise ValueError("font already exists")
        db.execute("INSERT OR IGNORE INTO assets VALUES (?,?)", (digest, data))
        db.execute("INSERT INTO font_shelf(sha256,title,author,license,listed) VALUES(?,?,?,?,1)",
                   (digest, title.strip(), author.strip(), license_text.strip()))
        font_catalog(db)
    return digest


def font_visibility(target, digest, listed, revision):
    with writer(target) as db:
        if not db.execute("""UPDATE font_shelf SET listed=?,revision=revision+1
                             WHERE sha256=? AND listed<>? AND revision=?""",
                          (listed, digest, listed, revision)).rowcount:
            raise ValueError("unknown font or stale revision")
        font_catalog(db)


def detailed_catalog(db):
    """Join immutable release metadata without duplicating full documents in the feed."""
    payload = json.loads(db.execute("SELECT body FROM catalog").fetchone()[0])
    payload["schemaVersion"] = 2
    for item in payload["items"]:
        m = item["manifest"]
        date, doc, summary = db.execute("""
            SELECT date(r.published_at,'+8 hours'), d.document, s.description
            FROM releases r LEFT JOIN design_releases d USING(id,version)
            LEFT JOIN release_notes s USING(id,version)
            WHERE r.id=? AND r.version=?""", (m["id"], m["version"])).fetchone()
        design = json.loads(doc) if doc else {}
        resources = design.get("resources", {})
        sizes = {a["sha256"]: a["size"] for a in item["assets"].values()}
        sizes.update({digest: a["size"] for digest, a in resources.items()})
        fonts = {a["sha256"] for k,a in item["assets"].items() if k.startswith("font.")}
        fonts.update(k for k,a in resources.items() if a["mime"].startswith("font/"))
        item["details"] = dict(description=design.get("description", summary or ""),
                               updated=date, bytes=len(encode(m))+len(doc or b"")+sum(sizes.values()),
                               fonts=len(fonts), design=hashlib.sha256(doc).hexdigest() if doc else "")
    return encode(payload)


def api(path):
    def application(env, respond):
        def reply(status, data=b"", headers=()):
            respond(status, list(headers) + [("Content-Length", str(len(data)))])
            return [data] if env["REQUEST_METHOD"] == "GET" else []

        if env["REQUEST_METHOD"] not in ("GET", "HEAD"):
            return reply("405 Method Not Allowed", headers=[("Allow", "GET, HEAD")])
        name = env["PATH_INFO"]
        with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if name == "/v1/fonts":
                data = font_catalog(db)
                etag = '"' + hashlib.sha256(data).hexdigest() + '"'
                headers = [("ETag", etag), ("Cache-Control", "no-cache")]
                tags = [tag.strip().removeprefix("W/") for tag in env.get("HTTP_IF_NONE_MATCH", "").split(",")]
                if "*" in tags or etag in tags:
                    respond("304 Not Modified", headers)
                    return []
                return reply("200 OK", data, headers + [("Content-Type", "application/json; charset=utf-8")])
            if name in ("/v1/catalog", "/v2/catalog"):
                detailed = name == "/v2/catalog"
                db.execute("BEGIN")
                revision = db.execute("SELECT revision FROM catalog WHERE product=?", (PRODUCT,)).fetchone()[0]
                etag = f'"{PRODUCT}-{revision}"'
                if detailed:
                    etag = f'"{PRODUCT}-v2-{revision}"'
                tags = [tag.strip().removeprefix("W/") for tag in env.get("HTTP_IF_NONE_MATCH", "").split(",")]
                headers = [("ETag", etag), ("Cache-Control", "no-cache")]
                if etag in tags or "*" in tags:
                    respond("304 Not Modified", headers)
                    return []
                data = detailed_catalog(db) if detailed else db.execute("SELECT body FROM catalog").fetchone()[0]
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
    upload.add_argument("--description", default="")
    upload.add_argument("--asset", action="append", default=[], metavar="SLOT=FILE")
    for name in ("withdraw", "relist"):
        commands.add_parser(name).add_argument("id")
    font = commands.add_parser("publish-font")
    font.add_argument("file", type=Path)
    for field in ("title", "author", "license"):
        font.add_argument("--" + field, required=True)
    for name in ("withdraw-font", "relist-font"):
        toggle = commands.add_parser(name)
        toggle.add_argument("digest")
        toggle.add_argument("revision", type=int)
    args = parser.parse_args()
    initialize(args.db)
    if args.command == "serve":
        with make_server("127.0.0.1", args.port, api(args.db)) as http:
            print(f"Serving {PRODUCT} at http://127.0.0.1:{args.port}", flush=True)
            http.serve_forever()
    elif args.command == "publish-font":
        with args.file.open("rb") as stream:
            data = stream.read(16 * MAX_BYTES + 1)
        print(publish_font(args.db, data, args.title, args.author, args.license))
    elif args.command in ("withdraw-font", "relist-font"):
        font_visibility(args.db, args.digest, args.command == "relist-font", args.revision)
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
        print("revision", publish(args.db, data, files, args.description))
    elif args.command != "init":
        print("revision", visibility(args.db, args.id, args.command == "relist"))


if __name__ == "__main__":
    main()
