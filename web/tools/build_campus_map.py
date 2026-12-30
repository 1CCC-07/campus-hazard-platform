"""Generate a self-contained, fictional two-bank campus plan using only stdlib."""

from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET


OUTPUT = Path(__file__).resolve().parents[1] / 'assets' / 'campus-map.html'
ANCHORS = {'1教学楼', '2教学楼', '图书馆', '3实验楼', '2实验楼',
           '1宿', '2宿', '第一食堂', '体育馆', '行政楼'}
AREAS = {'dorm': '宿舍区', 'teach': '教学实验区', 'public': '公共服务区', 'sport': '体育区'}

# The 1100 × 1000 drawing uses local illustration units, not geographic coordinates.
def places():
    for i in range(29):
        yield f'{i + 1}宿', 'dorm', 90 + i % 5 * 86, 144 + i // 10 * 160 + i // 5 % 2 * 60
    for y, names in [
        (140, ['1教学楼', '2教学楼', '3教学楼']),
        (212, ['艺术楼', '设计楼', '语言楼']),
        (292, ['1实验楼', '2实验楼', '工程楼']),
        (364, ['3实验楼', '研究楼', '实训楼']),
        (465, ['创客工坊']),
    ]:
        for col, name in enumerate(names):
            yield name, 'teach', 630 + col * 150, y + (14 if y == 364 and col else 0)
    for y, names in [
        (570, ['图书馆', '自习室', '展览馆']),
        (656, ['第一食堂', '便利店', '医务室']),
        (750, ['书店', '社团之家', '音乐厅']),
        (834, ['服务站', '会务厅', '行政楼']),
    ]:
        for col, name in enumerate(names):
            yield name, 'public', 630 + col * 150, y
    yield '体育场', 'sport', 131, 701
    yield '体育馆', 'sport', 373, 839


# Fallback colors also apply when the HTML fragment is opened separately.
STYLE = '''
.cm-plan { font-family: "Microsoft YaHei", "PingFang SC", sans-serif; }
.cm-plan text { text-anchor:middle; fill:var(--cm-bld-label,#314052); font-size:18px; font-weight:600; }
.cm-plan .cm-title { text-anchor:start; font-size:29px; font-weight:700; letter-spacing:3px; }
.cm-plan .cm-note { fill:var(--cm-label,#526478); font-size:17px; font-weight:500; }
.cm-plan .cm-bank { fill:var(--cm-lawn,#c9e8d1); }
.cm-plan .cm-water { fill:none; stroke:var(--cm-lake,#8fd0f2); stroke-width:54; }
.cm-plan .cm-street { fill:none; stroke:var(--cm-road,#fff); stroke-linejoin:round; }
.cm-plan .cm-dorm { fill:var(--cm-dorm,#d9dee5); stroke:var(--cm-dorm-edge,#b2c0d2); }
.cm-plan .cm-teach { fill:var(--cm-teach,#aedcdd); stroke:var(--cm-teach-edge,#88c2c4); }
.cm-plan .cm-public { fill:var(--cm-public,#f3ce95); stroke:var(--cm-public-edge,#e0b377); }
.cm-plan .cm-sport { fill:var(--cm-sport,#f4de8e); stroke:var(--cm-sport-edge,#e3c868); }
.cm-plan .cm-court-border { fill:none; stroke:#ca755b; stroke-width:2; }
.cm-plan .cm-plaza { fill:var(--cm-plaza,#f3e7be); stroke:var(--cm-plaza-edge,#dfce9a); }
.cm-plan .cm-shade { fill:var(--cm-label,#526478); opacity:.15; }
.cm-plan .cm-lines { fill:none; stroke:white; stroke-width:2; opacity:.8; }
'''


def terrain(svg):
    svg.extend([
        '<rect width="1100" height="1000" fill="var(--cm-ground,#eaf6ec)"/>',
        '<defs><g id="cm-grove"><circle fill="var(--cm-label,#526478)" opacity=".15" cx="3" cy="4" r="9"/>'
        '<circle fill="var(--cm-tree,#b4dfbf)" stroke="var(--cm-teach-edge,#88c2c4)" r="9"/>'
        '<circle fill="#fff" opacity=".3" cx="-3" cy="-3" r="3"/></g></defs>',
        '<rect class="cm-bank" x="21" y="67" width="1058" height="872" rx="47"/>',
        '<rect x="39" y="84" width="1021" height="832" rx="30" fill="var(--cm-ground,#eaf6ec)"/>',
        '<path class="cm-bank" d="M476 69 Q435 323 479 465 T446 939 H566 Q631 715 580 494 T579 69Z"/>',
        '<path class="cm-water" d="M523 68 C467 284 573 430 525 600 S564 785 502 939"/>',
        '<path class="cm-lines" d="M516 99l-4 22m-8 61v21m31 123l3 29m-6 130v23m-13 128l-4 25m9 89l4 26m-8 85l-6 26"/>',
    ])
    main = ('M39 256H1061M39 588H472Q576 588 576 692H1061M39 911H1061'
            'M39 255V121Q39 91 70 91H462M583 91H1031Q1061 91 1061 121V911'
            'M39 256V911M39 416H471Q576 416 576 518H1061')
    for color, width, dash in [('var(--cm-road-edge,#d3ded6)', 23, ''),
                               ('var(--cm-road,#fff)', 19, ''),
                               ('var(--cm-road-dash,#c9d5dc)', 2, 'stroke-dasharray="10 9"')]:
        svg.append(f'<path d="{main}" fill="none" stroke="{color}" stroke-width="{width}" {dash}/>')
    svg.extend([
        '<path class="cm-street" stroke-width="9" d="M305 91V589M133 91V588M464 91V588M571 91V416M706 93V911M856 90V400M856 518V912M1011 91V910M237 589V911M237 793H467"/>',
        '<rect class="cm-plaza" x="737" y="428" width="256" height="66" rx="32"/>',
        '<path class="cm-lines" d="M763 437v48m8-48v48m185-48v48m8-48v48"/>',
        '<text class="cm-note" x="865" y="468">共享庭院</text>',
    ])
    for y in (108, 272, 431, 607, 886):
        for x in range(64, 455, 32):
            if y in (607, 886) or x % 5 in (0, 1):
                svg.append(f'<use href="#cm-grove" x="{x}" y="{y}"/>')
    for y in range(128, 898, 34):
        if min(abs(y - road) for road in (256, 518, 692)) > 17:
            svg.append(f'<use href="#cm-grove" x="1035" y="{y}"/>')
    for x in range(608, 1003, 29):
        svg.append(f'<use href="#cm-grove" x="{x}" y="885"/>')
    for x, y in [(429, 518), (449, 498), (420, 540), (445, 536), (403, 515)]:
        svg.append(f'<use href="#cm-grove" x="{x}" y="{y}"/>')


def sports(svg):
    # Oval track, grass pitch and two independent practice courts.
    svg.extend([
        '<rect class="cm-sport" x="59" y="622" width="158" height="244" rx="79"/>',
        '<rect class="cm-court-border" x="66" y="629" width="144" height="230" rx="72"/>',
        '<rect class="cm-court-border" x="74" y="637" width="128" height="214" rx="64"/>',
        '<rect class="cm-bank" x="83" y="647" width="110" height="194" rx="52"/>',
        '<path class="cm-lines" d="M92 680H184V808H92Z M92 744H184M118 681V698H158V681M118 808V791H158V808"/>',
        '<circle class="cm-lines" cx="138" cy="744" r="21"/>',
    ])
    for x in (270, 377):
        svg.extend([
            f'<g transform="translate({x} 632)">',
            '<rect class="cm-teach" width="90" height="138" rx="8"/>',
            '<path class="cm-court-border" d="M8 8H82V130H8ZM8 69H82M20 8V130M70 8V130"/>',
            '<path class="cm-lines" d="M20 39H70M20 98H70M45 39V98"/></g>',
        ])


def building(svg, name, area, x, y):
    if name == '体育场':
        svg.append('<text class="cm-label" x="138" y="773">体育场</text>')
        return
    # Leave space above each label for the interactive count button.
    width = {'dorm': 68, 'teach': 119, 'public': 118, 'sport': 162}[area]
    height = 49 if area == 'dorm' else 59
    left = x - width // 2
    top = y - 18
    radius = 6 if area == 'dorm' else 12
    svg.extend([
        f'<rect class="cm-shade" x="{left+3}" y="{top+4}" width="{width}" height="{height}" rx="{radius}"/>',
        f'<rect class="cm-{area}" x="{left}" y="{top}" width="{width}" height="{height}" rx="{radius}" stroke-width="2"/>',
        f'<path class="cm-lines" d="M{left+8} {top+6}h{width-16}"/>',
        f'<text class="cm-label" x="{x}" y="{y + (24 if area == "dorm" else 30)}">{name}</text>',
    ])


def render():
    svg = ['<svg class="adm-map-bg cm-plan" viewBox="0 0 1100 1000" role="img" aria-label="虚构校园示意图，非导航地图">',
           '<title>校园示意图 · 虚构布局</title>', f'<style>{STYLE}</style>']
    terrain(svg)
    sports(svg)
    index = ['<g id="cm-place-index" display="none" aria-hidden="true">']
    for name, area, x, y in places():
        xy = f'data-x="{x / 11:.1f}" data-y="{y / 10:.1f}"'
        index.append(f'<g data-place="{name}" data-area="{area}" {xy}/>')
        if name in ANCHORS:
            svg.append(f'<g data-building="{name}" {xy}>')
        building(svg, name, area, x, y)
        if name in ANCHORS:
            svg.append('</g>')
    svg.extend(index + ['</g>'])
    svg.extend([
        '<text class="cm-title" x="38" y="45">校园示意图</text>',
        '<text class="cm-note" x="931" y="42">虚构布局　·　不用于导航</text>',
    ])
    for i, (area, label) in enumerate(AREAS.items()):
        x = 120 + i * 243
        svg.append(f'<rect class="cm-{area}" x="{x}" y="959" width="25" height="22" rx="5"/>')
        svg.append(f'<text x="{x+94}" y="977">{label}</text>')
    return '\n'.join(svg + ['</svg>', ''])


def main():
    text = render()
    doc = ET.fromstring(text)
    points = doc.findall('.//*[@data-place]')
    names = {node.get('data-place') for node in points}
    assert len(names) == len(points) == 56
    assert Counter(p.get('data-area') for p in points) == {'dorm': 29, 'teach': 13, 'public': 12, 'sport': 2}
    assert {node.get('data-building') for node in doc.findall('.//*[@data-building]')} == ANCHORS <= names
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_bytes(text.encode('utf-8'))
    print(f'{OUTPUT.name}: {len(points)} places, {len(ANCHORS)} building anchors')


if __name__ == '__main__':
    main()
