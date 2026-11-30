"""Emoji-Datenbank: Discord-Kurzcodes + mehrsprachige CLDR-Namen aus IBus.

* ``data/shortcodes.json`` liegt im Projekt (Discord/Slack-artige Codes wie
  :joy:, :thumbsup:). Neu erzeugen mit ``python3 emojidb.py --shortcodes``
  (braucht ibus-typing-booster nur dafür).
* Namen und Schlagwörter jeder Sprache kommen zur Laufzeit aus
  ``/usr/share/ibus/dicts/emoji-<sprache>.dict`` und werden gecacht.
"""
import hashlib
import json
import os
import re
import sys

IBUS_DICTS = '/usr/share/ibus/dicts'
JOYPIXELS = '/usr/share/ibus-typing-booster/data/emoji.json'
HERE = os.path.dirname(os.path.abspath(__file__))
SHORTCODES = os.path.join(HERE, 'data', 'shortcodes.json')
CACHE_DIR = os.path.join(os.environ.get('XDG_CACHE_HOME', os.path.expanduser('~/.cache')),
                         'emoji-everywhere')
CACHE_VERSION = 1

SKIN_TONES = {chr(c) for c in range(0x1F3FB, 0x1F400)}
WORD = re.compile(r'^[\w+\-]+$')


def norm(e):
    """Vergleichsschlüssel: ohne Variation Selector-16."""
    return e.replace('️', '')


def snake(text):
    text = text.lower().replace('’', '').replace("'", '')
    return re.sub(r'[^\w+]+', '_', text).strip('_')


def available_languages():
    return sorted(f[6:-5] for f in os.listdir(IBUS_DICTS)
                  if f.startswith('emoji-') and f.endswith('.dict'))


def _load_dict(lang):
    import gi
    gi.require_version('IBus', '1.0')
    from gi.repository import IBus
    path = os.path.join(IBUS_DICTS, f'emoji-{lang}.dict')
    if not os.path.exists(path):
        print(f'emoji-everywhere: keine Emoji-Daten für Sprache {lang!r}', file=sys.stderr)
        return []
    return IBus.EmojiData.load(path)


def build(langs):
    """[[emoji, [kurzcodes], [schlagwörter]], ...] in CLDR-Reihenfolge.
    Englisch ist immer die Basis (Reihenfolge + Kategorien)."""
    with open(SHORTCODES, encoding='utf-8') as f:
        shortcodes = json.load(f)

    base = _load_dict('en')
    extra = [{norm(d.get_emoji()): d for d in _load_dict(l)} for l in langs if l != 'en']
    use_en = 'en' in langs

    out, seen = [], set()
    for d in base:
        e = d.get_emoji()
        cat = d.get_category()
        if not cat or cat == 'Component' or SKIN_TONES & set(e):
            continue
        key = norm(e)
        if key in seen:
            continue
        seen.add(key)

        codes = list(shortcodes.get(key, []))
        kw = []
        if use_en:
            codes.append(snake(d.get_description()))
            kw += d.get_annotations()
        for tbl in extra:
            g = tbl.get(key)
            if g:
                codes.append(snake(g.get_description()))
                kw += g.get_annotations()

        codes = list(dict.fromkeys(c for c in codes if c))
        kw = (k.strip().lower().replace(' ', '_') for k in kw)
        kw = [k for k in dict.fromkeys(kw) if WORD.match(k) and k not in codes]
        out.append([e, codes, kw])
    return out


def load(langs):
    """Wie build(), aber mit Cache in ~/.cache/emoji-everywhere."""
    langs = list(dict.fromkeys(langs)) or ['en']
    files = [SHORTCODES] + [os.path.join(IBUS_DICTS, f'emoji-{l}.dict') for l in ['en'] + langs]
    stamp = [CACHE_VERSION] + [(f, os.path.getmtime(f)) for f in files if os.path.exists(f)]
    key = hashlib.sha1(json.dumps(stamp).encode()).hexdigest()[:16]
    path = os.path.join(CACHE_DIR, f'db-{key}.json')
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        pass
    data = build(langs)
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        for old in os.listdir(CACHE_DIR):
            if old.startswith('db-'):
                os.remove(os.path.join(CACHE_DIR, old))
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
    except OSError as err:
        print(f'emoji-everywhere: Cache nicht schreibbar: {err}', file=sys.stderr)
    return data


def generate_shortcodes():
    with open(JOYPIXELS, encoding='utf-8') as f:
        src = json.load(f)
    out = {}
    for v in src.values():
        cp = v['code_points']['fully_qualified']
        e = ''.join(chr(int(x, 16)) for x in cp.split('-'))
        codes = [c.strip(':').lower() for c in [v['shortname']] + v.get('shortname_alternates', []) if c]
        if v.get('category') == 'flags':
            # :de:, :fi: ... würden sonst bei jeder 2-Buchstaben-Suche ganz oben stehen
            codes = [c for c in codes if len(c) > 2]
        if codes:
            out[norm(e)] = codes
    os.makedirs(os.path.dirname(SHORTCODES), exist_ok=True)
    with open(SHORTCODES, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=0, sort_keys=True)
    print(f'{len(out)} Kurzcodes nach {SHORTCODES} geschrieben')


if __name__ == '__main__':
    if '--shortcodes' in sys.argv:
        generate_shortcodes()
    elif '--languages' in sys.argv:
        print(' '.join(available_languages()))
    else:
        print(__doc__)
