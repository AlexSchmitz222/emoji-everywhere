// SPDX-License-Identifier: GPL-2.0-or-later
//
// Desktop-neutraler Kern für Extension und Einstellungen: nur Entscheidungen,
// Regeln und Berechnungen. KEINE gi://- oder resource://-Importe, damit dieselbe
// Logik auch für ein anderes Frontend (z. B. KDE Plasma) taugt und sich mit node
// testen lässt (tests/core.test.mjs). Plattformzugriffe stecken in platform.js.

export const ENGINE_ID = 'emoji-everywhere';
export const DBUS = Object.freeze({
    name: 'io.github.EmojiEverywhere',
    path: '/io/github/EmojiEverywhere',
    iface: 'io.github.EmojiEverywhere',
});
/** An die Engine gemeldet, wenn ein Eingabefeld der Desktop-Shell selbst den Fokus hat. */
export const SHELL_ENTRY = ':shell-entry';
export const HALF_LIFE_DAYS = 14;  // wie in composer.py
export const MAX_RESTARTS_PER_MIN = 3;

// ------------------------------------------------------------ Fokus / Engine

/** Was der Engine als "fokussierte App" gemeldet wird. */
export function focusReport({inShellEntry, appId}) {
    return inShellEntry ? SHELL_ENTRY : (appId ?? '');
}

/**
 * Soll die Eingabequelle neu aktiviert werden? Gibt den Grund zurück oder null.
 * ourSourceActive: Die Desktop-Shell zeigt unsere Eingabequelle als aktiv.
 * globalEngine: Engine, die IBus tatsächlich nutzt (null = unbekannt).
 */
export function reactivationReason({ourSourceActive, engineRunning, globalEngine}) {
    if (!ourSourceActive)
        return null;  // Nutzer hat bewusst etwas anderes gewählt
    if (!engineRunning)
        return 'Engine läuft nicht';
    if (globalEngine !== ENGINE_ID)
        return `IBus nutzt ${globalEngine ?? '?'} statt ${ENGINE_ID}`;
    return null;
}

/** Rate-Limit für Neu-Aktivierungen. Gibt {allowed, restarts} mit bereinigter Liste zurück. */
export function allowRestart(restarts, nowUs, max = MAX_RESTARTS_PER_MIN) {
    const recent = restarts.filter(t => nowUs - t < 60 * 1e6);
    if (recent.length >= max)
        return {allowed: false, restarts: recent};
    return {allowed: true, restarts: [...recent, nowUs]};
}

/**
 * Status für die Einstellungen. configured/active = null heißt: auf diesem Desktop
 * nicht feststellbar (dann wird es nicht bewertet).
 * Rückgabe: {state: 'success'|'warning'|'error', text, action: null|'restart'|'repair'}
 */
export function evaluateStatus({running, configured, active, ibusEngine, enabled}) {
    if (!running) {
        return {
            state: 'error',
            text: configured === false
                ? 'Läuft nicht und ist nicht als Eingabequelle eingerichtet (tools/build.sh install oder setup-engine.sh ausführen).'
                : 'Läuft nicht. Ein IBus-Neustart startet sie wieder.',
            action: configured === false ? null : 'restart',
        };
    }
    if (active === false) {
        return {
            state: 'warning',
            text: 'Läuft, aber 🙂 ist nicht die aktive Eingabequelle. Bitte umschalten (GNOME: Super+Leertaste).',
            action: null,
        };
    }
    if (ibusEngine && ibusEngine !== ENGINE_ID) {
        return {
            state: 'error',
            text: `IBus nutzt gerade „${ibusEngine}“ statt Emoji Everywhere – Vorschläge kommen so nicht an.`,
            action: 'repair',
        };
    }
    if (!enabled)
        return {state: 'warning', text: 'Läuft, Vorschläge sind aber ausgeschaltet.', action: null};
    return {state: 'success', text: 'Läuft und ist aktiv.', action: null};
}

// ------------------------------------------------------------ Eigene Kürzel

const CODE_RE = /^[\p{L}\p{N}_+-]+$/u;  // wie CODE_RE in engine.py

/** ":Shrug:" -> "shrug" */
export function normalizeCode(input) {
    return input.trim().toLowerCase().replace(/^:+|:+$/g, '');
}

export function isValidCode(code) {
    return CODE_RE.test(code);
}

/** Darf (code, text) gespeichert werden? oldCode = beim Bearbeiten das bisherige Kürzel. */
export function canSaveCode({code, text, codes, oldCode = null}) {
    return isValidCode(code) && text.trim() !== '' && (code === oldCode || !(code in codes));
}

/** Neue Kürzel-Tabelle nach Speichern (ohne die alte zu verändern). */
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

// ------------------------------------------------------------ Gelerntes

/** Gewicht nach Halbwertszeit (wie Usage in composer.py). */
export function decayed(score, ts, nowSec, halfLifeDays = HALF_LIFE_DAYS) {
    return score * 0.5 ** (Math.max(0, nowSec - ts) / (halfLifeDays * 86400));
}

/** usage.json-Inhalt -> [[emoji, gewicht, name], ...], schwerstes zuerst. */
export function usageItems(raw, nowSec) {
    return Object.entries(raw ?? {}).flatMap(([e, v]) => {
        const [score, ts] = Array.isArray(v) ? v : [v, nowSec];
        if (typeof score !== 'number' || typeof ts !== 'number')
            return [];
        const w = decayed(score, ts, nowSec);
        return w >= 0.05 ? [[e, w, '']] : [];
    }).sort((a, b) => b[1] - a[1]);
}

/** usage.json-Inhalt mit geändertem Gewicht (<= 0 entfernt). */
export function withWeight(raw, emoji, weight, nowSec) {
    const next = {...raw};
    if (weight <= 0)
        delete next[emoji];
    else
        next[emoji] = [weight, nowSec];
    return next;
}

// ------------------------------------------------------------ Sprachen & Listen

/** Dateinamen aus /usr/share/ibus/dicts -> Sprachcodes ("emoji-de.dict" -> "de"). */
export function languageCodes(fileNames) {
    return fileNames.map(n => n.match(/^emoji-(.+)\.dict$/)?.[1]).filter(Boolean);
}

/** Anzeigename einer Sprache (Intl ist Teil der JS-Engine, also überall vorhanden). */
export function languageName(code, uiLocale = 'de') {
    try {
        const name = new Intl.DisplayNames([uiLocale], {type: 'language'}).of(code.replace('_', '-'));
        if (name && name !== code)
            return name;
    } catch {
        // unbekannter Code
    }
    return code;
}

export function sortByLanguageName(codes, uiLocale = 'de') {
    return [...codes].sort((a, b) =>
        languageName(a, uiLocale).localeCompare(languageName(b, uiLocale), uiLocale));
}

export function added(list, item) {
    return list.includes(item) ? [...list] : [...list, item];
}

export function removed(list, item) {
    return list.filter(x => x !== item);
}

/** Einträge eines durchsuchbaren Auswahldialogs filtern. */
export function matchesQuery({title, subtitle = ''}, query) {
    const q = query.trim().toLowerCase();
    return !q || `${title} ${subtitle}`.toLowerCase().includes(q);
}
