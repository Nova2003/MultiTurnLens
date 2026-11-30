import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from multiturnlens_core import workspaces

ROOT = Path(__file__).resolve().parents[1]


def workspace_env(name, default=None):
    """Recognize settings from workspaces created before the rename."""
    return os.environ.get(name, os.environ.get(name.replace("MULTITURNLENS_", "AGENTLENS_", 1), default))


def dbpath():
    if workspaces.origin():
        folder = workspaces.current.get()
        if folder is None:
            raise RuntimeError("缺少访客工作区")
        return folder / "workspace.sqlite"
    configured = workspace_env("MULTITURNLENS_DB")
    if configured:
        return Path(configured)
    current = ROOT / "runtime" / "multiturnlens.sqlite"
    legacy = current.with_name("agentlens.sqlite")
    return legacy if legacy.exists() and not current.exists() else current


@contextmanager
def db():
    path = dbpath()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init():
    with db() as c:
        c.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS product_versions(product_id TEXT,revision INTEGER,body TEXT NOT NULL,secret_id TEXT NOT NULL,PRIMARY KEY(product_id,revision));
        CREATE TABLE IF NOT EXISTS product_deliveries(id TEXT PRIMARY KEY,output TEXT);
        CREATE TABLE IF NOT EXISTS scenarios(id TEXT PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS deleted_projects(project TEXT PRIMARY KEY);
        INSERT OR IGNORE INTO projects VALUES ('travel','旅行 Agent 实验室');
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,project TEXT,config TEXT,cases TEXT,status TEXT,created TEXT, error TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS traces(run TEXT, idx INTEGER, body TEXT,PRIMARY KEY(run,idx));
        CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY, run TEXT, role TEXT, model TEXT, reservation REAL, cost REAL, usage TEXT,request TEXT,response TEXT,status TEXT);
        CREATE TABLE IF NOT EXISTS reviews(run TEXT,idx INTEGER,turn INTEGER,label TEXT,note TEXT,reviewer TEXT,PRIMARY KEY(run,idx,turn));
        CREATE TABLE IF NOT EXISTS annotations(id TEXT PRIMARY KEY,body TEXT);
        """)
        c.executescript("""
        CREATE TABLE IF NOT EXISTS project_products(project TEXT, product_id TEXT UNIQUE NOT NULL, PRIMARY KEY(project,product_id));
        CREATE TABLE IF NOT EXISTS project_scenarios(project TEXT,id TEXT,body TEXT NOT NULL,PRIMARY KEY(project,id));
        CREATE VIEW IF NOT EXISTS workspace_scenarios AS
          SELECT 'travel' AS project,id,body FROM scenarios
          UNION ALL SELECT project,id,body FROM project_scenarios;
        """)
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT OR IGNORE INTO projects VALUES ('example','通用助手示例')")
        for case in json.loads((ROOT / "datasets/getting-started.json").read_text()):
            c.execute("INSERT OR IGNORE INTO project_scenarios VALUES ('example',?,?)",
                      (case["id"], dump(case)))
        if not c.execute(
            "SELECT 1 FROM annotations WHERE id='project-scope-v1'"
        ).fetchone():
            for run in c.execute(
                "SELECT project,config,cases FROM runs ORDER BY created,rowid"
            ):
                product_id = json.loads(run["config"]).get("product_id")
                if product_id:
                    c.execute(
                        "INSERT OR IGNORE INTO project_products SELECT ?,product_id FROM product_versions WHERE product_id=? LIMIT 1",
                        (run["project"], product_id),
                    )
                if run["project"] != "travel":
                    for case in json.loads(run["cases"]):
                        c.execute(
                            """INSERT INTO project_scenarios VALUES (?,?,?)
                            ON CONFLICT(project,id) DO UPDATE SET body=excluded.body
                            WHERE json_extract(excluded.body,'$.version') >= json_extract(project_scenarios.body,'$.version')""",
                            (run["project"], case["id"], dump(case)),
                        )
            c.execute(
                "INSERT OR IGNORE INTO project_products SELECT DISTINCT 'travel',product_id FROM product_versions"
            )
            c.execute("INSERT INTO annotations VALUES ('project-scope-v1','true')")
        for dataset in (
            "travel-v1.json",
            "querychat-titanic.json",
            "querychat-business.json",
            "general-dialogue.json",
        ):
            for s in json.loads((ROOT / "datasets" / dataset).read_text()):
                c.execute(
                    "INSERT OR IGNORE INTO scenarios VALUES (?,?)", (s["id"], dump(s))
                )


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False)
