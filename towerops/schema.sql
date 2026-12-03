PRAGMA foreign_keys=ON;
CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL CHECK(json_valid(value)));
CREATE TABLE commands (
 seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, route TEXT NOT NULL,
 accepted TEXT NOT NULL, request TEXT NOT NULL CHECK(json_valid(request)),
 result TEXT CHECK(result IS NULL OR json_valid(result))
);
CREATE TABLE facts (
 seq INTEGER NOT NULL REFERENCES commands(seq), ordinal INTEGER NOT NULL,
 kind TEXT NOT NULL, id TEXT NOT NULL, body TEXT NOT NULL CHECK(json_valid(body)),
 PRIMARY KEY(seq, ordinal)
);
CREATE INDEX fact_history ON facts(kind,id,seq);
CREATE TABLE projection (
 kind TEXT NOT NULL, id TEXT NOT NULL, seq INTEGER NOT NULL REFERENCES commands(seq),
 body TEXT NOT NULL CHECK(json_valid(body)), PRIMARY KEY(kind,id)
);
PRAGMA user_version=1;
