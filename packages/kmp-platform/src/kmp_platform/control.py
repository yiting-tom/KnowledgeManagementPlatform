"""Control plane：使用者、兩種 project、成員、grant、audit（A2 的最小版本）。Schema `control`。"""
import hashlib

from psycopg.types.json import Jsonb

from . import storage
from .config import pg

DDL = """
create schema if not exists control;
create table if not exists control.users (name text primary key);
create table if not exists control.data_projects (name text primary key, key text unique not null, catalog_listed boolean not null);
create table if not exists control.access_projects (name text primary key);
create table if not exists control.members (access_project text not null, principal text not null, primary key (access_project, principal));
create table if not exists control.grants (access_project text not null, artifact text not null, primary key (access_project, artifact));
create table if not exists control.audit (seq bigserial primary key, at timestamptz not null default now(), principal text,
  access_project text, on_behalf_of text, operation text, status text, items jsonb);
create table if not exists control.gateway_log (seq bigserial primary key, at timestamptz not null default now(), project text, model text);
alter table control.gateway_log add column if not exists cached boolean not null default false;
create table if not exists control.profiles (project text not null, version int not null, overrides jsonb not null, base jsonb not null,
  changed jsonb not null, by text not null, at timestamptz not null default now(), primary key (project, version));
create table if not exists control.artifacts (name text primary key, project text not null, current text);
create table if not exists control.artifact_versions (name text not null, version text not null, collection text not null,
  at timestamptz not null default now(), primary key (name, version));
alter table control.artifact_versions add column if not exists embed_model text;
alter table control.artifact_versions alter column collection drop not null;  -- 由部件組成的成品：位置記在下一張表
create table if not exists control.artifact_part_versions (name text not null, version text not null, part text not null, type text not null,
  location text not null, composer text not null, label text, primary key (name, version, part));
alter table control.artifact_part_versions add column if not exists embed_model text;  -- 只有 retrieval；發佈時沒有向量為 null
create table if not exists control.services (name text primary key, url text not null, project text not null, timeout int not null,
  manifest jsonb not null, defaults jsonb not null, build text not null, status text not null, up_since timestamptz,
  by text not null, at timestamptz not null default now());  -- 服務型 plugin 的註冊表（host-plugin-services design 8）
"""


def init() -> None:
    pg().execute(DDL)
    pg().execute(storage.UPGRADE)  # 既有的資料管理 project 補上後來加的表


def create_user(name: str) -> str:
    pg().execute("insert into control.users values (%s) on conflict do nothing", (name,))
    return name


def create_data_project(name: str, *, catalog_listed: bool) -> str:
    """回傳儲存用的 key：只含十六進位字元，可安全地用在 schema、bucket、collection 的名稱裡。"""
    key = hashlib.sha1(name.encode()).hexdigest()[:12]
    pg().execute("insert into control.data_projects values (%s, %s, %s)", (name, key, catalog_listed))
    return key


def data_project(name: str) -> dict | None:
    return pg().execute("select * from control.data_projects where name = %s", (name,)).fetchone()


def data_projects() -> list[str]:
    return [r["name"] for r in pg().execute("select name from control.data_projects order by name")]


def create_access_project(name: str, members: list[str]) -> str:
    pg().execute("insert into control.access_projects values (%s)", (name,))
    for m in members:
        add_member(name, m)
    return name


def add_member(access_project: str, principal: str) -> None:
    pg().execute("insert into control.members values (%s, %s) on conflict do nothing", (access_project, principal))


def is_member(access_project: str, principal: str) -> bool:
    return pg().execute("select 1 from control.members where access_project = %s and principal = %s",
                        (access_project, principal)).fetchone() is not None


def grant(access_project: str, artifact: str) -> None:
    pg().execute("insert into control.grants values (%s, %s) on conflict do nothing", (access_project, artifact))


def grants(access_project: str) -> list[str]:
    return [r["artifact"] for r in pg().execute("select artifact from control.grants where access_project = %s order by artifact",
                                                (access_project,))]


def audit(principal, access_project, on_behalf_of, operation, status, items: list[str]) -> None:
    pg().execute("insert into control.audit (principal, access_project, on_behalf_of, operation, status, items) values (%s,%s,%s,%s,%s,%s)",
                 (principal, access_project, on_behalf_of, operation, status, Jsonb(items)))


def audit_log() -> list[dict]:
    return list(pg().execute("select principal, access_project, on_behalf_of, operation, status, items from control.audit order by seq"))
