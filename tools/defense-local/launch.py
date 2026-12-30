"""仅用于生成的 Windows 备用包；正式运行只允许固定回环端口，自检只用随机端口。"""
from __future__ import annotations

import argparse
import getpass
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from functools import lru_cache
from urllib.parse import urlunsplit

ROOT = Path(__file__).resolve().parent
EXE = ROOT / 'campus-hazard-desktop.exe'
HOST = socket.inet_ntoa(socket.INADDR_LOOPBACK.to_bytes(4, 'big'))
PORT = 8000


def offline_app(data):
    # 必须先覆盖本进程环境，再加载 app.config，隔离数据库、上传文件和模型配置。
    os.environ.update(CAMPUS_DATA_DIR=str(data), CAMPUS_DB_PATH=str(data / 'campus.db'),
                      CAMPUS_AUTO_SEED='1', CAMPUS_SESSION_TTL_HOURS='8',
                      AI_API_KEY='', AI_BASE_URL='', AI_MODEL='', AI_TIMEOUT='1')
    sys.path.insert(0, str(ROOT / 'backend'))
    from app.main import app
    from app import seed
    from app.core.errors import BizError
    from app.services import admin_service, llm_provider
    from PIL import ImageFont

    # 环境以外，旧演示库中的已启用提供方也不能生效；禁止保存密钥、拉取模型。
    def blocked(*args, **kwargs):
        raise BizError('离线演示只使用内置规则，已禁用外部模型。', 40098, 400)

    llm_provider.resolve_active_provider = lambda conn=None: None
    admin_service.set_providers = admin_service.list_provider_models = blocked

    # 原种子生成器只自带 Linux 字体路径。直接使用本机已有字体，不打包字体文件。
    fonts = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    if (fonts / 'msyh.ttc').is_file() and (fonts / 'msyhbd.ttc').is_file():
        @lru_cache
        def font(size, bold=False):
            return ImageFont.truetype(str(fonts / ('msyhbd.ttc' if bold else 'msyh.ttc')), size)
        seed._font = font
    return app


def verify(port, instance):
    # HTTPConnection 不读系统代理、不跟随重定向；同时校验本次实例标记和后端状态。
    conn = http.client.HTTPConnection(HOST, port, timeout=5)
    try:
        conn.request('GET', '/api/v1/health')
        response = conn.getresponse()
        if response.status != 200 or response.getheader('x-local-instance') != instance:
            raise RuntimeError('本次后端身份校验失败，拒绝连接。')
        payload = json.load(response)
        data = payload.get('data') or {}
        if payload.get('code') != 0 or data.get('status') != 'up' or data.get('ai_enabled') is not False:
            raise RuntimeError('后端未就绪或外部模型仍启用，拒绝连接。')
    finally:
        conn.close()


@contextmanager
def backend(data, port):
    import uvicorn

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind((HOST, port))
        except OSError as exc:
            raise RuntimeError(f'本机端口 {port} 被占用或不可用。请先关闭上次演示；不会连接已有服务。') from exc
        # 独占同一个套接字直至退出，不做“检测后释放再绑定”。
        port = sock.getsockname()[1]
        instance = secrets.token_hex(16)
        config = uvicorn.Config(offline_app(data), host=HOST, port=port, access_log=False,
                                log_level='warning', headers=[('x-local-instance', instance)])
        server = uvicorn.Server(config)
        worker = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 45
            while not server.started:
                if not worker.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError('本机后端启动失败或超时，请检查依赖和目录写入权限。')
                time.sleep(0.1)
            verify(port, instance)
            print(f'本次后端校验通过，端口 {port}。外部模型已关闭，使用内置规则。')
            yield port, worker
        finally:
            server.should_exit = True
            worker.join(timeout=8)


def check():
    # 自检不启动桌面，也不读写正式演示库；退出时清理临时数据。
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='离线自检-') as temp:
        with backend(Path(temp), 0) as (port, _):
            from app import database
            with database.get_conn() as conn:
                users = conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]
                images = conn.execute('SELECT COUNT(*) FROM hazard_images').fetchone()[0]
            if not users or not images:
                raise RuntimeError('演示账号或照片初始化失败。')
            web = http.client.HTTPConnection(HOST, port, timeout=5)
            try:
                web.request('GET', '/')
                response = web.getresponse()
                if response.status != 200 or b'app.js' not in response.read():
                    raise RuntimeError('未能加载网页资源。')
            finally:
                web.close()
            print(f'自检通过：{users} 个演示账号、{images} 张演示照片、同源网页。未启动桌面。')


def demo():
    data = ROOT / 'demo-data'
    with backend(data, PORT) as (_, worker):
        print('请保留本窗口，关闭桌面客户端即可结束演示。也可在此按 Ctrl+C 退出。')
        origin = urlunsplit(('http', f'{HOST}:{PORT}', '', '', ''))
        env = {k:v for k,v in os.environ.items() if k != 'CAMPUS_DEMO_PASSWORD'}
        client = subprocess.Popen([str(EXE), '--backend=' + origin], cwd=ROOT, env=env)
        try:
            while client.poll() is None:
                if not worker.is_alive():
                    raise RuntimeError('本机后端已停止，演示中断。')
                time.sleep(0.3)
            if client.returncode:
                raise RuntimeError(f'桌面客户端异常退出（{client.returncode}）。')
        finally:
            if client.poll() is None:
                client.terminate()
                client.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='隔离随机端口，仅测试离线后端和网页')
    args = parser.parse_args()
    sys.dont_write_bytecode = True
    if not args.check and not EXE.is_file():
        raise RuntimeError(f'缺少 {EXE.name}，请把支持 --backend 的新版程序放在启动脚本旁。')
    if not (ROOT / 'backend/app/main.py').is_file() or not (ROOT / 'web/index.html').is_file():
        raise RuntimeError('请先把备用包完整解压到本地可写目录。')
    print('正在准备本机演示环境，首次生成样例照片需要几秒钟……', flush=True)
    if args.check:
        os.environ['CAMPUS_DEMO_PASSWORD'] = secrets.token_urlsafe(24)
        check()
    else:
        if not os.environ.get('CAMPUS_DEMO_PASSWORD'):
            os.environ['CAMPUS_DEMO_PASSWORD'] = getpass.getpass('本机演示口令（首次初始化 12 至 100 个字符）：')
        demo()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('本次演示已停止。')
    except ImportError as exc:
        sys.exit(f'Python 依赖不可用：{exc}。请使用已装好 backend/requirements.txt 依赖的本机 Python。')
    except Exception as exc:
        sys.exit(f'无法启动：{exc}')
