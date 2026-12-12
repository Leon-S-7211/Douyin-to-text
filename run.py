"""Start the local database UI with Python 3.10 or newer."""
import argparse
import os
from pathlib import Path
import webbrowser
from library.server import Server


def main():
    p=argparse.ArgumentParser(description='拾录 · 个人视频与直播案例库')
    p.add_argument('--data',type=Path,default=os.environ.get('DY_LIBRARY_HOME',Path(__file__).resolve().parent/'data'))
    p.add_argument('--port',type=int,default=8766)
    p.add_argument('--no-browser',action='store_true')
    args=p.parse_args()
    try:
        server=Server(args.data,args.port)
    except OSError:
        if args.port!=8766:
            raise
        server=Server(args.data,0)
    url=f'http://127.0.0.1:{server.server_port}/'
    with server:
        print(f'拾录已启动  {url}\n本地目录  {server.library.folder}\n按 Ctrl+C 退出',flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__=='__main__':
    main()
