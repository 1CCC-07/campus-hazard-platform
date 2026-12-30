"""在仓库根目录生成新包（不会覆盖旧包）：
python -B tools/defense-local/build.py --output ".tmp/offline/答辩 备用" --exe "desktop/dist/campus-hazard-desktop.exe"
不传 --exe 时，需自行把支持 --backend 的 campus-hazard-desktop.exe 放入生成目录。
"""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CLIENT = 'campus-hazard-desktop.exe'
ENTRY = '一键离线演示.cmd'


def sources():
    # 只遍历发布源码，不依赖 Git 历史，也不进入运行数据目录。
    candidates = [ROOT / 'backend/requirements.txt', ROOT / 'web/assets/campus-map.html',
                  *(ROOT / 'backend/app').rglob('*.py'), *(ROOT / 'web').glob('*')]
    files = {name: HERE / name for name in (ENTRY, 'launch.py', '使用说明.txt')}
    for source in candidates:
        name = source.relative_to(ROOT).as_posix()
        if re.fullmatch(r'backend/app/(?:[a-z_]+/)*[a-z_0-9]+\.py|backend/requirements\.txt|'
                        r'web/(?:index\.html|[a-zA-Z0-9_-]+\.(?:css|js)|assets/campus-map\.html)', name):
            files[name] = ROOT / name
    required = {'backend/app/main.py', 'backend/requirements.txt', 'web/index.html', 'web/assets/campus-map.html'}
    if not required <= files.keys():
        raise SystemExit('缺少运行文件：' + str(required - files.keys()))
    for name, path in files.items():
        if not path.is_file() or path.resolve() != path:
            raise SystemExit(f'拒绝打包缺失文件或链接：{name}')
        text = path.read_text(encoding='utf-8-sig')
        if re.search(r'\bsk-[a-zA-Z0-9_-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----', text):
            raise SystemExit(f'疑似私密内容，已取消打包：{name}')
    for asset in re.findall(r'(?:src|href)="([^":]+\.(?:css|js))"', files['web/index.html'].read_text('utf-8')):
        if 'web/' + asset not in files:
            raise SystemExit('缺少网页资源：' + asset)
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', required=True, type=Path, help='未使用过的新目录')
    parser.add_argument('--exe', type=Path, help='复制此版本 Windows 程序到包根目录')
    args = parser.parse_args()
    files = sources()
    if args.exe:
        if not args.exe.is_file() or args.exe.suffix.lower() != '.exe':
            parser.error('--exe 需要指定已编译的 Windows 客户端')
        files[CLIENT] = args.exe
    out = args.output.resolve()
    if out.exists():
        parser.error('为避免混入旧文件，请指定不存在的新目录。')
    out.mkdir(parents=True)
    for name, source in files.items():
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if name == ENTRY:
            # CMD 只写 ASCII + CRLF，不依赖 Windows 活动代码页。
            target.write_bytes(source.read_text('ascii').replace('\n', '\r\n').encode('ascii'))
        else:
            shutil.copyfile(source, target)
    if args.exe:
        print('客户端 SHA256:', hashlib.sha256((out / CLIENT).read_bytes()).hexdigest())
    else:
        print(f'桌面演示还需将支持 --backend 的 {CLIENT} 放入包根目录；自检无需客户端。')
    print(f'已生成 {len(files)} 个文件；自检：python -B "{out / "launch.py"}" --check')


if __name__ == '__main__':
    main()
