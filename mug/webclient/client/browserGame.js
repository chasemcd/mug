/**
 * The browser (Pyodide) execution runtime.
 *
 * Given the server's public manifest, it boots Pyodide, installs the pinned
 * packages once, runs the study source bundle, and steps the environment in the
 * browser -- no server round trip per frame. It draws each frame through the same
 * renderer the server path uses and builds the same normalized transition and
 * boundary records. On the episode end it hands the finished run back, so the
 * client reports it over `game.capture`. The client is the writer; the server
 * validates and commits the run under a fence.
 *
 * The state and action hashes come from a shared Python hook the manifest ships,
 * so the server re-computes identical hashes when it verifies the run. The
 * render-packet digest uses the kernel twin, so it matches the server's digest of
 * the same commands.
 */
import { resolveAction } from "./bindings.js";
import { computeDigest } from '../kernel/index.js';
const PYODIDE_VERSION = 'v0.26.2';
// A small Python driver injected after the study bundle and the state-hash hook.
// It keeps the environment on the Python side, so the JavaScript loop passes only
// plain integers and reads plain lists -- no live proxy juggling across the
// boundary. The hashes come from the shared hook (`_mug_state_hash_hex`), so the
// server re-computes the identical hash when it verifies the run.
const DRIVER = `
_env = None
_last_obs = None


def _reset(seed):
    global _env, _last_obs
    _env = make_env()
    obs, _info = _env.reset(seed=seed)
    _last_obs = obs
    return [float(x) for x in obs]


_action = None


def _act(keys, dx, dy, left, right):
    # The controls function of the study makes the action of this frame. The
    # action stays here, and its text goes to the page for the record.
    global _action
    _action = act(keys, dx, dy, left, right)
    return _mug_json.dumps(_action)


def _step(action):
    global _last_obs
    held = _action if action is None else int(action)
    obs, reward, terminated, truncated, _info = _env.step(held)
    _last_obs = obs
    return [
        [float(x) for x in obs],
        float(reward),
        bool(terminated),
        bool(truncated),
    ]


def _commands():
    return draw(_last_obs)


def _obs_hash():
    return _mug_state_hash_hex([float(x) for x in _last_obs])


def _action_hash(action):
    return _mug_state_hash_hex(_action if action is None else int(action))


def _partner_obs():
    # The numbers the exported partner is scored on. Only a bundle that seats a
    # partner defines this, so a bundle without one is never asked.
    return [float(x) for x in partner_observation()]


def _partner_acts(action):
    partner_acts(int(action))
`;
/** Read the mouse for one frame, and start the count of the next frame. */
export function readMouse(mouse) {
    const read = [
        mouse.dx,
        mouse.dy,
        mouse.left || mouse.clickedLeft,
        mouse.right || mouse.clickedRight,
    ];
    mouse.dx = mouse.dy = 0;
    mouse.clickedLeft = mouse.clickedRight = false;
    return read;
}
/** A mouse that did nothing. */
export function stillMouse() {
    return { dx: 0, dy: 0, left: false, right: false, clickedLeft: false, clickedRight: false };
}
function actionFor(manifest, pressed, taps) {
    var _a, _b;
    if (manifest.input_mode === 'single_keystroke') {
        return (_a = taps.shift()) !== null && _a !== void 0 ? _a : manifest.default_action;
    }
    return resolveAction(pressed, manifest.action_bindings, manifest.default_action, (_b = manifest.action_chords) !== null && _b !== void 0 ? _b : []);
}
function transitionFor(manifest, runtime, frame, action) {
    // The state and action digests come from the shared Python hook, so the server
    // re-computes the identical values when it re-executes the run to verify it.
    return {
        interaction_id: manifest.interaction_id,
        channel_key: manifest.channel_key,
        episode_id: manifest.episode_id,
        frame_number: frame,
        action_digest: { algorithm: 'sha-256', hex: runtime.actionHash(action) },
        state_digest: { algorithm: 'sha-256', hex: runtime.obsHash() },
        authority: 'browser',
        applied_decisions: [],
        recorded_at: new Date().toISOString().replace('Z', '000Z'),
    };
}
let ortLoading = null;
// The inference runtime is a classic script, not a module: it is added to the
// page one time and read from the window.
function loadOrt(url) {
    const page = window;
    if (page.ort)
        return Promise.resolve(page.ort);
    ortLoading !== null && ortLoading !== void 0 ? ortLoading : (ortLoading = new Promise((resolve, reject) => {
        const tag = document.createElement('script');
        tag.src = url;
        tag.async = true;
        tag.addEventListener('load', () => page.ort ? resolve(page.ort) : reject(new Error('no inference runtime')));
        tag.addEventListener('error', () => reject(new Error('the inference runtime did not load')));
        document.head.appendChild(tag);
    }));
    return ortLoading;
}
// A small seeded source of randomness, so that a partner that samples plays the
// same way when the same episode runs again.
function seededDraw(seed) {
    let state = seed >>> 0 || 1;
    return () => {
        state ^= state << 13;
        state ^= state >>> 17;
        state ^= state << 5;
        return ((state >>> 0) % 1000000) / 1000000;
    };
}
function softmaxPick(scores, temperature, draw) {
    const scaled = scores.map((value) => value / (temperature || 1));
    const peak = Math.max(...scaled);
    const weights = scaled.map((value) => Math.exp(value - peak));
    const total = weights.reduce((sum, value) => sum + value, 0);
    let cumulative = 0;
    const target = draw();
    for (let index = 0; index < weights.length; index++) {
        cumulative += weights[index] / total;
        if (target < cumulative)
            return index;
    }
    return weights.length - 1;
}
function argmaxPick(scores) {
    let best = 0;
    for (let index = 0; index < scores.length; index++) {
        if (scores[index] > scores[best])
            best = index;
    }
    return best;
}
// Build the partner seat, or null. A partner that cannot be built is reported
// and the seat holds its default action: the study loses its partner, and the
// participant keeps the session.
async function buildPartner(manifest, addressOf, onStatus) {
    const declared = manifest.partner;
    if (!declared)
        return null;
    const url = addressOf ? addressOf(declared.model) : null;
    if (!url) {
        onStatus === null || onStatus === void 0 ? void 0 : onStatus('the study declared no model named ' + declared.model);
        return null;
    }
    onStatus === null || onStatus === void 0 ? void 0 : onStatus('loading the partner...');
    try {
        const ort = await loadOrt(declared.runtime_url);
        const session = await ort.InferenceSession.create(url, {
            executionProviders: ['wasm'],
        });
        const draw = seededDraw(manifest.seed);
        let held = declared.default_action;
        let asked = 0;
        return {
            // The seat is asked on each frame. It decides on each `decide_every`th
            // frame and holds that action between, as a controller on the server does.
            async decide(observation) {
                var _a, _b;
                const due = asked % declared.decide_every === 0;
                asked += 1;
                if (!due)
                    return held;
                const input = new ort.Tensor('float32', Float32Array.from(observation), [
                    1,
                    observation.length,
                ]);
                const output = await session.run({ [declared.input_name]: input });
                const scores = Array.from((_b = (_a = output[declared.output_name]) === null || _a === void 0 ? void 0 : _a.data) !== null && _b !== void 0 ? _b : []);
                held =
                    declared.selection === 'sample'
                        ? softmaxPick(scores, declared.temperature, draw)
                        : argmaxPick(scores);
                return held;
            },
        };
    }
    catch (error) {
        onStatus === null || onStatus === void 0 ? void 0 : onStatus('the partner could not be loaded: ' + String(error));
        return null;
    }
}
/**
 * Install the package files of the study. The address ends in the file name,
 * because the installer reads the name and the version of the package from it.
 */
export async function installPackages(micropip, packages, options) {
    var _a, _b;
    for (const [name, file] of packages !== null && packages !== void 0 ? packages : []) {
        const address = (_a = options.addressOf) === null || _a === void 0 ? void 0 : _a.call(options, name);
        if (!address) {
            throw new Error('the study declared no package file named ' + file);
        }
        (_b = options.onStatus) === null || _b === void 0 ? void 0 : _b.call(options, 'installing ' + file + '...');
        await micropip.install(new URL(address + '/' + file, location.href).href);
    }
}
let booted = null;
async function loadPyodideRuntime() {
    const url = 'https://cdn.jsdelivr.net/pyodide/' + PYODIDE_VERSION + '/full/pyodide.mjs';
    const module = (await import(/* @vite-ignore */ url));
    return module.loadPyodide({
        indexURL: 'https://cdn.jsdelivr.net/pyodide/' + PYODIDE_VERSION + '/full/',
    });
}
/**
 * Boot Pyodide, install the pinned packages, and load the study bundle. This is
 * the slow part, so it runs eagerly while the participant is on the forms. It
 * returns a ready runtime handle the step loop uses with no further wait.
 */
export async function preloadBrowserGame(manifest, options = {}) {
    const onStatus = options.onStatus;
    onStatus === null || onStatus === void 0 ? void 0 : onStatus('loading the python runtime...');
    // One Python runtime for the page. A study with two different browser games
    // loads the program of each into it, one after the other.
    booted !== null && booted !== void 0 ? booted : (booted = loadPyodideRuntime());
    const pyodide = await booted;
    await pyodide.loadPackage('micropip');
    const micropip = pyodide.pyimport('micropip');
    for (const requirement of manifest.requires) {
        onStatus === null || onStatus === void 0 ? void 0 : onStatus('installing ' + requirement + '...');
        await micropip.install(requirement);
    }
    await installPackages(micropip, manifest.packages, options);
    await pyodide.runPythonAsync(manifest.source_bundle);
    // The state-hash hook the server ships, so the client hashes state the exact
    // way the server re-computes it. It runs before the driver, which uses it.
    await pyodide.runPythonAsync(manifest.state_hash_source);
    await pyodide.runPythonAsync(DRIVER);
    // The partner loads while the environment does, so the first frame is not the
    // frame that downloads a model.
    const partner = await buildPartner(manifest, options.addressOf, onStatus);
    const seated = Boolean(manifest.partner);
    onStatus === null || onStatus === void 0 ? void 0 : onStatus('environment ready');
    return {
        partner,
        partnerObservation: seated
            ? pyodide.globals.get('_partner_obs')
            : null,
        partnerActs: seated
            ? pyodide.globals.get('_partner_acts')
            : null,
        reset: pyodide.globals.get('_reset'),
        step: pyodide.globals.get('_step'),
        act: manifest.controls
            ? pyodide.globals.get('_act')
            : null,
        commands: pyodide.globals.get('_commands'),
        obsHash: pyodide.globals.get('_obs_hash'),
        actionHash: pyodide.globals.get('_action_hash'),
    };
}
// Wait until a frame is due, and then for the screen to draw. A game that steps
// in time with the screen moves smoothly; a timer alone is not in time with it,
// so the screen shows some frames two times and drops others.
export function screenFrame(due) {
    return new Promise((resolve) => {
        // A hidden tab draws nothing, so a timer ends the wait there.
        const late = setTimeout(resolve, Math.max(0, due - performance.now()) + 50);
        const tick = () => {
            // The screen is not exact: a frame that is due in 4 ms is due now.
            if (performance.now() < due - 4) {
                requestAnimationFrame(tick);
                return;
            }
            clearTimeout(late);
            resolve();
        };
        requestAnimationFrame(tick);
    });
}
/**
 * Run one browser episode to its end and return the transitions, the boundary,
 * and the action sequence. The runtime must already be preloaded, so the canvas
 * is never blank on a download.
 */
export async function playBrowserEpisode(runtime, manifest, options) {
    var _a, _b, _c;
    const { renderer, pressed, hash, onStatus, onPart } = options;
    const taps = (_a = options.taps) !== null && _a !== void 0 ? _a : [];
    const toCommands = () => runtime.commands().toJs({ create_proxies: false });
    const drawFrame = async (frame, keyframe) => {
        if (!renderer) {
            return;
        }
        const commands = toCommands();
        const renderDigest = await computeDigest(commands, hash);
        renderer.draw({ commands, ...packetMeta(manifest, frame, keyframe, renderDigest) });
    };
    onStatus === null || onStatus === void 0 ? void 0 : onStatus('playing...');
    runtime.reset(manifest.seed);
    const transitions = [];
    // The action sequence the client reports, so the server re-executes the run
    // under the same inputs and verifies the state-hash chain it produced.
    const actions = [];
    const mouse = (_b = options.mouse) !== null && _b !== void 0 ? _b : stillMouse();
    // What the partner did on the same frames. The server cannot score the
    // network, so it replays these when it runs the episode again.
    const partnerActions = [];
    // The seat holds its default until it first decides.
    let partnerAction = manifest.partner ? manifest.partner.default_action : 0;
    let frame = 0;
    let solved = false;
    // The server sets the cadence, because the server is what has to hold the
    // parts; a client choosing its own could report once at the end.
    const perPart = (_c = manifest.frames_per_part) !== null && _c !== void 0 ? _c : 0;
    let reportedTo = 0;
    const report = async (final, boundary) => {
        if (!onPart)
            return;
        if (!final && (perPart <= 0 || frame - reportedTo < perPart))
            return;
        if (final && frame === reportedTo && !boundary)
            return;
        const part = {
            first_frame: reportedTo + 1,
            final,
            transitions: transitions.slice(reportedTo),
            actions: actions.slice(reportedTo),
            partner_actions: partnerActions.slice(reportedTo),
            boundary,
        };
        reportedTo = frame;
        await onPart(part);
    };
    await drawFrame(0, true);
    await screenFrame(performance.now());
    // What the mouse did before the first frame is not a part of the game.
    readMouse(mouse);
    let due = performance.now();
    while (frame < manifest.max_steps) {
        // With a `controls` function, Python makes the action and keeps it; the
        // page keeps its text for the record and steps with `null`.
        let action = null;
        let recorded;
        if (runtime.act) {
            const keys = [...pressed].map((key) => (key.length === 1 ? key.toLowerCase() : key));
            recorded = JSON.parse(runtime.act(keys, ...readMouse(mouse)));
        }
        else {
            action = actionFor(manifest, pressed, taps);
            recorded = action;
        }
        if (manifest.partner && runtime.partnerActs) {
            if (runtime.partner && runtime.partnerObservation) {
                const seen = runtime.partnerObservation().toJs();
                partnerAction = await runtime.partner.decide(seen);
            }
            runtime.partnerActs(partnerAction);
            partnerActions.push(partnerAction);
        }
        const outcome = runtime.step(action).toJs();
        const terminated = outcome[2];
        const truncated = outcome[3];
        frame += 1;
        // The hash reads the post-step observation the driver holds, so it binds to
        // this frame; take it before the next step overwrites the driver state.
        transitions.push(transitionFor(manifest, runtime, frame, action));
        actions.push(recorded);
        await drawFrame(frame, false);
        await report(false, undefined);
        if (terminated) {
            solved = true;
            break;
        }
        if (truncated) {
            break;
        }
        if (manifest.fps > 0) {
            // Wait until the frame is due, not one full frame more: the work of a
            // frame takes time too, and a full wait after it makes the game slow.
            due = Math.max(due + 1000 / manifest.fps, performance.now());
            await screenFrame(due);
        }
    }
    const boundary = {
        episode_id: manifest.episode_id,
        interaction_id: manifest.interaction_id,
        kind: solved ? 'terminal' : 'reset',
        end_frame_exclusive: frame,
        authority: 'browser',
        state_hash: { algorithm: 'sha-256', hex: runtime.obsHash() },
    };
    await report(true, boundary);
    onStatus === null || onStatus === void 0 ? void 0 : onStatus(solved ? 'reached the goal' : 'episode ended');
    return { transitions, boundary, actions, partnerActions };
}
// The extra render-packet fields the browser path carries alongside the commands.
// The renderer reads only the commands; these ride along for parity with the
// server render packet.
function packetMeta(manifest, frame, keyframe, renderDigest) {
    return {
        episode_id: manifest.episode_id,
        seat_key: manifest.seat_key,
        frame_number: frame,
        render_digest: renderDigest,
        keyframe,
    };
}
