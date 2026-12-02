// SPDX-License-Identifier: GPL-2.0-or-later
// Tests für den desktop-neutralen Kern. Start: node --test tests/
import assert from 'node:assert/strict';
import {test} from 'node:test';

import * as core from '../extension/core/logic.js';

test('focusReport: Shell-Eingabefeld hat Vorrang', () => {
    assert.equal(core.focusReport({inShellEntry: true, appId: 'firefox.desktop'}), core.SHELL_ENTRY);
    assert.equal(core.focusReport({inShellEntry: false, appId: 'firefox.desktop'}), 'firefox.desktop');
    assert.equal(core.focusReport({inShellEntry: false, appId: null}), '');
});

test('reactivationReason', () => {
    const r = core.reactivationReason;
    assert.equal(r({ourSourceActive: false, engineRunning: false, globalEngine: null}), null);
    assert.equal(r({ourSourceActive: true, engineRunning: true, globalEngine: core.ENGINE_ID}), null);
    assert.equal(r({ourSourceActive: true, engineRunning: false, globalEngine: null}), 'Engine läuft nicht');
    assert.match(r({ourSourceActive: true, engineRunning: true, globalEngine: 'xkb:us::eng'}), /xkb:us::eng/);
});

test('allowRestart: höchstens 3 pro Minute', () => {
    let restarts = [];
    const t0 = 1_000_000_000;
    for (let i = 0; i < 3; i++) {
        const res = core.allowRestart(restarts, t0 + i);
        assert.ok(res.allowed);
        restarts = res.restarts;
    }
    assert.equal(core.allowRestart(restarts, t0 + 10).allowed, false);
    assert.ok(core.allowRestart(restarts, t0 + 61 * 1e6).allowed);  // eine Minute später wieder
});

test('evaluateStatus', () => {
    const s = core.evaluateStatus;
    const base = {running: true, configured: true, active: true, ibusEngine: core.ENGINE_ID, enabled: true};
    assert.equal(s(base).state, 'success');
    assert.deepEqual(s({...base, running: false}).action, 'restart');
    assert.equal(s({...base, running: false, configured: false}).action, null);
    assert.equal(s({...base, active: false}).state, 'warning');
    assert.equal(s({...base, ibusEngine: 'xkb:us::eng'}).action, 'repair');
    assert.equal(s({...base, enabled: false}).state, 'warning');
    // Desktop ohne Eingabequellen-Info (z. B. KDE): nur Engine + IBus zählen
    assert.equal(s({...base, configured: null, active: null}).state, 'success');
    assert.equal(s({...base, configured: null, active: null, running: false}).action, 'restart');
});

test('Kürzel: normalisieren, prüfen, speichern', () => {
    assert.equal(core.normalizeCode('  :Shrug: '), 'shrug');
    assert.ok(core.isValidCode('daumen_hoch'));
    assert.ok(core.isValidCode('grüße'));
    assert.ok(!core.isValidCode('ung ültig'));
    assert.ok(!core.isValidCode(''));
    const codes = {mfg: 'Mit freundlichen Grüßen'};
    assert.ok(core.canSaveCode({code: 'shrug', text: '¯\\_(ツ)_/¯', codes}));
    assert.ok(!core.canSaveCode({code: 'mfg', text: 'x', codes}));                // schon vergeben
    assert.ok(core.canSaveCode({code: 'mfg', text: 'x', codes, oldCode: 'mfg'})); // bearbeiten
    assert.ok(!core.canSaveCode({code: 'ok', text: '  ', codes}));
    assert.deepEqual(core.withCode(codes, {code: 'gruss', text: ' MfG ', oldCode: 'mfg'}), {gruss: 'MfG'});
    assert.deepEqual(core.withoutCode(codes, 'mfg'), {});
    assert.deepEqual(codes, {mfg: 'Mit freundlichen Grüßen'});  // Original unverändert
});

test('Gelerntes: Abklingen, Sortierung, altes Format, Gewicht setzen', () => {
    const now = 100 * 86400;
    const raw = {
        '👍': [4, now],
        '🔥': [4, now - 14 * 86400],  // eine Halbwertszeit alt -> 2
        '😂': 3,                      // altes Format: reiner Zähler
        'kaputt': ['x', 1],
        '🦄': [0.01, now],            // unter der Schwelle
    };
    const items = core.usageItems(raw, now);
    assert.deepEqual(items.map(i => i[0]), ['👍', '😂', '🔥']);
    assert.ok(Math.abs(items[2][1] - 2) < 1e-9);
    assert.deepEqual(core.withWeight(raw, '👍', 0, now)['👍'], undefined);
    assert.deepEqual(core.withWeight({}, '🎉', 2.5, now), {'🎉': [2.5, now]});
});

test('Sprachen', () => {
    assert.deepEqual(core.languageCodes(['emoji-de.dict', 'emoji-en_GB.dict', 'README']), ['de', 'en_GB']);
    assert.equal(core.languageName('fr'), 'Französisch');
    assert.equal(core.languageName('xx_YY_zz'), 'xx_YY_zz');
    assert.deepEqual(core.sortByLanguageName(['fr', 'de', 'en']), ['de', 'en', 'fr']);  // Deutsch, Englisch, Französisch
});

test('Listen und Suche', () => {
    assert.deepEqual(core.added(['a'], 'b'), ['a', 'b']);
    assert.deepEqual(core.added(['a'], 'a'), ['a']);
    assert.deepEqual(core.removed(['a', 'b'], 'a'), ['b']);
    assert.ok(core.matchesQuery({title: 'Firefox', subtitle: 'firefox_firefox.desktop'}, 'fire'));
    assert.ok(core.matchesQuery({title: 'Firefox'}, ''));
    assert.ok(!core.matchesQuery({title: 'Firefox'}, 'thunder'));
});

test('Kern hat keine Desktop-Importe', async () => {
    const {readFile} = await import('node:fs/promises');
    const src = await readFile(new URL('../extension/core/logic.js', import.meta.url), 'utf8');
    assert.doesNotMatch(src, /^\s*import\s/m);
});

test('Kern und Python-Engine nutzen dieselben Konstanten', async () => {
    const {readFile} = await import('node:fs/promises');
    const engine = await readFile(new URL('../extension/engine/engine.py', import.meta.url), 'utf8');
    const composer = await readFile(new URL('../extension/engine/composer.py', import.meta.url), 'utf8');
    assert.match(engine, new RegExp(`DBUS_NAME = '${core.DBUS.name}'`));
    assert.match(engine, new RegExp(`DBUS_PATH = '${core.DBUS.path}'`));
    assert.match(engine, new RegExp(`ENGINE_NAME = '${core.ENGINE_ID}'`));
    assert.match(engine, new RegExp(`SHELL_ENTRY = '${core.SHELL_ENTRY}'`));
    assert.match(composer, new RegExp(`HALF_LIFE_DAYS = ${core.HALF_LIFE_DAYS}\\b`));
});
