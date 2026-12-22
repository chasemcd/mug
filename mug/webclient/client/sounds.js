/**
 * The sounds of a game: the `sound` commands that a study's `render` makes.
 *
 * A drawing is made again on each frame, so a command is there for many frames.
 * Its sound plays one time: when its id is new. A two-person game can take frames
 * back and play them again, so an id that was here a moment ago is not new.
 */
/** How long an id that is gone is remembered, in milliseconds. */
const REMEMBER_MS = 2000;
/** A sound whose file arrives later than this is not played, in milliseconds. */
const LATE_MS = 300;
/** Nearer than this distance, a sound does not get louder. */
const NEAR = 5;
let context = null;
const files = new Map();
// A page has one audio context. A browser keeps it silent until the person does
// something on the page.
function audio() {
    if (context === null && typeof AudioContext !== 'undefined') {
        const made = new AudioContext();
        for (const does of ['pointerdown', 'keydown']) {
            addEventListener(does, () => {
                if (made.state !== 'running')
                    void made.resume();
            });
        }
        context = made;
    }
    return context;
}
/** Get one sound file, so that it is ready when a game needs it. */
export function prepareSound(url) {
    const speaker = audio();
    let file = files.get(url);
    if (file === undefined) {
        file = (async () => {
            if (speaker === null)
                return null;
            const response = await fetch(url);
            if (!response.ok)
                throw new Error('status ' + response.status);
            return speaker.decodeAudioData(await response.arrayBuffer());
        })().catch((why) => {
            console.warn('the sound ' + url + ' could not be loaded: ' + String(why));
            return null;
        });
        files.set(url, file);
    }
    return file;
}
/** The names that `heard` does not hold yet. It then holds them, for a while. */
export function newSounds(heard, ids, now) {
    const fresh = new Set(ids.filter((id) => !heard.has(id)));
    for (const id of ids)
        heard.set(id, now);
    for (const [id, last] of heard) {
        if (now - last > REMEMBER_MS)
            heard.delete(id);
    }
    return fresh;
}
export class Sounds {
    constructor(addressOf) {
        this.addressOf = addressOf;
        this.heard = new Map();
    }
    /** Play what is new in one frame. `eyes` is where the person is, and looks. */
    play(commands, eyes) {
        var _a, _b, _c;
        const speaker = audio();
        if (speaker === null)
            return;
        if (eyes === null || eyes === void 0 ? void 0 : eyes.at) {
            const [yaw, pitch] = [(_a = eyes.yaw) !== null && _a !== void 0 ? _a : 0, (_b = eyes.pitch) !== null && _b !== void 0 ? _b : 0];
            const flat = Math.cos(pitch);
            const up = Math.sin(pitch);
            speaker.listener.setPosition(...eyes.at);
            speaker.listener.setOrientation(flat * Math.cos(yaw), flat * Math.sin(yaw), up, -up * Math.cos(yaw), -up * Math.sin(yaw), flat);
        }
        const now = performance.now();
        const fresh = newSounds(this.heard, commands.map((one) => one.id), now);
        for (const command of commands) {
            if (!fresh.has(command.id))
                continue;
            const address = this.addressOf((_c = command.name) !== null && _c !== void 0 ? _c : '');
            if (address === null) {
                console.warn('the study declared no sound named ' + command.name);
                continue;
            }
            // `resume` waits until the browser lets the page make sounds. A sound that
            // waited too long is dropped, or all of them would play at once.
            void Promise.all([prepareSound(address), speaker.resume()]).then(([file]) => {
                if (file === null || performance.now() - now > LATE_MS)
                    return;
                this.start(speaker, file, command);
            });
        }
    }
    start(speaker, file, command) {
        var _a;
        const source = speaker.createBufferSource();
        source.buffer = file;
        const volume = speaker.createGain();
        volume.gain.value = (_a = command.strength) !== null && _a !== void 0 ? _a : 1;
        source.connect(volume);
        if (command.at) {
            const place = speaker.createPanner();
            place.refDistance = NEAR;
            place.setPosition(...command.at);
            volume.connect(place).connect(speaker.destination);
        }
        else {
            volume.connect(speaker.destination);
        }
        source.start();
    }
}
