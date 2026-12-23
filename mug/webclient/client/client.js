/**
 * The participant client: the driver that ties the session, the activity
 * rendering, and the game together.
 *
 * It opens the realtime session, reports each delivered activity, collects form
 * answers and submits `flow.advance`, and, when the flow reaches the game, mounts
 * a canvas, captures the keyboard, and either draws the server's render packets
 * (server mode) or runs the environment in the browser through Pyodide and
 * reports the run over `game.capture` (browser mode). It is
 * built on the kernel twin and the injected session.
 */
import { P2PEdge } from './p2pEdge.js';
import { createMeshExecutor, preloadMeshRuntime, } from './p2pGame.js';
import { LoadedAssets } from './assets.js';
import { tapAction } from './bindings.js';
import { renderMarkdown } from './markdown.js';
import { createRenderer } from './renderer.js';
import { ParticipantSession, } from './session.js';
import { idempotencyKey } from './wire.js';
import { stillMouse, playBrowserEpisode, preloadBrowserGame, screenFrame, } from './browserGame.js';
import { clearKeepingHead, paneBody, renderChat, renderWorkspace, renderPanes, renderComparison, renderLobby, renderComplete, renderInterval, renderContent, renderForm, } from './ui.js';
/**
 * How large a picture is when the study says nothing: what every game was drawn
 * at before a study could say how large its own picture is.
 */
const DRAWN_AT = [600, 400];
/** How large the picture is, as the study said it, in pixels. */
function sizeOf(size) {
    if (!Array.isArray(size) || size.length !== 2) {
        return DRAWN_AT;
    }
    const [wide, tall] = size;
    return wide > 0 && tall > 0 ? [wide, tall] : DRAWN_AT;
}
/**
 * How narrow the game's pane may be made: a reading column. The game is what the
 * participant is here to do, so its pane is the one across the middle of the page
 * and the conversation is the rail beside it. The floor is a reading column
 * because a **caption** is in this pane as well, and the study's instructions in
 * a strip are read a word at a time. The picture is **not** made larger to fill
 * it -- a drawing is drawn at the size the study said, and the sprites in it are
 * painted at one size -- it is put in the middle of what the pane has.
 */
const GAME_FLOOR_REM = 44;
/**
 * How narrow the conversation may be made. Below this a transcript is a column of
 * single words, which is worse than a smaller picture beside it. `app.css` writes
 * the same number into `.panes`, so the width the picture is measured against and
 * the width the transcript is given are one number.
 */
const RAIL_MIN_REM = 21;
/**
 * How wide the conversation is worth making. It is a rail beside the game, and
 * past this a transcript is not easier to read: it is two bubbles a long way
 * apart. `app.css` carries the same three numbers.
 */
const RAIL_MAX_REM = 28;
/** The conversation's floor in pixels, at the reader's own root font size. */
function rail() {
    const root = parseFloat(getComputedStyle(document.documentElement).fontSize);
    return RAIL_MIN_REM * (root || 16);
}
function sleep(millis) {
    return new Promise((resolve) => setTimeout(resolve, millis));
}
export class ParticipantClient {
    // True while the participant is typing, so the game does not also read the keys:
    // the arrow keys move the caret, and steering with them at the same time is how a
    // message ends up written into the environment.
    typing() {
        const active = document.activeElement;
        return (active !== null &&
            (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA'));
    }
    // Let go of every held key when the keyboard leaves the game. Without this, a key
    // held as the participant clicks the message box stays down for the rest of the
    // conversation, and the car drives itself while they type.
    releaseKeys() {
        if (this.pressed.size === 0) {
            return;
        }
        this.pressed.clear();
        if (this.inputMode === 'server') {
            this.session.sendInput([...this.pressed]);
        }
    }
    // In a game that has the mouse, "W" with Shift down is the key "w". If it were
    // not, a letter let go while Shift is down would stay pressed.
    keyOf(event) {
        return this.dropMouse !== null && event.key.length === 1
            ? event.key.toLowerCase()
            : event.key;
    }
    // Take the mouse for the game: the pointer goes away when the participant
    // clicks "Play" or the picture, and its movement is added up for each frame.
    takeMouse(canvas) {
        const mouse = this.mouse;
        const ours = () => document.pointerLockElement === canvas;
        const lock = () => {
            if (ours())
                return;
            // The browser can refuse, for example just after Esc. Then a click on the
            // picture tries again. An older browser returns no promise.
            Promise.resolve(canvas.requestPointerLock()).catch(released);
        };
        const move = (event) => {
            if (!ours())
                return;
            mouse.dx += event.movementX;
            mouse.dy += event.movementY;
        };
        const button = (event) => {
            if (!ours())
                return;
            const down = event.type === 'mousedown';
            if (event.button === 0)
                mouse.left = down;
            if (event.button === 2)
                mouse.right = down;
            if (down && event.button === 0)
                mouse.clickedLeft = true;
            if (down && event.button === 2)
                mouse.clickedRight = true;
            event.preventDefault();
        };
        const released = () => {
            // The game goes on without the mouse until the participant clicks again.
            if (!ours())
                mouse.left = mouse.right = false;
            this.report(ours() ? 'playing...' : 'click the game to use the mouse', true);
        };
        const noMenu = (event) => event.preventDefault();
        this.lockMouse = lock;
        canvas.addEventListener('click', lock);
        canvas.addEventListener('contextmenu', noMenu);
        document.addEventListener('mousemove', move);
        document.addEventListener('mousedown', button);
        document.addEventListener('mouseup', button);
        document.addEventListener('pointerlockchange', released);
        canvas.style.cursor = 'crosshair';
        this.dropMouse = () => {
            canvas.removeEventListener('click', lock);
            canvas.removeEventListener('contextmenu', noMenu);
            document.removeEventListener('mousemove', move);
            document.removeEventListener('mousedown', button);
            document.removeEventListener('mouseup', button);
            document.removeEventListener('pointerlockchange', released);
            this.lockMouse = null;
            if (ours())
                document.exitPointerLock();
            Object.assign(mouse, stillMouse());
        };
    }
    constructor(config) {
        this.config = config;
        this.renderer = null;
        // The game delivery the current activity mounted, held for the rounds after the
        // first. A round loop announces the activity once and then sends an interval
        // before each later round; without this the second round has no screen to draw
        // on, and every frame of it is dropped where the renderer is read.
        this.playing = null;
        this.gameContainer = null;
        // The game on the screen now and the shape it is drawn in, so the picture is
        // fitted again when the window changes size.
        this.fitting = null;
        // What is watching the box the picture is drawn in, so the picture is fitted
        // again when **that** changes size and not only when the window does.
        this.watchingRoom = null;
        this.pressed = new Set();
        // The presses not yet played, and the game that counts presses (or null).
        this.taps = [];
        this.tapped = null;
        // The mouse of a game with a `controls` function, and how to give it back.
        this.mouse = stillMouse();
        this.dropMouse = null;
        this.lockMouse = null;
        // What covers a peer game until every player is here.
        this.waitingCover = null;
        // The lobby on the screen, and the match that starts after it.
        this.lobby = null;
        // The two panes of a composed activity, or null when the activity is one screen.
        this.panes = null;
        this.inputMode = 'server';
        this.preloadPromise = null;
        this.preloaded = null;
        this.meshManifest = null;
        this.meshPreload = null;
        this.chat = null;
        this.workspace = null;
        // The channels this participant is in. A channel they are not in never reaches
        // the client, so this is the whole of what their screen can show.
        this.chatChannels = [];
        this.chatSeat = undefined;
        // The idempotency key of the elicitation on screen, minted when it arrives.
        this.candidateKey = undefined;
        this.comparison = null;
        // The key of the answer in flight. It is minted once and kept, so a retry under
        // it replays rather than records a second choice.
        this.comparisonKey = null;
        this.onKeyDown = (event) => {
            var _a;
            if (this.typing()) {
                return;
            }
            const key = this.keyOf(event);
            if (key === 'ArrowLeft' || key === 'ArrowRight' || (this.dropMouse && key === ' ')) {
                event.preventDefault();
            }
            if (!this.pressed.has(key)) {
                // A press counts when the key arrives. A held key repeats key down events,
                // and those are not new presses.
                this.pressed.add(key);
                if (this.tapped !== null && this.taps.length < 8) {
                    const action = tapAction(key, this.pressed, this.tapped.action_bindings, (_a = this.tapped.action_chords) !== null && _a !== void 0 ? _a : []);
                    if (action !== null) {
                        this.taps.push(action);
                    }
                }
                if (this.inputMode === 'server') {
                    this.session.sendInput([...this.pressed]);
                }
            }
        };
        this.onKeyUp = (event) => {
            if (this.typing()) {
                return;
            }
            if (this.pressed.delete(this.keyOf(event)) && this.inputMode === 'server') {
                this.session.sendInput([...this.pressed]);
            }
        };
        this.assets = new LoadedAssets();
        /**
         * The page bridge (`window.mug.state`): read what this participant carries,
         * and write one namespace against the revision that was read. A write that
         * the server refuses puts back what it replaced.
         */
        this.state = {
            get: (namespace) => this.session.readState(namespace),
            revision: (namespace) => this.session.stateRevision(namespace),
            set: (namespace, value) => {
                void this.session.writeState(namespace, value);
            },
        };
        this.onResize = () => {
            this.fitCanvas();
        };
        this.p2pEdge =
            config.p2p === undefined
                ? null
                : new P2PEdge({ ...config.p2p, newExecutor: () => this.meshExecutor() });
        this.session = new ParticipantSession({
            endpoint: config.endpoint,
            connect: config.connect,
            store: config.store,
            schedule: config.schedule,
            env: config.env,
            handlers: {
                onHandshake: (ack) => {
                    // The declared pictures load while the participant is on the forms, so
                    // the first frame that draws one is not the frame that fetches it.
                    if (ack.assets !== undefined && this.config.decodeAsset !== undefined) {
                        void this.assets.load(ack.assets, this.config.decodeAsset);
                    }
                    this.report('connected -- protocol ' + ack.protocol_version, true);
                },
                onDelivery: (delivery) => this.render(delivery),
                onRender: (packet) => {
                    // A frame that arrives with no canvas to draw it on is a fault, and it
                    // used to be dropped without a word: every round after the first of a
                    // study with `episodes=N` was pushed, dropped here, and never seen.
                    if (this.renderer) {
                        this.renderer.draw(packet);
                    }
                    else {
                        this.report('a game frame arrived with no canvas to draw it on', false);
                    }
                },
                onChat: (message) => {
                    var _a;
                    return (_a = this.chat) === null || _a === void 0 ? void 0 : _a.append(message.author === 'you' ? 'you' : 'them', message.text, message.channel, message.author_name);
                },
                onChatPending: () => {
                    var _a;
                    this.report('waiting for a reply', true);
                    (_a = this.chat) === null || _a === void 0 ? void 0 : _a.waiting(true);
                },
                // A reply that is not coming. Saying so is the difference between a study
                // that is slow and one the participant can tell is broken.
                onChatNotice: (frame) => { var _a, _b; return (_a = this.chat) === null || _a === void 0 ? void 0 : _a.notice((_b = frame.message) !== null && _b !== void 0 ? _b : 'The assistant could not reply.'); },
                onDoc: (frame) => {
                    var _a;
                    return (_a = this.workspace) === null || _a === void 0 ? void 0 : _a.show(frame.text, frame.base, frame.author_actor_id !== undefined);
                },
                // The partner in a workspace chose to say nothing.
                onChatQuiet: () => { var _a; return (_a = this.chat) === null || _a === void 0 ? void 0 : _a.waiting(false); },
                onChatCandidates: (frame) => {
                    var _a, _b;
                    // One key per elicited turn, so a retry of the same judgement replays
                    // rather than recording a second one (NS-10).
                    this.candidateKey = idempotencyKey(this.config.env);
                    (_a = this.chat) === null || _a === void 0 ? void 0 : _a.waiting(false);
                    (_b = this.chat) === null || _b === void 0 ? void 0 : _b.elicit(frame);
                },
                onChatCandidatesError: (frame) => this.report('error: ' + frame.message, false),
                onChatCandidatesAck: () => { var _a; return (_a = this.chat) === null || _a === void 0 ? void 0 : _a.settled(); },
                onChatRoom: (frame) => {
                    var _a, _b;
                    this.chatChannels = (_a = frame.channels) !== null && _a !== void 0 ? _a : [];
                    this.chatSeat = frame.seat;
                    (_b = this.chat) === null || _b === void 0 ? void 0 : _b.channels(this.chatChannels, frame.seat);
                },
                onLobby: (frame) => {
                    var _a, _b;
                    (_a = this.lobby) === null || _a === void 0 ? void 0 : _a.screen.show(frame);
                    // Everybody who writes has a name.
                    (_b = this.chat) === null || _b === void 0 ? void 0 : _b.hold(frame.me.name === '', 'Write a nickname first');
                },
                onComparisonOptions: (frame) => { var _a; return (_a = this.comparison) === null || _a === void 0 ? void 0 : _a.present(frame); },
                onComparisonError: (frame) => {
                    var _a;
                    // The key stays: the next try is the same answer, not a second one.
                    (_a = this.comparison) === null || _a === void 0 ? void 0 : _a.reopen();
                    this.report('error: ' + frame.message, false);
                },
                onComparisonAck: () => {
                    var _a;
                    (_a = this.comparison) === null || _a === void 0 ? void 0 : _a.done();
                    this.comparisonKey = null;
                },
                onP2P: (frame, socketEpoch) => {
                    if (this.p2pEdge === null) {
                        this.report('error: P2P bootstrap reached a client without a mesh edge', false);
                        return;
                    }
                    // The first frame of the match is the end of the lobby.
                    if (this.lobby !== null) {
                        const { then } = this.lobby;
                        this.lobby = null;
                        this.mountPeerGame(then);
                    }
                    this.p2pEdge.receive(frame, {
                        socketEpoch,
                        send: (outbound) => this.session.sendP2P(outbound, socketEpoch),
                        close: () => this.session.closeP2PSocket(socketEpoch),
                    });
                },
                onScreening: (frame) => { var _a; return this.report((_a = frame.reason) !== null && _a !== void 0 ? _a : 'your connection is struggling', false); },
                onInterval: (frame) => {
                    this.stopGame();
                    // Only the game pane is repainted, so a composed activity's
                    // conversation goes on while the participant reads the screen.
                    renderInterval(this.gameHost(), frame, () => {
                        this.session.sendIntervalDone();
                        // The next round is the same activity, so nothing more is
                        // announced: the server steps and pushes frames. The screen those
                        // frames need is built here, from the delivery that opened the
                        // activity.
                        void this.startNextRound();
                    }, this.assets);
                },
                onError: (message) => this.report(message === 'command.revision_conflict'
                    ? 'this participant is also in another window. For a new participant, open ' +
                        location.origin
                    : 'error: ' + message, false),
                onClose: (socketEpoch) => {
                    var _a;
                    (_a = this.p2pEdge) === null || _a === void 0 ? void 0 : _a.disconnect(socketEpoch);
                    if (this.renderer) {
                        this.stopGame();
                    }
                    this.report('disconnected -- retrying', false);
                },
            },
        });
    }
    /** Open the socket and run the flow. */
    start() {
        this.session.start();
    }
    /** Add time the page spent in the background, for the next measurement. */
    reportHidden(millis) {
        this.session.reportHidden(millis);
    }
    /** Stop the client and every reconnect attempt. */
    stop() {
        var _a;
        (_a = this.p2pEdge) === null || _a === void 0 ? void 0 : _a.stop();
        this.stopGame();
        this.session.stop();
    }
    report(text, ok) {
        this.config.status.textContent = text;
        this.config.status.classList.toggle('state--weak', !ok);
    }
    advance(answers) {
        void this.session.sendAdvance(answers);
    }
    // --- delivery dispatch ---------------------------------------------------
    render(delivery) {
        var _a, _b, _c;
        // A preload announcement starts the background download; it does not change
        // the visible activity, so the form stays on screen while packages arrive.
        if (delivery.kind === 'preload') {
            this.startPreload(delivery.manifest);
            return;
        }
        if (delivery.kind !== 'game') {
            // The flow moved past the interactive activity, so the screen it mounted is
            // gone: the next activity rewrites the app element over it.
            this.chat = null;
            this.chatChannels = [];
            this.panes = null;
            this.lobby = null;
            // The activity is over, so the round it could still mount is over with it.
            this.playing = null;
            if (this.renderer) {
                this.stopGame();
            }
        }
        if (delivery.kind !== 'comparison') {
            this.comparison = null;
        }
        if (delivery.kind === 'form') {
            renderForm(this.config.app, delivery, (answers) => this.advance(answers));
        }
        else if (delivery.kind === 'content') {
            renderContent(this.config.app, delivery, (answers) => this.advance(answers), this.assets);
        }
        else if (delivery.kind === 'game' && delivery.mode === 'peer') {
            this.startPeerGame(delivery);
        }
        else if (delivery.kind === 'workspace') {
            this.workspace = renderWorkspace(this.config.app, (text) => this.session.sendDoc(text));
            this.startChat(this.workspace.talk, true, (_a = delivery.icons) !== null && _a !== void 0 ? _a : {}, false);
        }
        else if (delivery.kind === 'chat') {
            // A conversation is its own activity kind. The mode on a game is the older
            // spelling and still arrives, so both reach the same screen.
            this.startChat(undefined, true, (_b = delivery.icons) !== null && _b !== void 0 ? _b : {});
        }
        else if (delivery.kind === 'game' && delivery.mode === 'chat') {
            this.startChat(undefined, true, (_c = delivery.icons) !== null && _c !== void 0 ? _c : {});
        }
        else if (delivery.kind === 'game' && delivery.chat) {
            void this.startComposed(delivery);
        }
        else if (delivery.kind === 'game' && delivery.mode === 'browser') {
            void this.startBrowserGame(delivery);
        }
        else if (delivery.kind === 'game') {
            void this.startServerGame(delivery);
        }
        else if (delivery.kind === 'comparison') {
            this.startComparison(delivery);
        }
        else if (delivery.kind === 'complete') {
            this.renderComplete(delivery);
        }
    }
    // A comparison activity owns the socket the way a game does: the question comes
    // with the delivery, the blinded options follow on the socket, and the answer
    // goes back the same way rather than as a flow command.
    startComparison(delivery) {
        this.comparisonKey = null;
        this.comparison = renderComparison(this.config.app, delivery, (handle) => {
            var _a;
            (_a = this.comparisonKey) !== null && _a !== void 0 ? _a : (this.comparisonKey = idempotencyKey(this.config.env));
            this.session.sendComparisonResponse(handle, this.comparisonKey);
        });
    }
    renderComplete(delivery) {
        // The visit is finished; clear the resume token so a later visit starts fresh.
        this.session.clearResumeToken();
        renderComplete(this.config.app, delivery);
    }
    // --- game mode -----------------------------------------------------------
    // Where a game mounts its canvas: its own pane in a composed activity, and the
    // whole screen otherwise.
    gameHost() {
        return this.panes ? this.panes.game : this.config.app;
    }
    mountCanvas(caption, size) {
        var _a;
        const host = clearKeepingHead(this.gameHost());
        // A composed activity's pane holds what is in it in a body of its own, which
        // is the shape the stylesheet lays out. Without it the pane's own rules
        // -- the padding, the scrolling, and where the picture sits in the room the
        // pane has -- do not apply.
        // A game is not prose: the picture is not held to the reading column.
        let app;
        if (this.panes === null) {
            app = document.createElement('div');
            app.className = 'sheet sheet--game';
            host.appendChild(app);
        }
        else {
            app = paneBody(host);
        }
        // What the participant reads while they play is the study's to write. The
        // client used to ship one study's instructions to every study it ran.
        if (caption !== undefined && caption !== '') {
            const legend = document.createElement('div');
            legend.dataset['testid'] = 'game-caption';
            // Centred in the pane like the picture under it, so the two line up.
            legend.className = 'prose';
            legend.style.margin = '0 auto 0.75rem';
            legend.style.maxWidth = '600px';
            renderMarkdown(legend, caption, this.assets);
            app.appendChild(legend);
            // A caption with pictures in it is one line tall until they arrive and two
            // afterwards, so the picture is fitted again as each one lands. Without
            // this the first round is fitted to a caption still being written.
            legend
                .querySelectorAll('img')
                .forEach((picture) => picture.addEventListener('load', this.onResize));
        }
        const drawn = sizeOf(size);
        const canvas = document.createElement('canvas');
        canvas.width = drawn[0];
        canvas.height = drawn[1];
        canvas.className = 'canvas';
        // The canvas takes focus, because in a composed activity the keyboard belongs
        // to whichever pane has it. Without this the participant could leave the
        // message box and have nowhere to go back to.
        canvas.tabIndex = 0;
        canvas.setAttribute('aria-label', 'The game');
        // The container is the positioning context for the countdown overlay, so the
        // countdown sits on top of the canvas and never takes its own layout space.
        const container = document.createElement('div');
        container.style.position = 'relative';
        container.style.maxWidth = '100%';
        // In the middle of whatever the pane has. A picture smaller than the floor
        // its pane is held to would otherwise sit against the left edge with the
        // slack beside it, which reads as a picture that failed to fill its box.
        container.style.marginInline = 'auto';
        container.appendChild(canvas);
        app.appendChild(container);
        this.gameContainer = container;
        this.renderer = createRenderer(canvas, {
            assets: this.assets,
            addressOf: (name) => this.assets.url(name),
            onTrouble: (text) => this.report(text, false),
            logical: { w: canvas.width, h: canvas.height },
        });
        this.fitting = { canvas, container, body: app, size: drawn };
        this.fitCanvas();
        window.addEventListener('resize', this.onResize);
        // The picture is fitted to the box it is in, and that box changes size for
        // reasons the **window** never hears about: the line that says where the
        // keyboard is appears under the panes and takes 19 pixels off them, a picture
        // in the caption arrives, a scrollbar comes or goes. Each one left the
        // drawing fitted to a pane that is no longer that size, and only the next
        // time somebody resized the window did it come right.
        if (typeof ResizeObserver === 'function') {
            this.watchingRoom = new ResizeObserver(this.onResize);
            this.watchingRoom.observe(app);
        }
        (_a = this.panes) === null || _a === void 0 ? void 0 : _a.useCanvas(canvas);
        this.config.keyTarget.addEventListener('keydown', this.onKeyDown);
        this.config.keyTarget.addEventListener('keyup', this.onKeyUp);
    }
    /**
     * Draw the picture at the size the study said, and smaller when there is not
     * room for it.
     *
     * It is never drawn larger: a drawing is relative, so a kitchen of five squares
     * by four put into somebody else's 600 by 400 is a picture larger than the game
     * in it, with every square stretched to a shape its sprites are not.
     */
    fitCanvas() {
        var _a;
        const fitting = this.fitting;
        if (fitting === null) {
            return;
        }
        const { canvas, container, body, size } = fitting;
        const style = getComputedStyle(body);
        const sides = parseFloat(style.paddingLeft || '0') + parseFloat(style.paddingRight || '0');
        // What the picture may fill. Neither answer comes from the box the picture is
        // in, because that box is sized by the picture: a game that owns the screen
        // is bounded by the **window**, and a game in a pane by the **frame** the two
        // panes are laid out in, less what the conversation is owed. Asking the box
        // would be asking the picture how big the picture is allowed to be, and it
        // would keep whatever size it already had.
        const box = container.getBoundingClientRect();
        const room = this.panes === null
            ? Math.max(160, window.innerWidth - box.left - sides)
            : Math.max(160, this.paneRoom(this.panes, body, sides));
        const tall = this.panes === null
            ? Math.max(120, window.innerHeight - 24 - box.top)
            : Math.max(120, this.paneTall(body, container));
        // One scale for both sides, so a picture that has to shrink keeps its shape.
        const part = Math.min(1, room / size[0], tall / size[1]);
        const wide = Math.round(size[0] * part);
        const high = Math.round(size[1] * part);
        container.style.width = `${wide}px`;
        canvas.style.width = `${wide}px`;
        canvas.style.height = `${high}px`;
        // The pane is now held to the picture, and the conversation is given the width
        // the picture does not want. A kitchen of 225 by 180 in a pane that took half
        // a wide screen was a small picture in a large empty box, with the transcript
        // beside it squeezed to its floor -- and the transcript is half of what a
        // talking study is.
        if (this.panes !== null) {
            this.holdPaneToPicture(this.panes, wide + this.inset(this.panes, body, sides));
        }
        // The canvas holds real device pixels, so the picture is drawn at the size it
        // is shown at rather than blown up from a smaller one. It is capped, because
        // past two the pixels cost memory and nobody can see them.
        const density = Math.min(window.devicePixelRatio || 1, 2);
        (_a = this.renderer) === null || _a === void 0 ? void 0 : _a.resize(Math.round(wide * density), Math.round(high * density));
    }
    /**
     * Everything between the picture and the outside of the pane it is in: the
     * pane's border, the body's padding, and the body's scrollbar when it has one.
     */
    inset(panes, body, sides) {
        const pane = panes.game;
        return (pane.offsetWidth -
            pane.clientWidth +
            (body.offsetWidth - body.clientWidth) +
            sides);
    }
    /**
     * How tall the picture may be drawn inside its pane: the body, less its padding
     * and less everything in it that is **not** the picture.
     *
     * It is measured this way for the same reason the width is, and the reason is
     * sharper down than across: what is in this pane is centred, so a picture that
     * shrank would move down, its own top would say there was less room than
     * before, and it would shrink again.
     *
     * Measured from the picture the fit still **settles**, because half the error
     * is taken off on each pass and the box below watches for the change and runs
     * it again. That is not the same as being right: it is a damped oscillation
     * leaning on a safety net, and the net is there for a caption's picture
     * arriving, not for solving an equation the fit should not have written.
     */
    paneTall(body, container) {
        const style = getComputedStyle(body);
        let used = 0;
        for (const child of Array.from(body.children)) {
            if (child === container) {
                continue;
            }
            const its = getComputedStyle(child);
            used +=
                child.getBoundingClientRect().height +
                    parseFloat(its.marginTop || '0') +
                    parseFloat(its.marginBottom || '0');
        }
        const room = body.clientHeight -
            parseFloat(style.paddingTop || '0') -
            parseFloat(style.paddingBottom || '0');
        return room - used;
    }
    /**
     * How wide the picture may be drawn inside its pane.
     *
     * It is measured from the **frame**, and never from the pane, because the pane
     * is about to be held to the width of what is in it: asking the pane would be
     * asking the picture how large the picture is allowed to be, and the answer
     * would be whatever size it already had. A picture that had to shrink once
     * would then never grow back.
     */
    paneRoom(panes, body, sides) {
        const style = getComputedStyle(panes.frame);
        const inner = panes.frame.clientWidth -
            parseFloat(style.paddingLeft || '0') -
            parseFloat(style.paddingRight || '0');
        const taken = this.inset(panes, body, sides);
        if (!panes.beside) {
            return inner - taken;
        }
        const gap = parseFloat(style.columnGap || '0') || 0;
        return inner - gap - rail() - taken;
    }
    /**
     * Hold the game's column to the picture, but never below the floor.
     *
     * Both columns carry one, so neither pane is squeezed to nothing by what is in
     * the other.
     */
    holdPaneToPicture(panes, width) {
        if (!panes.beside) {
            return;
        }
        panes.frame.style.gridTemplateColumns =
            `minmax(${GAME_FLOOR_REM}rem, ${Math.round(width)}px) ` +
                `minmax(${RAIL_MIN_REM}rem, ${RAIL_MAX_REM}rem)`;
    }
    // A pre-roll countdown after the participant continues, so the episode does not
    // start while they are still settling in. The server holds its stepping loop for
    // the same duration, so the count matches when the environment begins.
    async countdown(seconds) {
        var _a;
        if (!seconds || seconds <= 0) {
            return;
        }
        const banner = document.createElement('div');
        Object.assign(banner.style, {
            position: 'absolute',
            inset: '0',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: '3rem',
            fontWeight: 'bold',
            color: '#101010',
            backdropFilter: 'blur(6px)',
            webkitBackdropFilter: 'blur(6px)',
            pointerEvents: 'none',
        });
        ((_a = this.gameContainer) !== null && _a !== void 0 ? _a : this.config.app).appendChild(banner);
        for (let n = seconds; n > 0; n--) {
            banner.textContent = String(n);
            await sleep(1000);
        }
        banner.remove();
    }
    // What the participant sees on the game while it loads: a spinning wheel and
    // some words, and then a "Play" button if the study asked for one. A blank
    // canvas looks broken.
    showLoading(text = 'Loading...') {
        var _a;
        const cover = document.createElement('div');
        cover.className = 'game-loading';
        cover.setAttribute('role', 'status');
        const wheel = document.createElement('div');
        wheel.className = 'game-loading__wheel';
        const words = document.createElement('p');
        words.textContent = text;
        cover.append(wheel, words);
        ((_a = this.gameContainer) !== null && _a !== void 0 ? _a : this.config.app).appendChild(cover);
        return cover;
    }
    // Resolve when the participant clicks "Play".
    playClicked(cover) {
        cover.replaceChildren();
        const play = document.createElement('button');
        play.type = 'button';
        play.className = 'btn btn--primary';
        play.textContent = 'Play';
        cover.appendChild(play);
        play.focus();
        return new Promise((resolve) => {
            play.addEventListener('click', () => {
                var _a;
                // A browser gives the mouse only in answer to a click, so ask now.
                (_a = this.lockMouse) === null || _a === void 0 ? void 0 : _a.call(this);
                resolve();
            }, { once: true });
        });
    }
    async startServerGame(delivery) {
        this.inputMode = 'server';
        this.playing = delivery;
        this.mountCanvas(delivery.caption, delivery.size);
        await this.countdown(delivery.countdown);
    }
    // Mount the game screen again for the round the participant just asked for.
    async startNextRound() {
        const playing = this.playing;
        if (!playing) {
            return;
        }
        if (playing.chat) {
            await this.startComposed(playing, true);
        }
        else if (playing.mode === 'browser') {
            await this.startBrowserGame(playing);
        }
        else {
            await this.startServerGame(playing);
        }
    }
    // Begin downloading Pyodide and the packages as soon as the study announces the
    // bundle, so the download overlaps with the forms. The returned promise is what
    // the game start awaits, so the participant cannot reach a blank canvas.
    startPreload(manifest) {
        var _a;
        if (manifest.mode === 'peer') {
            this.startMeshPreload(manifest);
            return;
        }
        // Each game activity can have its own program. A program that is loaded is
        // not loaded again, and a new one waits for the one before it.
        if (this.preloaded === manifest.source_bundle) {
            return;
        }
        this.preloaded = manifest.source_bundle;
        const before = (_a = this.preloadPromise) !== null && _a !== void 0 ? _a : Promise.resolve();
        this.preloadPromise = before
            .catch(() => undefined)
            .then(() => preloadBrowserGame(manifest, {
            onStatus: (text) => this.report(text, true),
            addressOf: (name) => this.assets.url(name),
        }));
        this.preloadPromise.catch(() => this.report('failed to load the python runtime', false));
    }
    // Run the environment in the browser through Pyodide, then report the finished
    // run over `game.capture`. The server validates and commits it under a fence.
    async startBrowserGame(delivery) {
        var _a;
        this.inputMode = 'browser';
        this.mountCanvas(delivery.caption, delivery.size);
        const manifest = delivery.manifest;
        if (!manifest || manifest.mode !== 'browser') {
            this.report('the browser game is missing its manifest', false);
            return;
        }
        this.tapped = manifest.input_mode === 'single_keystroke' ? manifest : null;
        this.taps.length = 0;
        if (manifest.controls && this.fitting) {
            this.takeMouse(this.fitting.canvas);
        }
        const cover = this.showLoading();
        try {
            this.startPreload(manifest);
            this.report('preparing the environment...', true);
            const runtime = await this.preloadPromise;
            if (manifest.start_button) {
                await this.playClicked(cover);
            }
            cover.remove();
            await this.countdown(delivery.countdown);
            // Each slice is reported as it is played, so a participant who shuts the
            // tab part-way through leaves the frames they played rather than nothing.
            await playBrowserEpisode(runtime, manifest, {
                renderer: (_a = this.renderer) !== null && _a !== void 0 ? _a : undefined,
                pressed: this.pressed,
                taps: this.taps,
                mouse: this.mouse,
                hash: this.config.env.hash,
                onStatus: (text) => this.report(text, true),
                onPart: async (part) => {
                    const episode = part.boundary
                        ? { transitions: part.transitions, boundary: part.boundary }
                        : { transitions: part.transitions };
                    const payload = {
                        episode,
                        actions: part.actions,
                        partner_actions: part.partner_actions,
                        first_frame: part.first_frame,
                        final: part.final,
                        generation: 1,
                    };
                    await this.session.sendCommand('game.capture', payload);
                },
            });
        }
        catch (error) {
            this.report('browser environment failed: ' + String(error), false);
        }
    }
    // --- the conversation ----------------------------------------------------
    // A chat activity owns the socket the way a game does, but the participant
    // writes rather than plays: the screen posts each message and shows the reply
    // the mount sends back. Ending the conversation is what advances the flow.
    startChat(host, writes = true, icons = {}, composed = host !== undefined) {
        this.chat = renderChat(host !== null && host !== void 0 ? host : this.config.app, {
            onSend: (text, channel) => this.session.sendChat(text, channel),
            onEnd: () => this.session.sendChatEnd(),
            onChoose: (handle, verdict, ratings, responseTimeMs) => this.session.sendChatCandidateChoice(handle, {
                verdict,
                ratings,
                responseTimeMs,
                idempotencyKey: this.candidateKey,
            }),
            onSkip: () => this.session.sendChatCandidateSkip(),
        }, composed, writes, icons, (name) => this.assets.url(name));
        if (this.chatChannels.length > 0) {
            this.chat.channels(this.chatChannels, this.chatSeat);
        }
    }
    // The two panes of a game with a conversation beside it, with the conversation in
    // its place and the game's pane empty.
    mountPanes(delivery) {
        var _a, _b, _c, _d;
        const panes = renderPanes(this.config.app, (_b = (_a = delivery.chat) === null || _a === void 0 ? void 0 : _a.placement) !== null && _b !== void 0 ? _b : 'beside', () => {
            this.releaseKeys();
            // A person who writes needs the pointer, and must not turn the view.
            if (document.pointerLockElement !== null) {
                document.exitPointerLock();
            }
        }, delivery.plays !== false, delivery.writes !== false, 
        // Tab goes back to the game, and the mouse with it.
        () => { var _a; return (_a = this.lockMouse) === null || _a === void 0 ? void 0 : _a.call(this); });
        this.panes = panes;
        this.startChat(panes.chat, delivery.writes !== false, (_d = (_c = delivery.chat) === null || _c === void 0 ? void 0 : _c.icons) !== null && _d !== void 0 ? _d : {});
        return panes;
    }
    // One activity that is a game and a conversation at once. The conversation is
    // mounted first, so a message that arrives while the countdown is still running
    // has somewhere to land.
    // `again` is a later round of an activity already on the screen. The two panes
    // are left standing and only the game is mounted again, because the conversation
    // is the **activity's** and not the round's: what the pair have said is still
    // true in the next round, and the model they are talking to still remembers it.
    // Building the panes again would replace the transcript with an empty one, so
    // the participant would read "you can carry on the same conversation" on the
    // rest screen and then watch it disappear.
    async startComposed(delivery, again = false) {
        if (!again || !this.panes) {
            this.mountPanes(delivery);
        }
        if (delivery.mode === 'browser') {
            await this.startBrowserGame(delivery);
            return;
        }
        await this.startServerGame(delivery);
    }
    // --- the browser peer-to-peer game ---------------------------------------
    // The runtime boots while the participant is on the forms. It matters more here
    // than for a single-player browser game: the peers cross a start barrier
    // together, so a browser that booted late would hold up its whole room.
    startMeshPreload(manifest) {
        this.meshManifest = manifest;
        if (this.meshPreload) {
            return;
        }
        this.meshPreload = preloadMeshRuntime(manifest, {
            onStatus: (text) => this.report(text, true),
            addressOf: (name) => this.assets.url(name),
        });
        this.meshPreload.catch(() => this.report('failed to load the peer runtime', false));
    }
    // The mesh is driven by the transport, not by the flow: this only prepares the
    // canvas and the keys, and the executor plays when the room starts.
    startPeerGame(delivery) {
        var _a;
        if (((_a = delivery.manifest) === null || _a === void 0 ? void 0 : _a.mode) === 'peer') {
            this.startMeshPreload(delivery.manifest);
        }
        const panes = delivery.chat ? this.mountPanes(delivery) : null;
        if (delivery.lobby !== true) {
            this.mountPeerGame(delivery);
            return;
        }
        let host;
        if (panes !== null) {
            panes.inLobby(true);
            host = paneBody(panes.game);
        }
        else {
            this.config.app.innerHTML = '';
            host = document.createElement('div');
            host.className = 'sheet';
            this.config.app.appendChild(host);
        }
        const screen = renderLobby(host, (change) => this.session.sendLobby(change));
        this.lobby = { screen, then: delivery };
        this.report('in the lobby', true);
    }
    mountPeerGame(delivery) {
        var _a;
        this.inputMode = 'browser';
        (_a = this.panes) === null || _a === void 0 ? void 0 : _a.inLobby(false);
        this.mountCanvas(delivery.caption, delivery.size);
        const manifest = delivery.manifest;
        if (manifest && manifest.mode === 'peer') {
            this.tapped = manifest.input_mode === 'single_keystroke' ? manifest : null;
            if (manifest.controls && this.fitting) {
                this.takeMouse(this.fitting.canvas);
            }
        }
        // After a lobby everybody is known, and only the connections are missing.
        const words = delivery.lobby ? 'Connecting the players...' : 'Waiting for another player...';
        this.waitingCover = this.showLoading(words);
        this.report(words.toLowerCase(), true);
    }
    meshExecutor() {
        const executor = createMeshExecutor({
            prepare: () => this.meshSession(),
            pressed: this.pressed,
            taps: this.taps,
            mouse: this.mouse,
            hash: this.config.env.hash,
            now: () => performance.now(),
            sleep,
            untilFrame: screenFrame,
            renderer: () => this.renderer,
            onStatus: (text) => this.report(text, true),
            onEveryoneHere: () => {
                var _a, _b;
                (_a = this.waitingCover) === null || _a === void 0 ? void 0 : _a.remove();
                this.report('the match is about to start', true);
                return this.countdown((_b = this.meshManifest) === null || _b === void 0 ? void 0 : _b.countdown_seconds);
            },
            onError: (message) => this.report('peer game failed: ' + message, false),
        });
        // A game that stopped waits for nobody.
        executor.finished.catch(() => { var _a; return (_a = this.waitingCover) === null || _a === void 0 ? void 0 : _a.remove(); });
        return executor;
    }
    async meshSession() {
        const manifest = this.meshManifest;
        if (manifest === null || this.meshPreload === null) {
            throw new Error('the peer game has no manifest');
        }
        return { manifest, runtime: await this.meshPreload };
    }
    stopGame() {
        var _a, _b;
        this.config.keyTarget.removeEventListener('keydown', this.onKeyDown);
        this.config.keyTarget.removeEventListener('keyup', this.onKeyUp);
        window.removeEventListener('resize', this.onResize);
        (_a = this.watchingRoom) === null || _a === void 0 ? void 0 : _a.disconnect();
        this.watchingRoom = null;
        this.fitting = null;
        this.pressed.clear();
        this.taps.length = 0;
        this.tapped = null;
        (_b = this.dropMouse) === null || _b === void 0 ? void 0 : _b.call(this);
        this.dropMouse = null;
        this.renderer = null;
    }
}
