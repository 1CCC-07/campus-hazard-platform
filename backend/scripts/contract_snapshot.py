"""契约快照：导出 /openapi.json 的关键结构（方法+路径+参数名），并支持 --diff 比对。

用法：
    python backend/scripts/contract_snapshot.py            # 打印当前契约快照
    python backend/scripts/contract_snapshot.py --save FILE # 保存快照
    python backend/scripts/contract_snapshot.py --diff FILE # 与基线快照比对
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.main import app  # noqa: E402


def build_snapshot() -> Dict[str, Any]:
    spec = app.openapi()
    paths: Dict[str, Any] = {}
    for path, methods in sorted(spec.get("paths", {}).items()):
        entry: Dict[str, Any] = {}
        for method, op in sorted(methods.items()):
            params: List[str] = []
            for p in op.get("parameters", []):
                if isinstance(p, dict) and "name" in p:
                    params.append(str(p["name"]))
            entry[method] = sorted(params)
        paths[path] = entry
    return {"paths": paths}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", default="")
    parser.add_argument("--diff", default="")
    args = parser.parse_args()

    current = build_snapshot()
    if args.save:
        Path(args.save).write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"saved {len(current['paths'])} paths to {args.save}")
        return 0
    if args.diff:
        baseline = json.loads(Path(args.diff).read_text(encoding="utf-8"))
        cur_paths = current["paths"]
        base_paths = baseline.get("paths", {})
        added = sorted(set(cur_paths) - set(base_paths))
        removed = sorted(set(base_paths) - set(cur_paths))
        changed = sorted(p for p in set(cur_paths) & set(base_paths) if cur_paths[p] != base_paths[p])
        print(json.dumps({"added": added, "removed": removed, "changed": changed}, ensure_ascii=False, indent=2))
        return 1 if (removed or changed) else 0
    print(json.dumps(current, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
