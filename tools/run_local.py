"""从项目目录启动本地演示；口令由操作者在本机设置，不写入配置文件。"""
from getpass import getpass
import os
from pathlib import Path
import sys


def main():
    import uvicorn

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
    if not os.environ.get('CAMPUS_DEMO_PASSWORD'):
        value = getpass('本机演示口令（首次建库时设置，已有库请使用原口令）：')
        if not 12 <= len(value) <= 100 or value != value.strip():
            raise SystemExit('请使用 12 至 100 个字符且首尾没有空白的本机专用口令。')
        os.environ['CAMPUS_DEMO_PASSWORD'] = value
    uvicorn.run('app.main:app', port=8000)


if __name__ == '__main__':
    main()
