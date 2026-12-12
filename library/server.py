"""Single-user loopback HTTP server. No external services or cookies."""
from __future__ import annotations

import io
import json
import mimetypes
import re
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from . import media
from .db import Conflict, Duplicate, Library
from .text import format_time, read_document

STATIC = Path(__file__).resolve().parents[1] / 'web'


class Server(ThreadingHTTPServer):
    def __init__(self, folder, port):
        self.library = Library(folder)
        self.jobs = {}
        self.lock = threading.Lock()
        super().__init__(('127.0.0.1',port), Handler)

    def start_job(self,pk):
        source=self.library.source(pk)
        if not source['media'] or source['transcript']:
            raise ValueError('仅可为还没有转写稿的媒体启动转录')
        if not media.available():
            raise ValueError('当前 Python 未安装转录组件，请安装 requirements.txt 或导入已有字幕。')
        with self.lock:
            if any(job['status']=='running' for job in self.jobs.values()):
                raise Conflict('已有转录任务运行中，请在完成后重试')
            self.jobs[pk]=dict(status='running',progress=0)
        def work():
            try:
                def update(n):
                    self.jobs[pk]=dict(status='running',progress=n)
                rows=media.transcribe(self.library.media/source['media'],progress=update)
                raw='\n'.join(f"[{format_time(r['start_ms'])} → {format_time(r['end_ms'])}] {r['text']}" for r in rows)
                self.library.create_source({'revision':source['revision'],'transcript':raw},row_id=pk)
                self.jobs[pk]=dict(status='done',progress=100)
            except Exception as e:
                msg=str(e) if isinstance(e,(RuntimeError,ValueError)) else '转录中断，可稍后重试'
                self.jobs[pk]=dict(status='error',error=msg)
        threading.Thread(target=work,daemon=True).start()
        return self.jobs[pk]


class Handler(BaseHTTPRequestHandler):
    server: Server
    def log_message(self,*args):
        pass  # Local searches and filenames stay out of access logs.

    def headers_for(self, status, mime, size, extra=None):
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(size))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        for k,v in (extra or {}).items():
            self.send_header(k,v)
        self.end_headers()

    def send(self,status,obj):
        data=json.dumps(obj,ensure_ascii=False).encode()
        self.headers_for(status,'application/json; charset=utf-8',len(data))
        if self.command!='HEAD':
            self.wfile.write(data)

    def body(self):
        n=int(self.headers.get('Content-Length',0))
        if not 0<n<=24*1024**2:
            raise ValueError('文档不能为空或超过 24 MiB')
        return self.input_stream.read(n)

    def payload(self):
        obj=json.loads(self.body())
        if not isinstance(obj,dict):
            raise ValueError('请求格式不正确')
        return obj

    def stream(self,path,mime,extra=None):
        n=path.stat().st_size
        hdr=self.headers.get('Range')
        try:
            begin,end=media.byte_range(hdr,n)
        except ValueError:
            self.headers_for(416,mime,0,{'Content-Range':f'bytes */{n}'})
            return
        headers={'Accept-Ranges':'bytes',**(extra or {})}
        if hdr is not None:
            headers['Content-Range']=f'bytes {begin}-{end}/{n}'
        remaining=end-begin+1
        self.headers_for(206 if hdr else 200,mime,remaining,headers)
        if self.command=='HEAD':
            return
        with path.open('rb') as f:
            f.seek(begin)
            while remaining:
                chunk=f.read(min(remaining,1024**2))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining-=len(chunk)

    def route(self):
        host=self.headers.get('Host')
        port=self.server.server_port
        reading=self.command in ('GET','HEAD')
        if host not in (f'127.0.0.1:{port}',f'localhost:{port}') or self.headers.get('Origin') not in (None,'http://'+host):
            return self.send(403,{'error':'只接受本机同源请求'})
        if not reading and self.headers.get('X-Library')!='1':
            return self.send(403,{'error':'请从资料库页面操作'})
        parsed=urlsplit(self.path)
        route=parsed.path
        qs=dict(parse_qsl(parsed.query,max_num_fields=24))
        lib=self.server.library
        if reading and route in ('/','/app.js','/style.css','/icon.svg'):
            filename='index.html' if route=='/' else route[1:]
            mime={'index.html':'text/html','app.js':'text/javascript','style.css':'text/css','icon.svg':'image/svg+xml'}
            return self.stream(STATIC/filename,mime[filename]+'; charset=utf-8')
        if reading and route=='/api/backup':
            import tempfile
            with tempfile.TemporaryDirectory(dir=lib.folder) as folder:
                tmp=Path(folder)/'library.sqlite3'
                dest=sqlite3.connect(tmp)
                try:
                    with lib.connect() as src:
                        src.backup(dest)
                finally:
                    dest.close()
                return self.stream(tmp,'application/octet-stream',
                    {'Content-Disposition':'attachment; filename="library.sqlite3"'})
        if reading and route=='/api/catalog':
            return self.send(200,{**lib.catalog(),'whisper':media.available()})
        if self.command=='POST' and route=='/api/document':
            return self.send(200,{'text':read_document(self.body(),qs.get('ext','').lower())})
        if self.command=='POST' and route=='/api/media':
            name=media.store_media(self.input_stream,int(self.headers.get('Content-Length',0)),qs.get('ext',''),lib.media)
            return self.send(201,{'media':name})
        m=re.fullmatch(r'/api/(sources|cases)(?:/([1-9][0-9]{0,14})(?:/(suggestions|media|transcribe))?)?',route)
        if not m:
            raise KeyError()
        table,key,action=m.groups()
        pk=int(key) if key else None
        sources=table=='sources'
        if action and not sources:
            raise KeyError()
        if action=='media' and reading:
            with lib.connect() as c:
                row=c.execute('SELECT media FROM sources WHERE id=?',(pk,)).fetchone()
            if not row or not row[0] or Path(row[0]).name!=row[0]:
                raise KeyError()
            path=lib.media/row[0]
            if path.suffix not in media.MEDIA_SUFFIXES or not path.is_file() or path.is_symlink():
                raise KeyError()
            mime=mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
            if not mime.startswith(('video/','audio/')):
                mime='application/octet-stream'
            return self.stream(path,mime)
        if action=='transcribe':
            if reading:
                return self.send(200,self.server.jobs.get(pk,{'status':'idle'}))
            if self.command=='POST':
                return self.send(202,self.server.start_job(pk))
        if action=='suggestions' and reading:
            return self.send(200,lib.suggestions(pk))
        if action:
            raise KeyError()
        if reading:
            if not pk:
                return self.send(200,lib.search(table,qs))
            return self.send(200,lib.source(pk) if sources else lib.case(pk))
        if self.command=='DELETE' and pk:
            lib.delete(table,pk,self.payload().get('revision'))
            return self.send(200,{'ok':True})
        if self.command!=('PUT' if pk else 'POST'):
            raise KeyError()
        data=self.payload()
        if sources:
            name=data.pop('media',None)
            if name and (not isinstance(name,str) or not re.fullmatch(r'[0-9a-f]{64}\.[a-z0-9]{1,8}',name)
                        or not (lib.media/name).is_file() or Path(name).suffix not in media.MEDIA_SUFFIXES):
                raise ValueError('该媒体文件尚未导入')
            obj=lib.create_source(data,row_id=pk,media=name)
        else:
            obj=lib.create_case(data,row_id=pk)
        return self.send(200 if pk else 201,obj)

    def handle_request(self):
        try:
            # On Windows closing a socket with unread POST bytes can discard a 4xx
            # response. Buffer small requests even if route() will reject them.
            # Large uploads still stream directly to disk after validation.
            self.input_stream = self.rfile
            if self.command not in ('GET', 'HEAD'):
                size = int(self.headers.get('Content-Length', 0))
                if 0 < size <= 64 * 1024:
                    self.connection.settimeout(5)
                    data = self.rfile.read(size)
                    if len(data) != size:
                        raise ValueError('请求内容不完整，请重试')
                    self.input_stream = io.BytesIO(data)
            self.route()
        except (ConnectionError,TimeoutError):
            pass
        except KeyError:
            self.send(404,{'error':'没有找到该记录或文件'})
        except (Duplicate,Conflict) as e:
            self.send(409,{'error':str(e)})
        except (ValueError,TypeError,OverflowError) as e:
            self.send(400,{'error':str(e) if isinstance(e,ValueError) else '输入格式有误'})
        except Exception:
            self.send(500,{'error':'本地处理失败，请检查资料目录和可用空间'})

    do_GET=do_HEAD=do_POST=do_PUT=do_DELETE=handle_request
