"""SQLite is the source of truth. Each request owns a short-lived connection."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

from .text import parse_transcript, excerpt, suggest_cases


class Duplicate(ValueError):
    pass


class Conflict(ValueError):
    pass


SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 title TEXT NOT NULL, creator TEXT NOT NULL, date TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('video','live')),
 url TEXT NOT NULL, note TEXT NOT NULL, tags TEXT NOT NULL,
 media TEXT NOT NULL DEFAULT '', transcript TEXT NOT NULL,
 fulltext TEXT NOT NULL, digest TEXT, revision INTEGER NOT NULL DEFAULT 1,
 created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS source_text ON sources(digest) WHERE digest IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS source_file ON sources(media) WHERE media<>'';
CREATE TABLE IF NOT EXISTS segments (
 source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
 pos INTEGER NOT NULL, start_ms INTEGER, end_ms INTEGER, text TEXT NOT NULL,
 PRIMARY KEY(source_id,pos)
);
CREATE TABLE IF NOT EXISTS cases (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE RESTRICT,
 title TEXT NOT NULL, question TEXT NOT NULL, background TEXT NOT NULL,
 advice TEXT NOT NULL, note TEXT NOT NULL, tags TEXT NOT NULL,
 start_ms INTEGER, end_ms INTEGER, revision INTEGER NOT NULL DEFAULT 1,
 created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 CHECK(start_ms IS NULL OR start_ms >= 0),
 CHECK(end_ms IS NULL OR end_ms > start_ms)
);
CREATE INDEX IF NOT EXISTS cases_by_source ON cases(source_id, start_ms);
CREATE INDEX IF NOT EXISTS sources_by_date ON sources(date DESC,id DESC);
CREATE INDEX IF NOT EXISTS sources_by_creator ON sources(creator);
PRAGMA user_version=1;
"""


def field(obj, key, limit=50000):
    value = obj.get(key, '')
    if not isinstance(value, str) or '\0' in value or len(value) > limit:
        raise ValueError(f'文本无效或超过 {limit} 字')
    return value.strip()


def common(obj):
    title = field(obj, 'title', 300)
    if not title:
        raise ValueError('请填写标题')
    tags = obj.get('tags', [])
    if not isinstance(tags, list) or any(not isinstance(t, str) or len(t)>40 for t in tags):
        raise ValueError('每个标签最长 40 字')
    tags = list(dict.fromkeys(t.strip() for t in tags if t.strip()))
    if len(tags)>30:
        raise ValueError('每条记录最多 30 个标签')
    return dict(title=title, note=field(obj,'note'), tags=json.dumps(tags,ensure_ascii=False))


def times(obj):
    a, b = obj.get('start_ms'), obj.get('end_ms')
    for n in (a,b):
        if n is not None and (type(n) is not int or not 0 <= n <= 3600000000):
            raise ValueError('时间格式无效，请使用 分:秒 或 时:分:秒')
    if b is not None and (a is None or b<=a):
        raise ValueError('请填写开始时间，且结束时间须晚于开始时间')
    return a,b


def unpack(row):
    if row is None:
        raise KeyError('记录不存在或已删除')
    d = dict(row)
    if 'tags' in d:
        d['tags'] = json.loads(d['tags'])
    return d


def check_revision(data, old):
    if type(data.get('revision')) is not int or data['revision'] != old['revision']:
        raise Conflict('这条记录已在其他窗口更新，请刷新后重试')


def save(conn, table, values, row_id):
    # Table and column names are application constants, never user input.
    if row_id is None:
        sql = f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join('?' for _ in values)})"
        return conn.execute(sql,tuple(values.values())).lastrowid
    assignments = ','.join(f'{k}=?' for k in values)
    conn.execute(f'UPDATE {table} SET {assignments}, revision=revision+1 WHERE id=?',
                 (*values.values(),row_id))
    return row_id


class Library:
    def __init__(self, folder):
        self.folder = Path(folder).resolve()
        self.folder.mkdir(exist_ok=True,parents=True)
        self.media = self.folder/'media'
        self.path = self.folder/'library.sqlite3'
        with self.connect() as c:
            c.execute('PRAGMA journal_mode=WAL')
            if c.execute('PRAGMA user_version').fetchone()[0]>1:
                raise RuntimeError('数据库来自更新版本，请升级程序')
            c.executescript(SCHEMA)

    @contextmanager
    def connect(self, write=False):
        c = sqlite3.connect(self.path,timeout=15)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        try:
            with c:
                if write:
                    c.execute('BEGIN IMMEDIATE')
                yield c
        finally:
            c.close()

    def create_source(self, data, *, row_id=None, media=None):
        with self.connect(True) as c:
            old = {}
            if row_id is not None:
                old = unpack(c.execute('SELECT * FROM sources WHERE id=?',(row_id,)).fetchone())
                check_revision(data,old)
            obj = {**old,**data}
            values = common(obj)
            kind = obj.get('kind','video')
            if kind not in ('live','video'):
                raise ValueError('请选择视频或直播')
            if kind=='video' and old.get('kind')=='live' and c.execute(
                    'SELECT 1 FROM cases WHERE source_id=?',(row_id,)).fetchone():
                raise ValueError('该直播下有关联案例，请先处理案例')
            date = field(obj,'date',10)
            if date:
                date=dt.date.fromisoformat(date).isoformat()
            url = field(obj,'url',4096)
            if url and (urlparse(url).scheme not in ('http','https') or not urlparse(url).hostname):
                raise ValueError('来源链接请使用 http 或 https 地址')
            name = media or old.get('media','')
            if name and not re.fullmatch(r'[a-f0-9]{64}\.[a-z0-9]{1,8}',name):
                raise ValueError('无效的媒体文件')
            raw = field(obj,'transcript',4_000_000)
            if not (raw or url or name or values['note']):
                raise ValueError('请至少添加转写稿、来源链接、媒体文件或笔记中的一项')
            if old.get('transcript') and not raw:
                raise ValueError('不能将已有转写稿替换为空白')
            changed = raw!=old.get('transcript')
            values.update(kind=kind,creator=field(obj,'creator',180),date=date,url=url,media=name)
            if changed:
                segments = parse_transcript(raw) if raw else []
                body = '\n'.join(s['text'] for s in segments)
                if raw and not body.strip():
                    raise ValueError('没有找到有效的转写文本')
                digest = hashlib.sha256(raw.encode()).hexdigest() if raw else None
                values.update(transcript=raw,fulltext=body,digest=digest)
            try:
                pk = save(c,'sources',values,row_id)
            except sqlite3.IntegrityError as e:
                raise Duplicate('相同的媒体或转写稿已经在库中') from e
            if changed:
                c.execute('DELETE FROM segments WHERE source_id=?',(pk,))
                c.executemany('INSERT INTO segments VALUES (?,?,?,?,?)',
                              ((pk,i,s['start_ms'],s['end_ms'],s['text']) for i,s in enumerate(segments)))
        return self.source(pk)

    def source(self, pk):
        with self.connect() as c:
            s = unpack(c.execute('SELECT * FROM sources WHERE id=?',(pk,)).fetchone())
            s.pop('digest')
            s.pop('fulltext')
            s['segments']=[dict(x) for x in c.execute(
                'SELECT start_ms,end_ms,text FROM segments WHERE source_id=? ORDER BY pos',(pk,))]
            s['cases']=[unpack(x) for x in c.execute(
                'SELECT id,title,start_ms,end_ms,tags FROM cases WHERE source_id=? ORDER BY start_ms IS NULL,start_ms,id',(pk,))]
            return s

    def suggestions(self,pk):
        s=self.source(pk)
        if s['kind']!='live':
            raise ValueError('请选择一场直播')
        existing={(c['title'],c['start_ms']) for c in s['cases']}
        return [p for p in suggest_cases(s['segments']) if (p['title'],p['start_ms']) not in existing]

    def create_case(self,data, *, row_id=None):
        with self.connect(True) as c:
            old={}
            if row_id is not None:
                old=unpack(c.execute('SELECT * FROM cases WHERE id=?',(row_id,)).fetchone())
                check_revision(data,old)
            obj={**old,**data}
            sid=obj.get('source_id')
            if type(sid) is not int or not c.execute(
                    "SELECT 1 FROM sources WHERE id=? AND kind='live'",(sid,)).fetchone():
                raise ValueError('请先选择关联的直播原档')
            a,b=times(obj)
            values=common(obj)
            values.update(source_id=sid,start_ms=a,end_ms=b,
                          **{k:field(obj,k) for k in ('question','background','advice')})
            previous=c.execute('''SELECT id FROM cases WHERE source_id=? AND title=? AND start_ms IS ?
                                 AND id<>?''',(sid,values['title'],a,row_id or -1)).fetchone()
            if previous:
                raise Duplicate('该直播下已存在同名、同起点的案例')
            pk=save(c,'cases',values,row_id)
        return self.case(pk)

    def case(self,pk):
        with self.connect() as c:
            d=unpack(c.execute('''SELECT a.*,s.creator,s.date,s.title AS source_title,s.url,s.media
                    FROM cases a JOIN sources s ON s.id=a.source_id WHERE a.id=?''',(pk,)).fetchone())
            d['quote']=''
            if d['start_ms'] is not None:
                rows=c.execute('SELECT start_ms,end_ms,text FROM segments WHERE source_id=? ORDER BY pos',
                               (d['source_id'],))
                d['quote']=excerpt([dict(r) for r in rows],d['start_ms'],d['end_ms'])
            return d

    def delete(self,table,pk,revision):
        if table not in ('sources','cases'):
            raise KeyError()
        with self.connect(True) as c:
            old=unpack(c.execute(f'SELECT revision FROM {table} WHERE id=?',(pk,)).fetchone())
            check_revision({'revision':revision},old)
            try:
                c.execute(f'DELETE FROM {table} WHERE id=?',(pk,))
            except sqlite3.IntegrityError as e:
                raise Conflict('该直播仍有关联案例，不能删除') from e

    def catalog(self):
        with self.connect() as c:
            lives=[dict(x) for x in c.execute(
                "SELECT id,title,creator,date FROM sources WHERE kind='live' ORDER BY date DESC,id DESC")]
            total=c.execute('SELECT count(*) FROM sources').fetchone()[0]
            cases=c.execute('SELECT count(*) FROM cases').fetchone()[0]
            creators=[x[0] for x in c.execute("SELECT DISTINCT creator FROM sources WHERE creator<>'' ORDER BY creator")]
            tags={}
            for table in ('sources','cases'):
                tags[table]=[dict(x) for x in c.execute(f'''SELECT value AS name,count(*) AS n
                    FROM {table},json_each({table}.tags) GROUP BY value ORDER BY n DESC,value''')]
        return dict(lives=lives,sources=total,cases=cases,creators=creators,tags=tags)

    def search(self, table, params):
        cases=table=='cases'
        if table not in ('cases','sources'):
            raise KeyError()
        label='a' if cases else 's'
        base='cases a JOIN sources s ON s.id=a.source_id' if cases else 'sources s'
        where,args=[],[]
        for key,col in [('creator','s.creator'),('kind','s.kind'),('source_id','s.id')]:
            if params.get(key):
                where.append(col+'=?')
                args.append(params[key])
        if params.get('tag'):
            where.append(f'EXISTS (SELECT 1 FROM json_each({label}.tags) WHERE value=?)')
            args.append(params['tag'])
        cols=['s.creator','s.title']+(['a.title','a.question','a.background','a.advice','a.note']
            if cases else ['s.note','s.fulltext'])
        q=field(params,'q',160)
        if q:
            matches=['instr(lower('+col+'),lower(?))>0' for col in cols]
            matches.append(f'EXISTS (SELECT 1 FROM json_each({label}.tags) WHERE instr(lower(value),lower(?))>0)')
            where.append('('+' OR '.join(matches)+')')
            args.extend([q]*len(matches))
        cond=' AND '.join(where) or '1'
        order={'new':f'{label}.id DESC','old':f'{label}.id ASC','title':f'{label}.title COLLATE NOCASE',
               'date':f's.date DESC,{label}.id DESC'}.get(params.get('sort'),'s.date DESC,'+label+'.id DESC')
        limit=max(1,min(int(params.get('limit',40)),100))
        offset=max(0,int(params.get('offset',0)))
        if cases:
            selection="""a.id,a.title,a.tags,a.source_id,a.start_ms,a.end_ms,s.creator,s.date,s.title source_title,
                        substr(coalesce(nullif(a.question,''),nullif(a.background,''),a.advice),1,170) preview"""
            preview_args=[]
        else:
            selection="""s.id,s.kind,s.title,s.creator,s.tags,s.date,s.media,s.url,
                length(s.fulltext) AS chars,
                (SELECT count(*) FROM cases WHERE source_id=s.id) case_count,
                (SELECT max(coalesce(end_ms,start_ms)) FROM segments WHERE source_id=s.id) duration,
                CASE WHEN ?<>'' AND instr(lower(s.fulltext),lower(?))>0
                     THEN substr(s.fulltext,max(1,instr(lower(s.fulltext),lower(?))-20),130)
                     ELSE substr(coalesce(nullif(s.note,''),s.fulltext),1,130) END preview"""
            preview_args=[q]*3
        with self.connect() as c:
            total=c.execute(f'SELECT count(*) FROM {base} WHERE {cond}',args).fetchone()[0]
            rows=c.execute(f'SELECT {selection} FROM {base} WHERE {cond} ORDER BY {order} LIMIT ? OFFSET ?',
                           (*preview_args,*args,limit,offset))
            return dict(total=total,items=[unpack(x) for x in rows])
