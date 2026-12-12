PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS catalog (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    product TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision >= 0),
    body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS releases (
    id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    manifest BLOB NOT NULL,
    assets BLOB NOT NULL,
    published_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id, version)
);
CREATE TABLE IF NOT EXISTS themes (
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    renderer TEXT NOT NULL,
    listed INTEGER NOT NULL CHECK (listed IN (0,1)),
    FOREIGN KEY (id, version) REFERENCES releases(id, version)
);
CREATE TABLE IF NOT EXISTS assets (
    sha256 TEXT PRIMARY KEY CHECK (length(sha256) = 64),
    bytes BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS design_releases (
    id TEXT NOT NULL, version INTEGER NOT NULL, document BLOB NOT NULL,
    PRIMARY KEY(id,version),
    FOREIGN KEY(id,version) REFERENCES releases(id,version)
);
