#!/usr/bin/env python3
"""Package this repository as dist/StremioKFast-<version>.wgt (unsigned).

Install it with Apps2Samsung's custom .wgt option (it signs with your Samsung certificate),
or with Tizen Studio.
"""
import os
import re
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ['config.xml', 'index.html', 'tizenbrew.html', 'icon.png', 'css', 'js', 'service',
         'LICENSE', 'README.md', 'CHANGELOG.md']


def main():
    config = open(os.path.join(ROOT, 'config.xml'), encoding='utf-8').read()
    version = re.search(r'<widget[^>]*?\sversion="([\d.]+)"', config, re.S).group(1)
    out_dir = os.path.join(ROOT, 'dist')
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, 'StremioKFast-%s.wgt' % version)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for item in FILES:
            src = os.path.join(ROOT, item)
            if os.path.isdir(src):
                for d, _, names in os.walk(src):
                    for name in sorted(names):
                        p = os.path.join(d, name)
                        z.write(p, os.path.relpath(p, ROOT).replace(os.sep, '/'))
            elif os.path.exists(src):
                z.write(src, item)
    print('Built', out)


if __name__ == '__main__':
    main()
