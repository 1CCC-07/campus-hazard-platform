"""无需外部脚本、字体或样式的 OpenAPI 浏览页。"""
from html import escape
import json


def render(schema: dict) -> str:
    def block(label, payload):
        body = escape(json.dumps(payload, ensure_ascii=False, indent=2))
        return f'<details><summary>{escape(label)}</summary><pre>{body}</pre></details>'

    rows = [block(f'{verb.upper()}  {path}  ·  {op.get("summary", "")}', op)
            for path, methods in sorted(schema['paths'].items())
            for verb, op in methods.items() if isinstance(op, dict)]
    models = [block(name, spec) for name, spec in schema.get('components', {}).get('schemas', {}).items()]
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>接口索引 · 校园隐患随手拍</title><style>
body{max-width:960px;margin:3em auto;padding:0 5%;font:16px/1.6 system-ui;color:#183456}
a{color:#1360ba}details{border-top:1px solid #d6e3ef}summary{padding:.8em 0;cursor:pointer;
font:600 14px/1.6 monospace;overflow-wrap:anywhere}pre{padding:1em;background:#f1f6fa;overflow:auto}
</style><main><a href="/">返回工作台</a> · <a href="/openapi.json">完整定义</a>
<h1>接口索引</h1><p>点击展开请求参数和返回结构。使用浏览器的查找功能定位接口或模型。</p>
''' + ''.join(rows) + '<h2>数据模型</h2>' + ''.join(models) + '</main></html>'
