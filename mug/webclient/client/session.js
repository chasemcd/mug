/**
 * The realtime session: the websocket lifecycle and the resume protocol.
 *
 * It opens the socket, tracks the stream cursor, persists the signed resume
 * token, dispatches each incoming frame to the driver, and reconnects after a
 * drop -- carrying the last cursor and the stored token, so a reconnection
 * resumes the same visit where it stopped. It sends `flow.advance` and
 * `game.capture` commands and server-game input frames.
 *
 * Every environment dependency is injected: the socket factory, the key-value
 * store for the resume token, the reconnect scheduler, and the command minter's
 * clock, random source, and hasher. The browser passes real ones; a test passes
 * fakes and drives the whole protocol without a browser.
 */
import { isP2PInboundType, parseP2PInboundFrame, } from './p2pWire.js';
import { ConnectionQuality } from './quality.js';
import { buildCommand } from './wire.js';
const RESUME_TOKEN_KEY = 'mug_resume_token';
/** The realtime session over one server. Call `start` to open the first socket. */
export class ParticipantSession {
    constructor(config) {
        this.config = config;
        this.socket = null;
        this.cursor = 0;
        // What this participant carries between activities, as the server last
        // delivered it, and the writes not yet heard about so a refusal can be undone.
        this.carried = new Map();
        this.inFlightState = new Map();
        this.socketEpoch = 0;
        this.sendTail = Promise.resolve();
        this.stopped = false;
        this.quality = new ConnectionQuality({
            now: config.env.now,
            randomBytes: config.env.randomBytes,
            schedule: config.schedule,
        }, {
            ping: (token) => void this.send(JSON.stringify({ type: 'ping', token })),
            measurement: (samples) => void this.send(JSON.stringify({ type: 'measurement', samples })),
        });
    }
    /** Add time the page spent in the background, for the next measurement. */
    reportHidden(millis) {
        this.quality.reportHidden(millis);
    }
    /** Open the socket and begin the session. */
    start() {
        if (this.stopped) {
            throw new Error('a stopped participant session cannot restart');
        }
        this.connect();
    }
    /** End the session and suppress its reconnect loop. Safe to call repeatedly. */
    stop() {
        if (this.stopped) {
            return;
        }
        this.stopped = true;
        this.quality.stop();
        this.socketEpoch += 1;
        const socket = this.socket;
        this.socket = null;
        socket === null || socket === void 0 ? void 0 : socket.close();
    }
    /** Send a command on a channel with a payload (for example `flow.advance`). */
    async sendCommand(channelKey, payload) {
        const frame = await buildCommand(this.config.env, channelKey, payload);
        await this.send(JSON.stringify(frame));
        return frame.command.command_id;
    }
    /**
     * Read one namespace of what this participant carries between activities.
     *
     * It is what the server last delivered, so a page reads it without asking for
     * it first. A namespace nobody has written yet reads as null.
     */
    readState(namespace) {
        var _a, _b;
        return (_b = (_a = this.carried.get(namespace)) === null || _a === void 0 ? void 0 : _a.value) !== null && _b !== void 0 ? _b : null;
    }
    /** Return the revision one namespace is held at, which a write must name. */
    stateRevision(namespace) {
        var _a, _b;
        return (_b = (_a = this.carried.get(namespace)) === null || _a === void 0 ? void 0 : _a.revision) !== null && _b !== void 0 ? _b : 0;
    }
    /**
     * Write one namespace against the revision that was read.
     *
     * The held revision moves forward at once, so a second write in the same
     * activity names what the first produced. A write the server refuses -- an
     * undeclared namespace, one the study keeps to itself, or a stale revision --
     * puts back what it replaced, so a page that lost a race is not left one
     * revision ahead and failing every write after it.
     */
    async writeState(namespace, value) {
        var _a, _b;
        const held = this.carried.get(namespace);
        const revision = (_a = held === null || held === void 0 ? void 0 : held.revision) !== null && _a !== void 0 ? _a : 0;
        this.carried.set(namespace, { value, revision: revision + 1 });
        const sent = await this.sendCommand('state.set', { namespace, value, revision });
        this.inFlightState.set(sent, {
            namespace,
            value: (_b = held === null || held === void 0 ? void 0 : held.value) !== null && _b !== void 0 ? _b : null,
            revision,
        });
    }
    rememberState(delivered) {
        var _a;
        if (!delivered)
            return;
        for (const [namespace, value] of Object.entries(delivered)) {
            const held = this.carried.get(namespace);
            this.carried.set(namespace, { value, revision: (_a = held === null || held === void 0 ? void 0 : held.revision) !== null && _a !== void 0 ? _a : 0 });
        }
    }
    stateRefused(commandId) {
        if (commandId === undefined)
            return false;
        const sent = this.inFlightState.get(commandId);
        if (!sent)
            return false;
        this.inFlightState.delete(commandId);
        this.carried.set(sent.namespace, {
            value: sent.value,
            revision: sent.revision,
        });
        return true;
    }
    /** Advance the flow with the collected form answers. */
    async sendAdvance(answers) {
        await this.sendCommand('flow.advance', { answers });
    }
    /** Send the pressed keys to the server stepping loop. */
    sendInput(keys) {
        void this.send(JSON.stringify({ type: 'input', keys }));
    }
    /**
     * Post one message to the conversation the session is in.
     *
     * A chat frame is not a command: the mount that owns the socket for the chat
     * activity records the message itself, on the participant's behalf, and answers
     * with the reply. So there is no receipt to await here, exactly as an input
     * frame has none.
     */
    sendChat(text, channel) {
        const frame = { type: 'chat', text };
        if (channel !== undefined) {
            frame['channel'] = channel;
        }
        void this.send(JSON.stringify(frame));
    }
    /** Ask the lobby for one change: a nickname, a team, or ready. */
    sendLobby(change) {
        void this.send(JSON.stringify({ type: 'lobby', ...change }));
    }
    /** Choose one of the candidate replies, and let the conversation go on from it.
     *
     * `choice` is the blinded handle of the reply the thread keeps. `verdict` says
     * what the participant meant by it: a tie or a both-bad verdict still names a
     * choice, because the conversation has to continue with one of them whatever
     * the judgement was.
     */
    sendChatCandidateChoice(choice, options = {}) {
        var _a, _b;
        const frame = {
            type: 'chat_candidate_choice',
            choice,
            verdict: (_a = options.verdict) !== null && _a !== void 0 ? _a : 'choice',
        };
        if ((_b = options.ratings) === null || _b === void 0 ? void 0 : _b.length) {
            frame['ratings'] = options.ratings;
        }
        if (options.responseTimeMs !== undefined) {
            frame['response_time_ms'] = Math.max(0, Math.round(options.responseTimeMs));
        }
        if (options.idempotencyKey !== undefined) {
            frame['idempotency_key'] = options.idempotencyKey;
        }
        void this.send(JSON.stringify(frame));
    }
    /** Pass on this turn's choice; the thread goes on with the reply shown first. */
    sendChatCandidateSkip() {
        void this.send(JSON.stringify({ type: 'chat_candidate_skip' }));
    }
    /** Go on to the next round of a game activity, after the interval screen. */
    sendIntervalDone() {
        void this.send(JSON.stringify({ type: 'interval_done' }));
    }
    /** Send the participant's version of the shared document of a workspace. */
    sendDoc(text) {
        void this.send(JSON.stringify({ type: 'doc', text }));
    }
    /** Leave the conversation, so the flow moves on to the next activity. */
    sendChatEnd() {
        void this.send(JSON.stringify({ type: 'chat_end' }));
    }
    /**
     * Answer the comparison the session is at, naming the option by its handle.
     *
     * The key is the participant's own idempotency key and the caller keeps it for
     * the whole answer: a retry under the same key replays to the first receipt, so
     * a receipt lost to a dropped connection never costs a second recorded choice.
     */
    sendComparisonResponse(handle, idempotencyKey) {
        void this.send(JSON.stringify({
            type: 'comparison_response',
            choice: handle,
            idempotency_key: idempotencyKey,
        }));
    }
    /**
     * Send one ephemeral P2P control only on the socket that created its callback.
     *
     * `false` means a reconnect or stop fenced the caller before the send reached
     * the socket.
     */
    sendP2P(frame, socketEpoch) {
        return this.send(JSON.stringify(frame), socketEpoch);
    }
    /** Close only the current socket for a failed P2P attempt. */
    closeP2PSocket(socketEpoch) {
        const socket = this.socket;
        if (socket === null || socketEpoch !== this.socketEpoch) {
            return false;
        }
        socket.close();
        return true;
    }
    /** Forget the stored resume token, so a later visit starts fresh. */
    clearResumeToken() {
        this.config.store.remove(RESUME_TOKEN_KEY);
    }
    buildUrl() {
        const { endpoint, store } = this.config;
        const token = store.get(RESUME_TOKEN_KEY);
        const resume = token ? '&resume_token=' + encodeURIComponent(token) : '';
        const launch = endpoint.ticket
            ? '&ticket=' + encodeURIComponent(endpoint.ticket)
            : '';
        const person = endpoint.participant
            ? '&participant=' + encodeURIComponent(endpoint.participant)
            : '';
        return endpoint.wsBase + '/ws?resume_from=' + this.cursor + resume + launch + person;
    }
    connect() {
        if (this.stopped) {
            return;
        }
        const socket = this.config.connect(this.buildUrl());
        const epoch = this.socketEpoch + 1;
        this.socketEpoch = epoch;
        this.socket = socket;
        this.sendTail = Promise.resolve();
        socket.onMessage((data) => {
            if (this.isCurrent(socket, epoch)) {
                this.receive(data, socket, epoch);
            }
        });
        socket.onClose(() => {
            var _a;
            if (!this.isCurrent(socket, epoch)) {
                return;
            }
            this.socket = null;
            this.quality.stop();
            this.config.handlers.onClose(epoch);
            if (this.stopped) {
                return;
            }
            const delay = (_a = this.config.reconnectMillis) !== null && _a !== void 0 ? _a : 1000;
            this.config.schedule(() => this.connect(), delay);
        });
        socket.onError(() => {
            if (this.isCurrent(socket, epoch)) {
                socket.close();
            }
        });
    }
    receive(data, socket, epoch) {
        var _a, _b, _c, _d, _e, _f, _g, _h, _j, _k, _l, _m, _o, _p, _q, _r, _s, _t, _u, _v, _w, _x, _y, _z, _0, _1, _2, _3, _4;
        let decoded;
        try {
            decoded = JSON.parse(data);
        }
        catch {
            this.rejectWire(socket, 'the server sent invalid JSON');
            return;
        }
        if (isP2PInboundType(decoded)) {
            try {
                this.config.handlers.onP2P(parseP2PInboundFrame(decoded), epoch);
            }
            catch (error) {
                this.rejectWire(socket, 'invalid P2P frame: ' + String(error));
            }
            return;
        }
        if (decoded === null || typeof decoded !== 'object' || Array.isArray(decoded)) {
            this.rejectWire(socket, 'the server sent a non-object frame');
            return;
        }
        const message = decoded;
        switch (message.type) {
            case 'handshake_ack': {
                this.cursor = (_a = message.resume_cursor) !== null && _a !== void 0 ? _a : this.cursor;
                if (message.resume_token) {
                    this.config.store.set(RESUME_TOKEN_KEY, message.resume_token);
                }
                // Pin the deployment revision this build accepted. A client made for a
                // revision the server no longer serves is refused rather than left to
                // run on against a study it was not built for.
                if (message.deployment) {
                    void this.send(JSON.stringify({
                        type: 'client_handshake',
                        accepted_deployment: message.deployment,
                    }));
                }
                // A screening study says how often to measure; a study that declares no
                // screen says nothing, and this client then sends no sample at all.
                if (message.screening) {
                    this.quality.start((_b = message.screening.sample_every_ms) !== null && _b !== void 0 ? _b : 10000);
                }
                this.config.handlers.onHandshake(message);
                break;
            }
            case 'pong':
                this.quality.onPong((_c = message.token) !== null && _c !== void 0 ? _c : '');
                break;
            case 'screening':
                (_e = (_d = this.config.handlers).onScreening) === null || _e === void 0 ? void 0 : _e.call(_d, message);
                break;
            case 'interval':
                (_g = (_f = this.config.handlers).onInterval) === null || _g === void 0 ? void 0 : _g.call(_f, message);
                break;
            case 'chat_pending':
                (_j = (_h = this.config.handlers).onChatPending) === null || _j === void 0 ? void 0 : _j.call(_h, message);
                break;
            case 'chat_notice':
                (_l = (_k = this.config.handlers).onChatNotice) === null || _l === void 0 ? void 0 : _l.call(_k, message);
                break;
            case 'doc':
                (_o = (_m = this.config.handlers).onDoc) === null || _o === void 0 ? void 0 : _o.call(_m, message);
                break;
            case 'chat_quiet':
                (_q = (_p = this.config.handlers).onChatQuiet) === null || _q === void 0 ? void 0 : _q.call(_p, message);
                break;
            case 'chat_candidates':
                (_s = (_r = this.config.handlers).onChatCandidates) === null || _s === void 0 ? void 0 : _s.call(_r, message);
                break;
            case 'chat_candidates_error':
                (_u = (_t = this.config.handlers).onChatCandidatesError) === null || _u === void 0 ? void 0 : _u.call(_t, message);
                break;
            case 'chat_candidates_ack':
                (_w = (_v = this.config.handlers).onChatCandidatesAck) === null || _w === void 0 ? void 0 : _w.call(_v, message);
                break;
            case 'chat_room':
                (_y = (_x = this.config.handlers).onChatRoom) === null || _y === void 0 ? void 0 : _y.call(_x, message);
                break;
            case 'lobby':
                (_0 = (_z = this.config.handlers).onLobby) === null || _0 === void 0 ? void 0 : _0.call(_z, message);
                break;
            case 'delivery':
                // What the participant carries travels with every step, so a page reads
                // it without asking for it first.
                this.rememberState((_1 = message.delivery) === null || _1 === void 0 ? void 0 : _1.state);
                this.config.handlers.onDelivery(message.delivery);
                break;
            case 'render':
                this.config.handlers.onRender(message.packet);
                break;
            case 'chat':
                this.config.handlers.onChat(message);
                break;
            case 'comparison':
                this.config.handlers.onComparisonOptions(message);
                break;
            case 'comparison_error':
                this.config.handlers.onComparisonError(message);
                break;
            case 'comparison_ack':
                this.config.handlers.onComparisonAck(message);
                break;
            case 'ack': {
                const position = (_2 = message.ack) === null || _2 === void 0 ? void 0 : _2.stream_position;
                // Only an ack with a position says that the write is kept. The first
                // ack says that the command was read, and a refusal can still follow.
                if (position) {
                    this.cursor = Math.max(this.cursor, position.sequence);
                    if ((_3 = message.ack) === null || _3 === void 0 ? void 0 : _3.command_id) {
                        this.inFlightState.delete(message.ack.command_id);
                    }
                }
                break;
            }
            case 'error':
                if (!this.stateRefused(message.command_id)) {
                    this.config.handlers.onError((_4 = message.message) !== null && _4 !== void 0 ? _4 : 'unknown error');
                }
                break;
            default:
                // The server also sends frames that this screen does not read, for
                // example the record of each step of a game for several seats.
                break;
        }
    }
    send(data, expectedEpoch) {
        const socket = this.socket;
        const epoch = this.socketEpoch;
        if (socket === null ||
            this.stopped ||
            (expectedEpoch !== undefined && expectedEpoch !== epoch)) {
            return Promise.resolve(false);
        }
        const operation = this.sendTail.then(() => {
            if (!this.isCurrent(socket, epoch) ||
                (expectedEpoch !== undefined && expectedEpoch !== epoch)) {
                return false;
            }
            socket.send(data);
            return true;
        });
        this.sendTail = operation.then(() => undefined, () => undefined);
        return operation;
    }
    isCurrent(socket, epoch) {
        return !this.stopped && this.socket === socket && this.socketEpoch === epoch;
    }
    rejectWire(socket, message) {
        this.config.handlers.onError(message);
        socket.close();
    }
}
