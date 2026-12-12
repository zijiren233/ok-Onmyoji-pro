"""生成任务页拼音搜索用的静态汉字表 src/ui/pinyin_data.py。

语料：src/**/*.py 与 i18n/*/LC_MESSAGES/*.po 中出现的全部 CJK 字符（覆盖任务名、
分组名、描述与界面文案）；读音用 pypinyin（含多音字全部读音）。

运行（打包解释器无 pypinyin，先装到临时目录）：
    python -m pip install --target "%TEMP%\\pypinyin_gen" pypinyin
    PYTHONPATH="%TEMP%\\pypinyin_gen" python tools/gen_pinyin_table.py
"""
import io
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CJK = re.compile(r'[\u4e00-\u9fff]')


def corpus_chars():
    chars = set()
    targets = list((REPO / 'src').rglob('*.py'))
    targets += list((REPO / 'i18n').rglob('*.po'))
    targets += [REPO / 'AGENTS.md', REPO / 'README.md']
    for path in targets:
        if not path.is_file():
            continue
        with io.open(path, encoding='utf-8', errors='replace') as f:
            chars.update(CJK.findall(f.read()))
    return sorted(chars)


def main():
    from pypinyin import Style, pinyin

    table = {}
    missing = []
    for ch in corpus_chars():
        readings = pinyin(ch, heteronym=True, style=Style.NORMAL, errors=lambda x: [None])
        syllables = [r[0] for r in readings if r[0]]
        if not syllables:
            missing.append(ch)
            continue
        primary = syllables[0]
        variants = ''.join(dict.fromkeys(syllables))
        table[ch] = (primary, variants)

    out = REPO / 'src' / 'ui' / 'pinyin_data.py'
    lines = [
        '"""任务名/分组名拼音搜索的静态汉字表（tools/gen_pinyin_table.py 生成，勿手改）。',
        '',
        '值 = (主读音, 全部读音连写)；多音字含全部读音，覆盖语料外的字不生效',
        '（退化为子串匹配）。重新生成：见 gen_pinyin_table.py 文件头注释。',
        '"""',
        'PINYIN = {',
    ]
    for ch, (primary, variants) in table.items():
        lines.append(f'    {ch!r}: ({primary!r}, {variants!r}),')
    lines.append('}')
    with io.open(out, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    print(f'汉字 {len(table)} 个，缺读音 {len(missing)} 个 → {out}')
    if missing:
        print('缺读音（非汉字读音表覆盖）：', ''.join(missing)[:80])


if __name__ == '__main__':
    main()
