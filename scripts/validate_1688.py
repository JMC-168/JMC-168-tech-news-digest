"""Offline checks for the independent 1688 snapshot and inline scripts."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from bs4 import BeautifulSoup


def validate(path='1688.html'):
    text=Path(path).read_text(encoding='utf-8')
    assert not re.search(r'__[A-Z][A-Z0-9_]*__',text), 'Unresolved placeholder'
    soup=BeautifulSoup(text,'html.parser')
    meta=json.loads((Path(__file__).resolve().parents[1]/'data/1688_meta.json').read_text(encoding='utf-8'))
    expected='1688 数据拉取时间：'+meta['pulled_at']+'（北京时间）'
    assert expected in soup.get_text(), 'Independent 1688 pulled_at missing or changed'
    match=re.search(r'const ITEMS\s*=\s*',text)
    items,_=json.JSONDecoder().raw_decode(text[match.end():])
    assert items and all(len(item)==9 for item in items), 'Invalid 1688 product tuples'
    assert all(item[7].startswith(('https://','http://')) for item in items), 'Invalid product link'
    for selector in ('#menu-toggle-btn','#sidebar-drawer','#drawer-backdrop','#active-filter-strip','#active-filter-reset','#result-container','#date-pills [data-days="7_excl"]'):
        assert soup.select_one(selector), 'Missing control: '+selector
    assert not soup.select_one('#sidebar-drawer').has_attr('open')
    with tempfile.TemporaryDirectory(prefix='1688-js-') as directory:
        for index,script in enumerate(soup.select('script:not([src])')):
            file=Path(directory)/f'inline-{index}.js'
            file.write_text(script.get_text(),encoding='utf-8')
            subprocess.run(['node','--check',str(file)],check=True)
    print(f'[PASS] 1688: {len(items)} rows; independent timestamp, controls, placeholders and inline JS checked')


if __name__=='__main__':
    validate(sys.argv[1] if len(sys.argv)>1 else '1688.html')
