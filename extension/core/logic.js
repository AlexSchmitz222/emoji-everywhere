// SPDX-License-Identifier: GPL-2.0-or-later
//
// Desktop-neutral core of the extension and its preferences: decisions, rules and
// calculations only. NO gi:// or resource:// imports, so the same logic would serve
// another frontend (e.g. KDE Plasma) and can be tested with node (tests/core.test.mjs).
// System access goes through the adapter in gnome/platform.js.

import {_, format} from './i18n.js';

export const ENGINE_ID = 'emoji-everywhere';
export const DBUS = Object.freeze({
    name: 'io.github.EmojiEverywhere',
    path: '/io/github/EmojiEverywhere',
    iface: 'io.github.EmojiEverywhere',
});
/** Reported to the engine while a text field of the desktop shell itself has the focus. */
export const SHELL_ENTRY = ':shell-entry';
export const HALF_LIFE_DAYS = 14;  // as in composer.py
export const MAX_RESTARTS_PER_MIN = 3;

// ------------------------------------------------------------ Focus / engine

/** What is reported to the engine as the "focused app". */
export function focusReport({inShellEntry, appId}) {
    return inShellEntry ? SHELL_ENTRY : (appId ?? '');
}

/**
 * Should the input source be activated again? Returns the reason (for the log) or null.
 * ourSourceActive: the desktop shell shows our input source as active.
 * globalEngine: the engine IBus actually uses (null = unknown).
 */
export function reactivationReason({ourSourceActive, engineRunning, globalEngine}) {
    if (!ourSourceActive)
        return null;  // the user chose something else on purpose
    if (!engineRunning)
        return 'engine not running';
    if (globalEngine !== ENGINE_ID)
        return `IBus uses ${globalEngine ?? '?'} instead of ${ENGINE_ID}`;
    return null;
}

/** Rate limit for reactivations. Returns {allowed, restarts} with the pruned list. */
export function allowRestart(restarts, nowUs, max = MAX_RESTARTS_PER_MIN) {
    const recent = restarts.filter(t => nowUs - t < 60 * 1e6);
    if (recent.length >= max)
        return {allowed: false, restarts: recent};
    return {allowed: true, restarts: [...recent, nowUs]};
}

/**
 * Status for the preferences. configured/active = null means: cannot be determined on
 * this desktop (then it is not judged).
 * Returns {state: 'success'|'warning'|'error', text, action: null|'restart'|'repair'}
 */
export function evaluateStatus({running, configured, active, ibusEngine, enabled}) {
    if (!running) {
        return {
            state: 'error',
            text: configured === false
                ? _('Not running and not set up as an input source (run tools/build.sh install or setup-engine.sh).')
                : _('Not running. Restarting IBus starts it again.'),
            action: configured === false ? null : 'restart',
        };
    }
    if (active === false) {
        return {
            state: 'warning',
            text: _('Running, but 🙂 is not the active input source. Please switch (GNOME: Super+Space).'),
            action: null,
        };
    }
    if (ibusEngine && ibusEngine !== ENGINE_ID) {
        return {
            state: 'error',
            text: format(_('IBus is using “%s” instead of Emoji Everywhere, so no suggestions appear.'), ibusEngine),
            action: 'repair',
        };
    }
    if (!enabled)
        return {state: 'warning', text: _('Running, but suggestions are turned off.'), action: null};
    return {state: 'success', text: _('Running and active.'), action: null};
}

// ------------------------------------------------------------ Custom codes

const CODE_RE = /^[\p{L}\p{N}_+-]+$/u;  // like CODE_RE in engine.py

/** ":Shrug:" -> "shrug" */
export function normalizeCode(input) {
    return input.trim().toLowerCase().replace(/^:+|:+$/g, '');
}

export function isValidCode(code) {
    return CODE_RE.test(code);
}

/** May (code, text) be saved? oldCode = the previous code when editing. */
export function canSaveCode({code, text, codes, oldCode = null}) {
    return isValidCode(code) && text.trim() !== '' && (code === oldCode || !(code in codes));
}

/** New code table after saving (the old one is left unchanged). */
export function withCode(codes, {code, text, oldCode = null}) {
    const next = {...codes};
    if (oldCode)
        delete next[oldCode];
    next[code] = text.trim();
    return next;
}

export function withoutCode(codes, code) {
    const next = {...codes};
    delete next[code];
    return next;
}

// ------------------------------------------------------------ Learned emoji

/** Weight after decay with the half-life (like Usage in composer.py). */
export function decayed(score, ts, nowSec, halfLifeDays = HALF_LIFE_DAYS) {
    return score * 0.5 ** (Math.max(0, nowSec - ts) / (halfLifeDays * 86400));
}

/** usage.json content -> [[emoji, weight, name], ...], heaviest first. */
export function usageItems(raw, nowSec) {
    return Object.entries(raw ?? {}).flatMap(([e, v]) => {
        const [score, ts] = Array.isArray(v) ? v : [v, nowSec];
        if (typeof score !== 'number' || typeof ts !== 'number')
            return [];
        const w = decayed(score, ts, nowSec);
        return w >= 0.05 ? [[e, w, '']] : [];
    }).sort((a, b) => b[1] - a[1]);
}

/** usage.json content with a changed weight (<= 0 removes the emoji). */
export function withWeight(raw, emoji, weight, nowSec) {
    const next = {...raw};
    if (weight <= 0)
        delete next[emoji];
    else
        next[emoji] = [weight, nowSec];
    return next;
}

// ------------------------------------------------------------ Languages and lists

/** File names in /usr/share/ibus/dicts -> language codes ("emoji-de.dict" -> "de"). */
export function languageCodes(fileNames) {
    return fileNames.map(n => n.match(/^emoji-(.+)\.dict$/)?.[1]).filter(Boolean);
}

/**
 * BCP 47 tag of a POSIX locale name, e.g. "de_DE.UTF-8" -> "de-DE"; "C"/"POSIX" -> "en".
 */
export function localeTag(posixName) {
    const tag = (posixName ?? '').split(/[.@]/)[0].replace('_', '-');
    return !tag || tag === 'C' || tag === 'POSIX' ? 'en' : tag;
}

/** Display name of a language (Intl is part of the JS engine, so available everywhere). */
export function languageName(code, uiLocale = 'en') {
    try {
        const name = new Intl.DisplayNames([uiLocale], {type: 'language'}).of(code.replace('_', '-'));
        if (name && name !== code)
            return name;
    } catch {
        // unknown code
    }
    return code;
}

export function sortByLanguageName(codes, uiLocale = 'en') {
    return [...codes].sort((a, b) =>
        languageName(a, uiLocale).localeCompare(languageName(b, uiLocale), uiLocale));
}

export function added(list, item) {
    return list.includes(item) ? [...list] : [...list, item];
}

export function removed(list, item) {
    return list.filter(x => x !== item);
}

// ---- actions for other extensions (Actions1, e.g. keyboard shortcuts in Quick Actions) ----

export const ACTIONS_PROVIDER = 'EmojiEverywhere';

/** The offered actions: [[id, 'activate', label]]. Contract: Quick Actions, HACKING.md "Actions1". */
export const emojiActions = () => [
    ['toggle', 'activate', _('Emoji input on or off')],
    ['toggle-app', 'activate', _('Emoji input in the active app on or off')],
];

/** Exceptions after switching the active app: excluded ↔ active. */
export const toggledExclusion = (list, appId) => (list.includes(appId) ? removed(list, appId) : added(list, appId));

/** Filters the entries of a searchable selection dialog. */
export function matchesQuery({title, subtitle = ''}, query) {
    const q = query.trim().toLowerCase();
    return !q || `${title} ${subtitle}`.toLowerCase().includes(q);
}
