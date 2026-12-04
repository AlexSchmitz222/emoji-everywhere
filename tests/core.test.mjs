// SPDX-License-Identifier: GPL-2.0-or-later
// Tests for the desktop-neutral core. Run: node --test tests/
import assert from 'node:assert/strict';
import {readFile, readdir} from 'node:fs/promises';
import {test} from 'node:test';

import {setTranslator} from '../extension/core/i18n.js';
import * as core from '../extension/core/logic.js';
import {ENGINE_TEXTS} from '../extension/core/engineText.js';

const read = path => readFile(new URL(path, import.meta.url), 'utf8');

test('focusReport: a Shell text field takes precedence', () => {
    assert.equal(core.focusReport({inShellEntry: true, appId: 'firefox.desktop'}), core.SHELL_ENTRY);
    assert.equal(core.focusReport({inShellEntry: false, appId: 'firefox.desktop'}), 'firefox.desktop');
    assert.equal(core.focusReport({inShellEntry: false, appId: null}), '');
});

test('reactivationReason', () => {
    const r = core.reactivationReason;
    assert.equal(r({ourSourceActive: false, engineRunning: false, globalEngine: null}), null);
    assert.equal(r({ourSourceActive: true, engineRunning: true, globalEngine: core.ENGINE_ID}), null);
    assert.equal(r({ourSourceActive: true, engineRunning: false, globalEngine: null}), 'engine not running');
    assert.match(r({ourSourceActive: true, engineRunning: true, globalEngine: 'xkb:us::eng'}), /xkb:us::eng/);
});

test('allowRestart: at most 3 per minute', () => {
    let restarts = [];
    const t0 = 1_000_000_000;
    for (let i = 0; i < 3; i++) {
        const res = core.allowRestart(restarts, t0 + i);
        assert.ok(res.allowed);
        restarts = res.restarts;
    }
    assert.equal(core.allowRestart(restarts, t0 + 10).allowed, false);
    assert.ok(core.allowRestart(restarts, t0 + 61 * 1e6).allowed);  // allowed again a minute later
});

test('evaluateStatus', () => {
    const s = core.evaluateStatus;
    const base = {running: true, configured: true, active: true, ibusEngine: core.ENGINE_ID, enabled: true};
    assert.equal(s(base).state, 'success');
    assert.deepEqual(s({...base, running: false}).action, 'restart');
    assert.equal(s({...base, running: false, configured: false}).action, null);
    assert.equal(s({...base, active: false}).state, 'warning');
    assert.equal(s({...base, ibusEngine: 'xkb:us::eng'}).action, 'repair');
    assert.match(s({...base, ibusEngine: 'xkb:us::eng'}).text, /“xkb:us::eng”/);
    assert.equal(s({...base, enabled: false}).state, 'warning');
    // desktop without input source info (e.g. KDE): only engine and IBus count
    assert.equal(s({...base, configured: null, active: null}).state, 'success');
    assert.equal(s({...base, configured: null, active: null, running: false}).action, 'restart');
});

test('evaluateStatus texts are translated', () => {
    setTranslator(msgid => (msgid === 'Running and active.' ? 'Läuft und ist aktiv.' : msgid));
    try {
        const base = {running: true, configured: true, active: true, ibusEngine: core.ENGINE_ID, enabled: true};
        assert.equal(core.evaluateStatus(base).text, 'Läuft und ist aktiv.');
    } finally {
        setTranslator();
    }
});

test('custom codes: normalize, validate, save', () => {
    assert.equal(core.normalizeCode('  :Shrug: '), 'shrug');
    assert.ok(core.isValidCode('thumbs_up'));
    assert.ok(core.isValidCode('grüße'));
    assert.ok(!core.isValidCode('in valid'));
    assert.ok(!core.isValidCode(''));
    const codes = {br: 'Best regards'};
    assert.ok(core.canSaveCode({code: 'shrug', text: '¯\\_(ツ)_/¯', codes}));
    assert.ok(!core.canSaveCode({code: 'br', text: 'x', codes}));                // already taken
    assert.ok(core.canSaveCode({code: 'br', text: 'x', codes, oldCode: 'br'}));  // editing
    assert.ok(!core.canSaveCode({code: 'ok', text: '  ', codes}));
    assert.deepEqual(core.withCode(codes, {code: 'regards', text: ' BR ', oldCode: 'br'}), {regards: 'BR'});
    assert.deepEqual(core.withoutCode(codes, 'br'), {});
    assert.deepEqual(codes, {br: 'Best regards'});  // original unchanged
});

test('learned emoji: decay, order, old format, setting a weight', () => {
    const now = 100 * 86400;
    const raw = {
        '👍': [4, now],
        '🔥': [4, now - 14 * 86400],  // one half-life old -> 2
        '😂': 3,                      // old format: a plain counter
        'broken': ['x', 1],
        '🦄': [0.01, now],            // below the threshold
    };
    const items = core.usageItems(raw, now);
    assert.deepEqual(items.map(i => i[0]), ['👍', '😂', '🔥']);
    assert.ok(Math.abs(items[2][1] - 2) < 1e-9);
    assert.deepEqual(core.withWeight(raw, '👍', 0, now)['👍'], undefined);
    assert.deepEqual(core.withWeight({}, '🎉', 2.5, now), {'🎉': [2.5, now]});
});

test('languages', () => {
    assert.deepEqual(core.languageCodes(['emoji-de.dict', 'emoji-en_GB.dict', 'README']), ['de', 'en_GB']);
    assert.equal(core.languageName('fr'), 'French');
    assert.equal(core.languageName('fr', 'de'), 'Französisch');
    assert.equal(core.languageName('xx_YY_zz'), 'xx_YY_zz');
    assert.deepEqual(core.sortByLanguageName(['fr', 'de', 'en']), ['en', 'fr', 'de']);  // English, French, German
    assert.deepEqual(core.sortByLanguageName(['fr', 'de', 'en'], 'de'), ['de', 'en', 'fr']);  // Deutsch, Englisch, Französisch
    assert.equal(core.localeTag('de_DE.UTF-8'), 'de-DE');
    assert.equal(core.localeTag('sr_RS@latin'), 'sr-RS');
    assert.equal(core.localeTag('C'), 'en');
    assert.equal(core.localeTag(undefined), 'en');
});

test('lists and search', () => {
    assert.deepEqual(core.added(['a'], 'b'), ['a', 'b']);
    assert.deepEqual(core.added(['a'], 'a'), ['a']);
    assert.deepEqual(core.removed(['a', 'b'], 'a'), ['b']);
    assert.ok(core.matchesQuery({title: 'Firefox', subtitle: 'firefox_firefox.desktop'}, 'fire'));
    assert.ok(core.matchesQuery({title: 'Firefox'}, ''));
    assert.ok(!core.matchesQuery({title: 'Firefox'}, 'thunder'));
});

test('the core has no desktop imports', async () => {
    const dir = new URL('../extension/core/', import.meta.url);
    const names = await readdir(dir);
    const sources = await Promise.all(names.map(name => readFile(new URL(name, dir), 'utf8')));
    sources.forEach((src, i) => assert.doesNotMatch(src, /from\s+'(gi|resource):/, names[i]));
});

test('core and Python engine use the same constants', async () => {
    const engine = await read('../extension/engine/engine.py');
    const composer = await read('../extension/engine/composer.py');
    const metadata = JSON.parse(await read('../extension/metadata.json'));
    assert.match(engine, new RegExp(`DBUS_NAME = '${core.DBUS.name}'`));
    assert.match(engine, new RegExp(`DBUS_PATH = '${core.DBUS.path}'`));
    assert.match(engine, new RegExp(`ENGINE_NAME = '${core.ENGINE_ID}'`));
    assert.match(engine, new RegExp(`SHELL_ENTRY = '${core.SHELL_ENTRY}'`));
    assert.match(engine, new RegExp(`GETTEXT_DOMAIN = '${metadata['gettext-domain']}'`));
    assert.match(composer, new RegExp(`HALF_LIFE_DAYS = ${core.HALF_LIFE_DAYS}\\b`));
});

test('engine and setup texts are listed for translation', async () => {
    // Python: N_('…') and _('…'); setup-engine.sh: t '…' and say '…'
    const marked = new Set();
    const sources = await Promise.all(['engine.py', 'composer.py', 'emojidb.py']
        .map(file => read(`../extension/engine/${file}`)));
    for (const src of sources) {
        for (const m of src.matchAll(/\bN?_\('((?:[^'\\]|\\.)*)'\)/g))
            marked.add(m[1]);
    }
    const script = (await read('../extension/setup-engine.sh')).replace(/#.*$/gm, '');  // without comments
    for (const m of script.matchAll(/\b(?:t|say) '([^']*)'/g))
        marked.add(m[1]);
    assert.deepEqual([...marked].sort(), [...ENGINE_TEXTS].sort());
});

test('actions for other extensions: switch everywhere or in the active app', () => {
    assert.deepEqual(core.emojiActions().map(([id, kind]) => `${kind} ${id}`), ['activate toggle', 'activate toggle-app']);
    assert.deepEqual(core.toggledExclusion(['org.gnome.Ptyxis'], 'org.gnome.Ptyxis'), []);
    assert.deepEqual(core.toggledExclusion(['a'], 'b'), ['a', 'b']);
});
