/**
 * The seat renderer: a pure downstream view of the authoritative frame.
 *
 * It consumes a render packet -- a list of backend-neutral surface commands -- and
 * draws it on a canvas. This is the most swappable layer; a production backend can
 * replace the canvas 2D backend behind the `createRenderer` seam without touching
 * the environment or the protocol.
 *
 * Three things it does that a "draw the list" renderer does not.
 *
 * **It keeps an object model.** A command marked `persistent` with an `id` is an
 * object: it arrives once, is re-drawn every frame after that, is replaced when it
 * changes, and survives frames that do not mention it. A keyframe replaces the whole
 * model, which is how removal travels -- the packet carries no removal list, so a
 * frame that dropped an object is sent whole and whatever is not in it is gone.
 *
 * **It tweens.** Any object with an `id` may tween, whether or not it is
 * persistent -- a sprite redrawn whole each frame still moves from somewhere to
 * somewhere, and that is the common case for a character.
 * An object whose command carries `tween_duration` moves to its new
 * position over that many milliseconds instead of jumping, and the renderer drives
 * its own frames while a tween is running. The environment states the intent; how
 * it is honoured is the client's business.
 *
 * **It reads declared assets.** An `image` command names an asset the study
 * declared, and the asset table resolves it -- a whole image, or one named frame of a
 * sprite atlas. A name the table does not hold draws nothing rather than a
 * placeholder: an environment must not be able to silently render a missing sprite.
 */
import { Scene3D, isSolid } from './scene3d.js';
import { Sounds } from './sounds.js';
function isSound(command) {
    return command.op === 'sound';
}
/**
 * How small a line of text may be shrunk to fit. Below this nobody can read it,
 * so it is better to run past the edge and be seen to be wrong.
 */
const MIN_TEXT = 6;
function defaultNow() {
    return typeof performance === 'undefined' ? Date.now() : performance.now();
}
function defaultSchedule(callback) {
    if (typeof requestAnimationFrame === 'undefined') {
        setTimeout(callback, 16);
    }
    else {
        requestAnimationFrame(callback);
    }
}
class Canvas2DRenderer {
    constructor(canvas, options = {}) {
        this.canvas = canvas;
        this.options = options;
        this.objects = new Map();
        this.tweens = new Map();
        // Where each identified object was last told to be. It is kept for **every**
        // object with an id, not only the persistent ones: a sprite redrawn whole each
        // frame still moves from somewhere to somewhere, and tweening it is the whole
        // difference between walking and teleporting.
        this.places = new Map();
        this.ephemeral = [];
        this.animating = false;
        // The 3D picture behind this one. It is made when a 3D command first arrives.
        this.solid = null;
        this.sounds = null;
        this.sentImage = null;
        const ctx = canvas.getContext('2d');
        if (ctx === null) {
            throw new Error('the canvas has no 2d rendering context');
        }
        this.ctx = ctx;
    }
    get width() {
        var _a, _b;
        return (_b = (_a = this.options.logical) === null || _a === void 0 ? void 0 : _a.w) !== null && _b !== void 0 ? _b : this.canvas.width;
    }
    get height() {
        var _a, _b;
        return (_b = (_a = this.options.logical) === null || _a === void 0 ? void 0 : _a.h) !== null && _b !== void 0 ? _b : this.canvas.height;
    }
    resize(pixelWidth, pixelHeight) {
        if (this.canvas.width === pixelWidth && this.canvas.height === pixelHeight) {
            return;
        }
        this.canvas.width = pixelWidth;
        this.canvas.height = pixelHeight;
        this.paint();
    }
    get now() {
        var _a;
        return (_a = this.options.now) !== null && _a !== void 0 ? _a : defaultNow;
    }
    // A relative coordinate maps onto the canvas; a pixel coordinate is already
    // where it wants to be. A radius scales by the larger side, so a circle keeps
    // its shape on a canvas that is not square.
    xAt(command, value) {
        return command.relative === false ? value : value * this.width;
    }
    yAt(command, value) {
        return command.relative === false ? value : value * this.height;
    }
    rAt(command, value) {
        return command.relative === false
            ? value
            : value * Math.max(this.width, this.height);
    }
    draw(packet) {
        var _a, _b, _c, _d, _e;
        if (packet.keyframe) {
            // A keyframe is the whole scene, so nothing survives it that is not in it.
            this.objects.clear();
            this.tweens.clear();
            this.places.clear();
        }
        const ephemeral = [];
        const solid = packet.commands.filter(isSolid);
        if (solid.length > 0 || this.solid !== null) {
            (_a = this.solid) !== null && _a !== void 0 ? _a : (this.solid = new Scene3D(this.canvas, (_b = this.options.addressOf) !== null && _b !== void 0 ? _b : (() => null), (_c = this.options.onTrouble) !== null && _c !== void 0 ? _c : (() => undefined)));
            this.solid.draw(solid);
        }
        const sounds = packet.commands.filter(isSound);
        if (sounds.length > 0 || this.sounds !== null) {
            (_d = this.sounds) !== null && _d !== void 0 ? _d : (this.sounds = new Sounds((_e = this.options.addressOf) !== null && _e !== void 0 ? _e : (() => null)));
            this.sounds.play(sounds, solid.find((one) => one.op === 'eyes'));
        }
        for (const command of packet.commands) {
            if (isSolid(command) || isSound(command)) {
                continue;
            }
            // Every identified object is tracked, then kept or redrawn. Tweening used to
            // be tied to persistence, so a study that asked a redrawn sprite to move
            // smoothly was ignored and its object jumped a whole square per frame.
            this.track(command);
            if (command.persistent && typeof command.id === 'string') {
                this.objects.set(command.id, command);
            }
            else {
                ephemeral.push(command);
            }
        }
        this.ephemeral = ephemeral;
        this.paint();
    }
    /**
     * Note that one object moved, and start its tween when it asked for one.
     *
     * A tween runs from where the object **is on the screen right now**, not from
     * where it was last told to be. Those differ when a second move arrives while
     * the first is still running -- a character walking two squares in quick
     * succession -- and starting from the stale place would snap it backwards
     * before it went on.
     */
    track(command) {
        var _a, _b, _c;
        const id = command.id;
        if (typeof id !== 'string') {
            return;
        }
        const target = { x: (_a = command.x) !== null && _a !== void 0 ? _a : 0, y: (_b = command.y) !== null && _b !== void 0 ? _b : 0 };
        const previous = this.places.get(id);
        if (previous === undefined) {
            this.places.set(id, target);
            return;
        }
        if (previous.x === target.x && previous.y === target.y) {
            return;
        }
        const duration = (_c = command.tween_duration) !== null && _c !== void 0 ? _c : 0;
        if (duration > 0) {
            const from = this.where(id, previous);
            this.tweens.set(id, {
                fromX: from.x,
                fromY: from.y,
                startedAt: this.now(),
                duration,
            });
        }
        else {
            // A move with no tween is a jump, and it cancels whatever was running.
            this.tweens.delete(id);
        }
        this.places.set(id, target);
    }
    /**
     * Return where one object is on the screen now: part way through a running
     * tween, or at the last place it was told to be.
     */
    where(id, previous) {
        const tween = this.tweens.get(id);
        if (tween === undefined) {
            return { x: previous.x, y: previous.y };
        }
        const elapsed = this.now() - tween.startedAt;
        if (elapsed >= tween.duration) {
            return { x: previous.x, y: previous.y };
        }
        const progress = tween.duration === 0 ? 1 : elapsed / tween.duration;
        return {
            x: tween.fromX + (previous.x - tween.fromX) * progress,
            y: tween.fromY + (previous.y - tween.fromY) * progress,
        };
    }
    /** Return where an object is right now, part way through any tween it has. */
    placed(command) {
        var _a, _b;
        const id = command.id;
        if (typeof id !== 'string') {
            return command;
        }
        const tween = this.tweens.get(id);
        if (tween === undefined) {
            return command;
        }
        const elapsed = this.now() - tween.startedAt;
        if (elapsed >= tween.duration) {
            this.tweens.delete(id);
            return command;
        }
        const progress = tween.duration === 0 ? 1 : elapsed / tween.duration;
        return {
            ...command,
            x: tween.fromX + (((_a = command.x) !== null && _a !== void 0 ? _a : 0) - tween.fromX) * progress,
            y: tween.fromY + (((_b = command.y) !== null && _b !== void 0 ? _b : 0) - tween.fromY) * progress,
        };
    }
    paint() {
        // One transform puts the whole drawing on the canvas, whatever size the
        // canvas is now. Everything below it works in the drawing's own units and
        // knows nothing about the screen.
        this.ctx.setTransform(this.canvas.width / this.width, 0, 0, this.canvas.height / this.height, 0, 0);
        this.ctx.clearRect(0, 0, this.width, this.height);
        const drawing = [...this.objects.values(), ...this.ephemeral]
            .map((command) => this.placed(command))
            .sort((a, b) => { var _a, _b; return ((_a = a.depth) !== null && _a !== void 0 ? _a : 0) - ((_b = b.depth) !== null && _b !== void 0 ? _b : 0); });
        for (const command of drawing) {
            this.drawCommand(command);
        }
        this.animate();
    }
    /** Keep drawing while a tween is running, and stop the moment none is. */
    animate() {
        var _a;
        if (this.tweens.size === 0 || this.animating) {
            return;
        }
        this.animating = true;
        const schedule = (_a = this.options.schedule) !== null && _a !== void 0 ? _a : defaultSchedule;
        schedule(() => {
            this.animating = false;
            if (this.tweens.size > 0) {
                this.paint();
            }
        });
    }
    drawCommand(command) {
        var _a, _b, _c, _d, _e, _f, _g, _h, _j, _k, _l, _m, _o, _p, _q, _r, _s, _t, _u, _v, _w, _x, _y, _z, _0, _1, _2, _3, _4, _5;
        const ctx = this.ctx;
        ctx.globalAlpha = (_a = command.alpha) !== null && _a !== void 0 ? _a : 1;
        ctx.fillStyle = (_b = command.color) !== null && _b !== void 0 ? _b : '#000000';
        ctx.strokeStyle = (_c = command.color) !== null && _c !== void 0 ? _c : '#000000';
        ctx.lineWidth = 2;
        switch (command.op) {
            case 'circle':
                ctx.beginPath();
                ctx.arc(this.xAt(command, (_d = command.x) !== null && _d !== void 0 ? _d : 0), this.yAt(command, (_e = command.y) !== null && _e !== void 0 ? _e : 0), this.rAt(command, (_f = command.radius) !== null && _f !== void 0 ? _f : 0), 0, Math.PI * 2);
                this.paintPath(command, true);
                break;
            case 'ellipse':
                ctx.beginPath();
                ctx.ellipse(this.xAt(command, (_g = command.x) !== null && _g !== void 0 ? _g : 0), this.yAt(command, (_h = command.y) !== null && _h !== void 0 ? _h : 0), this.xAt(command, (_j = command.rx) !== null && _j !== void 0 ? _j : 0), this.yAt(command, (_k = command.ry) !== null && _k !== void 0 ? _k : 0), (_l = command.angle) !== null && _l !== void 0 ? _l : 0, 0, Math.PI * 2);
                this.paintPath(command, true);
                break;
            case 'arc':
                ctx.beginPath();
                ctx.arc(this.xAt(command, (_m = command.x) !== null && _m !== void 0 ? _m : 0), this.yAt(command, (_o = command.y) !== null && _o !== void 0 ? _o : 0), this.rAt(command, (_p = command.radius) !== null && _p !== void 0 ? _p : 0), (_q = command.start_angle) !== null && _q !== void 0 ? _q : 0, (_r = command.end_angle) !== null && _r !== void 0 ? _r : Math.PI * 2);
                // An arc is a stroke unless the drawing asked for a filled wedge, which
                // is a different shape: the fill closes it back through the centre.
                this.paintPath(command, false);
                break;
            case 'rect':
                if (command.fill === false) {
                    ctx.strokeRect(this.xAt(command, (_s = command.x) !== null && _s !== void 0 ? _s : 0), this.yAt(command, (_t = command.y) !== null && _t !== void 0 ? _t : 0), this.xAt(command, (_u = command.w) !== null && _u !== void 0 ? _u : 0), this.yAt(command, (_v = command.h) !== null && _v !== void 0 ? _v : 0));
                }
                else {
                    ctx.fillRect(this.xAt(command, (_w = command.x) !== null && _w !== void 0 ? _w : 0), this.yAt(command, (_x = command.y) !== null && _x !== void 0 ? _x : 0), this.xAt(command, (_y = command.w) !== null && _y !== void 0 ? _y : 0), this.yAt(command, (_z = command.h) !== null && _z !== void 0 ? _z : 0));
                }
                break;
            case 'line':
                this.path(command, (_0 = command.points) !== null && _0 !== void 0 ? _0 : []);
                ctx.stroke();
                break;
            case 'polygon':
                this.path(command, (_1 = command.points) !== null && _1 !== void 0 ? _1 : []);
                ctx.closePath();
                this.paintPath(command, true);
                break;
            case 'text': {
                // Text is shrunk to what is left of the picture, and never grown. A study
                // says how large its writing is in the units of its own drawing, and a
                // picture small enough for the words not to fit shows them cut off at the
                // edge -- a score that reads "Dishes delivered: 0" and stops. Only the
                // renderer can measure a string, so only the renderer can do this.
                const at = this.xAt(command, (_2 = command.x) !== null && _2 !== void 0 ? _2 : 0);
                const size = (_3 = command.font_size) !== null && _3 !== void 0 ? _3 : 16;
                const face = (points) => points + 'px system-ui, sans-serif';
                ctx.font = face(size);
                const words = (_4 = command.text) !== null && _4 !== void 0 ? _4 : '';
                const room = this.width - at;
                const wide = ctx.measureText(words).width;
                if (wide > room && room > 0) {
                    ctx.font = face(Math.max(MIN_TEXT, (size * room) / wide));
                }
                ctx.fillText(words, at, this.yAt(command, (_5 = command.y) !== null && _5 !== void 0 ? _5 : 0));
                break;
            }
            case 'image':
                this.drawImage(command);
                break;
            default:
                break;
        }
        ctx.globalAlpha = 1;
    }
    paintPath(command, fillByDefault) {
        var _a;
        const filled = (_a = command.fill) !== null && _a !== void 0 ? _a : fillByDefault;
        if (filled) {
            this.ctx.fill();
        }
        else {
            this.ctx.stroke();
        }
    }
    /**
     * A frame that the environment drew travels inside the command as a PNG. It is
     * decoded one time. Until it is ready, the frame before it stays on the screen.
     */
    sentPicture(png) {
        if (this.sentPng !== png) {
            this.sentPng = png;
            const image = new Image();
            image.onload = () => {
                if (this.sentPng !== png) {
                    return;
                }
                this.sentImage = image;
                this.paint();
            };
            image.src = `data:image/png;base64,${png}`;
        }
        return this.sentImage;
    }
    drawImage(command) {
        var _a, _b, _c, _d, _e, _f, _g;
        const assets = this.options.assets;
        const name = (_a = command.image_name) !== null && _a !== void 0 ? _a : '';
        const sent = (_b = command.extras) === null || _b === void 0 ? void 0 : _b.png;
        let image;
        if (typeof sent === 'string') {
            image = this.sentPicture(sent);
        }
        else {
            if (assets === undefined || typeof command.image_name !== 'string') {
                return;
            }
            image = assets.image(name);
        }
        if (image === null) {
            // A study that declared no such asset renders nothing here. Drawing a
            // placeholder would let a missing sprite reach a participant unnoticed.
            return;
        }
        const ctx = this.ctx;
        // A sprite is pixel art: scaled up without smoothing, every sprite pixel is
        // a crisp square rather than a blur.
        ctx.imageSmoothingEnabled = false;
        const x = this.xAt(command, (_c = command.x) !== null && _c !== void 0 ? _c : 0);
        const y = this.yAt(command, (_d = command.y) !== null && _d !== void 0 ? _d : 0);
        const w = this.xAt(command, (_e = command.w) !== null && _e !== void 0 ? _e : 0);
        const h = this.yAt(command, (_f = command.h) !== null && _f !== void 0 ? _f : 0);
        const angle = (_g = command.angle) !== null && _g !== void 0 ? _g : 0;
        if (angle !== 0) {
            ctx.save();
            ctx.translate(x + w / 2, y + h / 2);
            ctx.rotate(angle);
            ctx.translate(-(x + w / 2), -(y + h / 2));
        }
        const frame = command.frame === undefined || (assets === null || assets === void 0 ? void 0 : assets.frame) === undefined
            ? null
            : assets.frame(name, command.frame);
        if (frame === null) {
            ctx.drawImage(image, x, y, w, h);
        }
        else {
            ctx.drawImage(image, frame.sx, frame.sy, frame.sw, frame.sh, x, y, w, h);
        }
        if (angle !== 0) {
            ctx.restore();
        }
    }
    path(command, points) {
        const ctx = this.ctx;
        ctx.beginPath();
        points.forEach(([x, y], index) => {
            const px = this.xAt(command, x);
            const py = this.yAt(command, y);
            if (index === 0) {
                ctx.moveTo(px, py);
            }
            else {
                ctx.lineTo(px, py);
            }
        });
    }
}
/** The seam: build a renderer for a canvas. Swap the backend here. */
export function createRenderer(canvas, options = {}) {
    return new Canvas2DRenderer(canvas, options);
}
