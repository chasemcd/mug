/**
 * The debug drawer: what the run is saying about itself, on the screen it is on.
 *
 * A study that runs a model partner is opaque in exactly the place a researcher
 * needs to see: the seat was asked something, something came back, and an action
 * was or was not read out of it. None of that reaches a participant's screen, and
 * it should not -- so this is built only when the server says it is in debug mode,
 * and a server that is not says nothing and answers nothing.
 *
 * **It shares nothing with the participant's transport.** The notes are polled
 * over plain HTTP. A debugging aid that can break the run it is watching is worse
 * than no debugging aid, so nothing here touches the websocket, the frame
 * protocol, or the canvas.
 *
 * It draws **over** the study rather than beside it. The picture a participant
 * plays is sized by the study; a panel that took part of the width would resize
 * the game to make room for a debugging aid, which is the wrong way round.
 *
 * These modules use ASD-STE100 Simplified Technical English.
 */
/** How often the drawer asks what has happened, in milliseconds. */
const EVERY = 500;
/** How many notes the drawer keeps on the screen before it drops the oldest. */
const KEEP = 400;
/** The fields long enough to want a box of their own. */
const LONG = new Set([
    'payload',
    'output',
    'reply',
    'prompt',
    'thought',
    'text',
    'input',
]);
/** The families a reader filters by; none selected means every one of them. */
const FAMILIES = ['model', 'agent', 'round', 'chat', 'generation'];
/** The kinds that are a fault, coloured apart from the rest. */
const BAD = new Set([
    'model.error',
    'model.raised',
    'agent.unreadable',
    'agent.fallback',
    'round.failed',
    'generation.missing',
]);
function el(tag, className, text) {
    const made = document.createElement(tag);
    if (className !== undefined)
        made.className = className;
    if (text !== undefined)
        made.textContent = text;
    return made;
}
/** Render one field value as the text a person reads. */
function isReply(value) {
    return (typeof value === 'object' &&
        value !== null &&
        typeof value.text === 'string');
}
function readable(value) {
    if (value === null || value === undefined)
        return '-';
    if (typeof value === 'string')
        return value;
    return JSON.stringify(value, null, 2);
}
/**
 * The prompt out of a model payload, when the payload is the shape every provider
 * reads. A study that sends its own shape gets the whole payload instead, which is
 * the honest answer: the client must not pretend to understand it.
 */
function prompt(payload) {
    if (typeof payload !== 'object' || payload === null)
        return null;
    const messages = payload.messages;
    if (!Array.isArray(messages))
        return null;
    return messages
        .map((one) => {
        var _a, _b;
        const turn = one;
        return String((_a = turn.role) !== null && _a !== void 0 ? _a : '?') + ': ' + String((_b = turn.content) !== null && _b !== void 0 ? _b : '');
    })
        .join('\n\n');
}
/** Build the drawer on a host element and start reading. */
export function startDebug(host, get, ticker) {
    const drawer = el('aside', 'debug');
    drawer.dataset.testid = 'debug-panel';
    drawer.dataset.open = 'false';
    drawer.setAttribute('aria-label', 'What the run is doing');
    const toggle = el('button', 'debug__toggle', 'debug `');
    toggle.dataset.testid = 'debug-toggle';
    toggle.type = 'button';
    toggle.setAttribute('aria-expanded', 'false');
    const head = el('div', 'debug__head');
    const line = el('p', 'debug__status', 'reading...');
    line.dataset.testid = 'debug-status';
    const kinds = el('div', 'debug__kinds');
    head.appendChild(line);
    head.appendChild(kinds);
    // Who is shown: one button a seat, made as the seats are first heard from. A
    // table of two models writes two interleaved streams, and the question a reader
    // brings is almost always about one chef. Empty means everybody.
    const whos = el('div', 'debug__kinds');
    whos.dataset.testid = 'debug-whos';
    head.appendChild(whos);
    const following = new Set();
    const known = new Set();
    const list = el('div', 'debug__notes');
    list.dataset.testid = 'debug-notes';
    drawer.appendChild(head);
    drawer.appendChild(list);
    host.appendChild(toggle);
    host.appendChild(drawer);
    const showing = new Set();
    const shown = (family, who) => (showing.size === 0 || showing.has(family)) &&
        (following.size === 0 || following.has(who));
    const refilter = () => {
        var _a, _b;
        for (const note of Array.from(list.children)) {
            const row = note;
            row.hidden = !shown((_a = row.dataset.family) !== null && _a !== void 0 ? _a : '', (_b = row.dataset.who) !== null && _b !== void 0 ? _b : '');
        }
    };
    const meet = (who) => {
        if (who === '' || known.has(who))
            return;
        known.add(who);
        const button = el('button', 'debug__kind', who);
        button.type = 'button';
        button.dataset.who = who;
        button.setAttribute('aria-pressed', 'false');
        button.addEventListener('click', () => {
            if (following.has(who))
                following.delete(who);
            else
                following.add(who);
            button.setAttribute('aria-pressed', String(following.has(who)));
            refilter();
        });
        whos.appendChild(button);
    };
    for (const family of FAMILIES) {
        const button = el('button', 'debug__kind', family);
        button.type = 'button';
        button.dataset.family = family;
        button.setAttribute('aria-pressed', 'false');
        button.addEventListener('click', () => {
            if (showing.has(family))
                showing.delete(family);
            else
                showing.add(family);
            button.setAttribute('aria-pressed', String(showing.has(family)));
            refilter();
        });
        kinds.appendChild(button);
    }
    const open = (on) => {
        drawer.dataset.open = String(on);
        toggle.setAttribute('aria-expanded', String(on));
    };
    toggle.addEventListener('click', () => open(drawer.dataset.open !== 'true'));
    // The backtick is the key, because it is the one key on the board that no study
    // binds to a move. A key a game reads would make the drawer cost the participant
    // a step every time it was opened.
    window.addEventListener('keydown', (event) => {
        if (event.key !== '`')
            return;
        event.preventDefault();
        open(drawer.dataset.open !== 'true');
    });
    function draw(note) {
        var _a, _b, _c;
        const family = (_a = note.kind.split('.')[0]) !== null && _a !== void 0 ? _a : '';
        const row = el('div', 'debug__note');
        row.dataset.family = family;
        row.dataset.kind = note.kind;
        row.dataset.who = note.subject;
        meet(note.subject);
        if (BAD.has(note.kind))
            row.dataset.bad = 'true';
        row.hidden = !shown(family, note.subject);
        const top = el('p', 'debug__field');
        top.appendChild(el('span', 'debug__when', note.at.slice(11, 23) + ' '));
        top.appendChild(el('span', 'debug__what', note.kind));
        if (note.subject !== '') {
            top.appendChild(el('span', 'debug__who', ' ' + note.subject));
        }
        row.appendChild(top);
        for (const [name, value] of Object.entries((_b = note.fields) !== null && _b !== void 0 ? _b : {})) {
            if (value === null && name !== 'text')
                continue;
            // A reply is its lines, read as the study reads them, not the JSON around
            // them; a prompt is the messages the provider was sent.
            const words = name === 'payload'
                ? ((_c = prompt(value)) !== null && _c !== void 0 ? _c : readable(value))
                : name === 'output' && isReply(value)
                    ? value.text
                    : readable(value);
            if (LONG.has(name) || words.length > 80) {
                row.appendChild(el('p', 'debug__name', name));
                row.appendChild(el('pre', 'debug__long', words));
            }
            else {
                const field = el('p', 'debug__field');
                field.appendChild(el('span', 'debug__name', name + ' '));
                field.appendChild(document.createTextNode(words));
                row.appendChild(field);
            }
        }
        list.appendChild(row);
    }
    let seen = 0;
    let missed = false;
    async function read() {
        var _a, _b, _c, _d, _e;
        let answer;
        try {
            const got = await get('/_debug/notes?since=' + String(seen));
            if (!got.ok)
                throw new Error(String(got.status));
            answer = (await got.json());
        }
        catch (error) {
            line.textContent = 'not reading -- ' + error.message;
            return;
        }
        // A reader that has fallen behind the ring is told, rather than left to read
        // the gap as a run that went quiet.
        if (seen > 0 && ((_a = answer.first_held) !== null && _a !== void 0 ? _a : 0) > seen + 1 && !missed) {
            missed = true;
            list.appendChild(el('p', 'debug__gap', '-- some notes were dropped (the panel fell behind)'));
        }
        const bottom = list.scrollHeight - list.scrollTop - list.clientHeight < 40;
        for (const note of (_b = answer.notes) !== null && _b !== void 0 ? _b : []) {
            draw(note);
            seen = Math.max(seen, note.sequence);
        }
        while (list.children.length > KEEP && list.firstChild !== null) {
            list.removeChild(list.firstChild);
        }
        // Follow the tail only when the reader is already at it. Somebody scrolled up
        // reading a prompt must not be dragged back down by the next note.
        if (bottom)
            list.scrollTop = list.scrollHeight;
        line.textContent =
            String((_c = answer.written) !== null && _c !== void 0 ? _c : 0) +
                ' notes | ' +
                String((_d = answer.open_sessions) !== null && _d !== void 0 ? _d : 0) +
                '/' +
                String((_e = answer.max_sessions) !== null && _e !== void 0 ? _e : 0) +
                ' sessions';
    }
    void read();
    const handle = ticker.every(() => void read(), EVERY);
    return {
        open,
        read,
        stop: () => ticker.stop(handle),
    };
}
/**
 * Ask the server whether it is watching, and build the drawer when it is. A server
 * that is not in debug mode has no such path, so the answer is a 404 and nothing is
 * built -- which is the whole gate: a participant's client cannot show what the
 * server does not serve.
 */
export async function debugIfServed(host, get, ticker) {
    try {
        const got = await get('/_debug');
        if (!got.ok)
            return null;
    }
    catch {
        return null;
    }
    return startDebug(host, get, ticker);
}
