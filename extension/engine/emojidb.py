# SPDX-License-Identifier: GPL-2.0-or-later
"""Emoji-Datenbank: Discord-Kurzcodes + mehrsprachige CLDR-Namen aus IBus.

* ``data/shortcodes.json`` liegt im Projekt (Discord/Slack-artige Codes wie
  :joy:, :thumbsup:), erzeugt aus Emojibase (MIT). Neu erzeugen:
  ``python3 emojidb.py --shortcodes <ordner>`` (siehe generate_shortcodes).
* Namen und Schlagwörter jeder Sprache kommen zur Laufzeit aus
  ``/usr/share/ibus/dicts/emoji-<sprache>.dict`` und werden gecacht.
"""
import hashlib
import json
import os
import re
import sys

IBUS_DICTS = '/usr/share/ibus/dicts'
HERE = os.path.dirname(os.path.abspath(__file__))
SHORTCODES = os.path.join(HERE, 'data', 'shortcodes.json')
CACHE_DIR = os.path.join(os.environ.get('XDG_CACHE_HOME', os.path.expanduser('~/.cache')),
                         'emoji-everywhere')
CACHE_VERSION = 5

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


def skin_variants(entries):
    """{neutral (norm): [Varianten hell..dunkel]} - nur Varianten mit EINER Hautfarbe
    (bei 🧑‍🤝‍🧑 & Co. also die 5 einheitlichen, nicht alle 25 Kombinationen)."""
    out = {}
    for e in entries:
        tones = [ch for ch in e if ch in SKIN_TONES]
        if not tones or len(set(tones)) != 1:
            continue
        base = norm(''.join(ch for ch in e if ch not in SKIN_TONES))
        lst = out.setdefault(base, [])
        if norm(e) not in {norm(v) for v in lst}:  # 🏃🏻‍♀️ und 🏃🏻‍♀ sind dasselbe
            lst.append(e)
    for lst in out.values():
        lst.sort(key=lambda v: next(ch for ch in v if ch in SKIN_TONES))
    return out


ZWJ = '\u200d'
GENDER = {'\u2640': 'Frau', '\u2642': 'Mann'}           # ♀ ♂ (per ZWJ angehängt)
PERSON = {'\U0001F468': 'Mann', '\U0001F469': 'Frau'}   # 👨 👩 (statt 🧑 vorne)
HAIR = {'\U0001F9B0': 'rote Haare', '\U0001F9B1': 'lockige Haare',
        '\U0001F9B3': 'weiße Haare', '\U0001F9B2': 'Glatze'}
DIRECTION = '\u27a1'                                    # ➡ (nach rechts schauend)
_GENDER_ORDER = ['Person', 'Frau', 'Mann']


def split_form(e):
    """Zerlegt ein Emoji ohne Hautfarbe in (neutrale Wurzel, Geschlecht, Haare,
    Richtung) - z. B. 🏃‍♀️‍➡️ -> (🏃, Frau, None, True), 👩‍⚕️ -> (🧑‍⚕️, Frau, ...)."""
    parts = norm(e).split(ZWJ)
    gender, hair, direction = 'Person', None, False
    if len(parts) > 1 and parts[-1] == DIRECTION:
        parts, direction = parts[:-1], True
    if len(parts) > 1 and parts[-1] in GENDER:
        gender, parts = GENDER[parts[-1]], parts[:-1]
    if parts[0] in PERSON:
        gender, parts = PERSON[parts[0]], ['\U0001F9D1'] + parts[1:]
    if len(parts) > 1 and parts[-1] in HAIR:
        hair, parts = HAIR[parts[-1]], parts[:-1]
    return ZWJ.join(parts), gender, hair, direction


def form_groups(emojis):
    """{neutrale Wurzel (norm): [[form, label], ...]} für Emoji mit Varianten nach
    Geschlecht, Haaren oder Blickrichtung. Nur Gruppen, deren Wurzel es gibt (👨‍👩‍👧
    hat z. B. keine "🧑‍👩‍👧"-Wurzel und bleibt für sich)."""
    by_norm = {}
    for e in emojis:
        by_norm.setdefault(norm(e), e)
    groups = {}
    for key, e in by_norm.items():
        root, gender, hair, direction = split_form(e)
        if root not in by_norm:
            continue
        label = ', '.join([gender] + ([hair] if hair else []) + (['nach rechts'] if direction else []))
        order = (direction, list(HAIR.values()).index(hair) + 1 if hair else 0,
                 _GENDER_ORDER.index(gender))
        groups.setdefault(root, []).append((order, e, label))
    out = {}
    for root, forms in groups.items():
        if len(forms) > 1:
            out[root] = [[e, label] for _, e, label in sorted(forms, key=lambda f: f[0])]
    return out


def build(langs):
    """[[emoji, [kurzcodes], [schlagwörter], [hautfarben], [[form, label], ...]], ...] in
    CLDR-Reihenfolge. Englisch ist immer die Basis (Reihenfolge + Kategorien)."""
    with open(SHORTCODES, encoding='utf-8') as f:
        shortcodes = json.load(f)

    base = _load_dict('en')
    extra = [{norm(d.get_emoji()): d for d in _load_dict(l)} for l in langs if l != 'en']
    use_en = 'en' in langs
    variants = skin_variants(d.get_emoji() for d in base)
    forms = form_groups(d.get_emoji() for d in base
                        if d.get_category() and d.get_category() != 'Component'
                        and not SKIN_TONES & set(d.get_emoji()))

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
        out.append([e, codes, kw, variants.get(key, []), forms.get(key, [])])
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


def generate_shortcodes(src_dir):
    """Baut data/shortcodes.json aus Emojibase-Daten (MIT, siehe data/LICENSE-emojibase).

    Erwartet in src_dir die Dateien aus emojibase-data@EMOJIBASE_VERSION:
    en_compact.json, en_shortcodes_iamcal.json, en_shortcodes_github.json,
    en_shortcodes_emojibase.json. Herunterladen z. B. mit:
      for f in compact shortcodes/iamcal shortcodes/github shortcodes/emojibase; do
        curl -sSfLo "en_${f//\\//_}.json" \\
          https://cdn.jsdelivr.net/npm/emojibase-data@18.0.0/en/$f.json; done
    """
    def load(name):
        with open(os.path.join(src_dir, name), encoding='utf-8') as f:
            return json.load(f)

    by_hex = {v['hexcode']: v['unicode'] for v in load('en_compact.json')}
    out = {}
    # Reihenfolge = Priorität: Slack/Discord-Stil zuerst, dann GitHub, dann Emojibase
    for preset in ('iamcal', 'github', 'emojibase'):
        for hexcode, codes in load(f'en_shortcodes_{preset}.json').items():
            e = by_hex.get(hexcode) or ''.join(chr(int(x, 16)) for x in hexcode.split('-'))
            if isinstance(codes, str):
                codes = [codes]
            if all('\U0001F1E6' <= ch <= '\U0001F1FF' for ch in e):
                # Flaggen: :de:, :fi: ... würden sonst jede 2-Buchstaben-Suche anführen
                codes = [c for c in codes if len(c) > 2]
            lst = out.setdefault(norm(e), [])
            lst += [c.lower() for c in codes if c and c.lower() not in lst]
    out = {k: v for k, v in out.items() if v}
    os.makedirs(os.path.dirname(SHORTCODES), exist_ok=True)
    with open(SHORTCODES, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=0, sort_keys=True)
    print(f'{len(out)} Kurzcodes nach {SHORTCODES} geschrieben')


if __name__ == '__main__':
    if '--shortcodes' in sys.argv:
        i = sys.argv.index('--shortcodes')
        if i + 1 >= len(sys.argv):
            sys.exit('Aufruf: emojidb.py --shortcodes <ordner-mit-emojibase-json>')
        generate_shortcodes(sys.argv[i + 1])
    elif '--languages' in sys.argv:
        print(' '.join(available_languages()))
    else:
        print(__doc__)
