"""Control plane：使用者、兩種 project、成員、grant、audit（A2 的最小版本）。Schema `control`。"""
import hashlib

from psycopg.types.json import Jsonb

from . import storage
from .config import pg

DDL = """
select pg_advisory_xact_lock(hashtextextended('control.init', 0));  -- 整段是同一個交易：同時執行 init 的行程排隊，表與回填只做一次
create schema if not exists control;
create table if not exists control.users (name text primary key);
create table if not exists control.data_projects (name text primary key, key text unique not null, catalog_listed boolean not null);
create table if not exists control.access_projects (name text primary key);
create table if not exists control.members (access_project text not null, principal text not null, primary key (access_project, principal));
create table if not exists control.grants (access_project text not null, artifact text not null, primary key (access_project, artifact));
create table if not exists control.audit (seq bigserial primary key, at timestamptz not null default now(), principal text,
  access_project text, on_behalf_of text, operation text, status text, items jsonb);
create table if not exists control.gateway_log (seq bigserial primary key, at timestamptz not null default now(), project text, model text);
create table if not exists control.profiles (project text not null, version int not null, overrides jsonb not null, base jsonb not null,
  changed jsonb not null, by text not null, at timestamptz not null default now(), primary key (project, version));
create table if not exists control.artifacts (name text primary key, project text not null, current text);
create table if not exists control.artifact_versions (name text not null, version text not null, collection text not null,
  at timestamptz not null default now(), primary key (name, version));
create table if not exists control.artifact_part_versions (name text not null, version text not null, part text not null, type text not null,
  location text not null, composer text not null, label text, primary key (name, version, part));
create table if not exists control.artifact_releases (seq bigserial primary key, name text not null, version text not null, by text not null,
  at timestamptz not null default now());  -- release 的紀錄，只新增 [D236]
-- artifacts.current 是最新發佈的版本，released 是取用方讀的版本（null：還沒有 release），last_version 是版本號的計數器。
-- 回填只在加欄位的那一次執行：之前發佈的版本都讀得到，所以都記成 release 過
do $$ begin
  if not exists (select 1 from information_schema.columns where table_schema = 'control' and table_name = 'artifacts' and column_name = 'released') then
    alter table control.artifacts add column released text, add column last_version int not null default 0;
    insert into control.artifact_releases (name, version, by, at) select name, version, 'migration', at from control.artifact_versions order by at;
    update control.artifacts a set released = current, last_version = (
      select greatest(count(*), max(substring(v.version from '[.]([0-9]+)$')::int)) from control.artifact_versions v where v.name = a.name);
  end if;
end $$;
-- 加工版本 [D235]：一個內容版本之下有編號 1、2… 的加工版本，completed_at 為 null 表示沒有完成。build_parts 是每一步的紀錄，
-- step_key 相同且寫完的位置跨加工版本沿用。內容版本（artifact_versions）的 snapshot 是內容快照的物件名稱，artifact_part_versions 是它的部件宣告
-- 補舊結構缺的欄位。alter table 即使沒有東西要改，也會拿 ACCESS EXCLUSIVE 鎖，和同時執行的讀取、drop 會死結。所以每一句 alter 都要先檢查才執行。
-- 只檢查最晚加的 snapshot：整段 DDL 是同一個交易，有 snapshot 就表示這一塊都做過了。之後要加欄位時另寫一塊，不要加在這裡
do $$ begin
  if not exists (select 1 from information_schema.columns where table_schema = 'control' and table_name = 'artifact_versions' and column_name = 'snapshot') then
    alter table control.gateway_log add column if not exists cached boolean not null default false;
    alter table control.artifact_versions add column if not exists embed_model text, add column snapshot text,
      alter column collection drop not null;  -- 由部件組成的成品沒有 collection
    alter table control.artifact_part_versions add column if not exists embed_model text,  -- 只有 retrieval；發佈時沒有向量為 null
      alter column location drop not null;  -- 位置改記在加工版本上，這一欄只有舊版本有值
  end if;
end $$;
-- 回填只在建表的那一次執行：既有的版本都記成完成的第 1 個加工版本。同時執行 init 的行程由開頭的鎖排隊
do $$ begin
  if to_regclass('control.artifact_builds') is null then
    create table control.artifact_builds (name text not null, version text not null, build int not null,
      at timestamptz not null default now(), completed_at timestamptz, primary key (name, version, build));
    create table control.artifact_build_parts (name text not null, version text not null, build int not null, part text not null, type text not null,
      location text not null, embed_model text, step_key text, completed_at timestamptz, primary key (name, version, build, part));
    alter table control.artifacts add column released_build int;
    alter table control.artifact_releases add column build int;
    insert into control.artifact_builds select name, version, 1, at, at from control.artifact_versions;
    insert into control.artifact_build_parts select p.name, p.version, 1, p.part, p.type, p.location, p.embed_model, null, v.at
      from control.artifact_part_versions p join control.artifact_versions v using (name, version);
    update control.artifacts set released_build = 1 where released is not null;
    update control.artifact_releases set build = 1;
  end if;
end $$;
-- notes：加工時沒有轉換的資料與原因 [D237]，之前的加工版本為 null
do $$ begin
  if not exists (select 1 from information_schema.columns where table_schema = 'control' and table_name = 'artifact_builds' and column_name = 'notes') then
    alter table control.artifact_builds add column notes jsonb;
  end if;
end $$;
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
