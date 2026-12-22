/**
 * The 3D picture of a game: the commands `box`, `sphere`, `model` and the others
 * that a study's `render` makes, drawn with three.js on a canvas of its own
 * behind the 2D canvas.
 *
 * A position is `(x, y, height)` in the units of the environment, so height is
 * the z axis here. Each frame gives the whole list of commands. An object keeps
 * its name from frame to frame: a name that is new is built, a name that is
 * still there is moved, and a name that is gone is taken out.
 *
 * three.js is loaded only when a drawing has a 3D command. It is a pinned copy
 * that the study's own server gives (`mug/webclient/vendor/three`).
 */
const THREE_URL = '/static/vendor/three/three.module.min.js';
const GLTF_URL = '/static/vendor/three/addons/loaders/GLTFLoader.js';
const SOLID_OPS = new Set([
    'box', 'sphere', 'capsule', 'disc', 'beam', 'label', 'model',
    'sun', 'lamp', 'daylight', 'sky', 'eyes',
]);
const LIGHTS = new Set(['sun', 'lamp', 'daylight']);
/** Whether one command belongs to the 3D picture. */
export function isSolid(command) {
    return SOLID_OPS.has(command.op);
}
// shortcut: one sun lights a square of this half-width around the middle of the
// world with shadows; make it follow the camera when a map is larger.
const SHADOW_REACH = 20;
export class Scene3D {
    constructor(flat, addressOf, onTrouble) {
        var _a;
        this.flat = flat;
        this.addressOf = addressOf;
        this.onTrouble = onTrouble;
        this.three = null;
        this.loading = null;
        this.latest = [];
        this.gl = null;
        this.scene = null;
        this.camera = null;
        this.made = new Map();
        this.models = new Map();
        this.view = document.createElement('canvas');
        this.view.style.position = 'absolute';
        this.view.setAttribute('aria-hidden', 'true');
        (_a = flat.parentElement) === null || _a === void 0 ? void 0 : _a.insertBefore(this.view, flat);
        // The 2D canvas stays on top and lets the world show through.
        flat.style.position = 'relative';
        flat.style.background = 'transparent';
    }
    /** Draw the 3D commands of one frame. The first frames wait for three.js. */
    draw(commands) {
        var _a;
        this.latest = commands;
        if (this.three === null) {
            (_a = this.loading) !== null && _a !== void 0 ? _a : (this.loading = this.load().catch((why) => {
                console.error(why);
                this.onTrouble('this browser cannot draw the 3D picture');
            }));
            return;
        }
        this.paint();
    }
    async load() {
        const three = (await import(/* @vite-ignore */ THREE_URL));
        this.gl = new three.WebGLRenderer({ canvas: this.view, antialias: true });
        this.gl.shadowMap.enabled = true;
        this.gl.shadowMap.type = three.PCFSoftShadowMap;
        this.scene = new three.Scene();
        this.camera = new three.PerspectiveCamera(75, 1, 0.02, 500);
        this.camera.up.set(0, 0, 1);
        this.three = three;
        this.paint();
    }
    fit() {
        const flat = this.flat;
        this.view.style.left = `${flat.offsetLeft}px`;
        this.view.style.top = `${flat.offsetTop}px`;
        this.view.style.width = `${flat.offsetWidth}px`;
        this.view.style.height = `${flat.offsetHeight}px`;
        this.view.style.borderRadius = getComputedStyle(flat).borderRadius;
        if (this.view.width !== flat.width || this.view.height !== flat.height) {
            this.gl.setSize(flat.width, flat.height, false);
        }
        this.camera.aspect = flat.width / Math.max(1, flat.height);
    }
    paint() {
        var _a, _b;
        const three = this.three;
        this.fit();
        // With no light, each shape has its plain colour and no shading.
        const lit = this.latest.some((command) => LIGHTS.has(command.op));
        const seen = new Set();
        for (const command of this.latest) {
            if (command.op === 'eyes') {
                this.look(command);
                continue;
            }
            if (command.op === 'sky') {
                this.scene.background = new three.Color((_a = command.color) !== null && _a !== void 0 ? _a : '#000000');
                this.scene.fog = command.radius
                    ? new three.Fog((_b = command.color) !== null && _b !== void 0 ? _b : '#000000', command.radius * 0.2, command.radius)
                    : null;
                continue;
            }
            seen.add(command.id);
            const built = shapeOf(command, lit);
            let made = this.made.get(command.id);
            if (made === undefined || made.built !== built) {
                if (made)
                    this.discard(made.object);
                made = { built, object: this.build(command, lit) };
                this.made.set(command.id, made);
                this.scene.add(made.object);
            }
            this.place(made.object, command);
        }
        for (const [id, made] of this.made) {
            if (!seen.has(id)) {
                this.discard(made.object);
                this.made.delete(id);
            }
        }
        this.camera.updateProjectionMatrix();
        this.gl.render(this.scene, this.camera);
    }
    // Take an object out, and give its memory on the graphics card back. The parts
    // of a model file stay: each copy of the model shares them.
    discard(object) {
        var _a, _b, _c;
        this.scene.remove(object);
        if (object.isMesh)
            object.geometry.dispose();
        (_b = (_a = object.material) === null || _a === void 0 ? void 0 : _a.map) === null || _b === void 0 ? void 0 : _b.dispose();
        (_c = object.material) === null || _c === void 0 ? void 0 : _c.dispose();
        if (object.isLight)
            object.dispose();
    }
    look(command) {
        var _a, _b, _c, _d;
        const [x, y, z] = (_a = command.at) !== null && _a !== void 0 ? _a : [0, 0, 0];
        const yaw = (_b = command.yaw) !== null && _b !== void 0 ? _b : 0;
        const pitch = (_c = command.pitch) !== null && _c !== void 0 ? _c : 0;
        this.camera.fov = (_d = command.fov) !== null && _d !== void 0 ? _d : 75;
        this.camera.position.set(x, y, z);
        this.camera.lookAt(x + Math.cos(pitch) * Math.cos(yaw), y + Math.cos(pitch) * Math.sin(yaw), z + Math.sin(pitch));
    }
    material(command, lit) {
        var _a, _b;
        const three = this.three;
        const alpha = (_a = command.alpha) !== null && _a !== void 0 ? _a : 1;
        const shared = {
            color: (_b = command.color) !== null && _b !== void 0 ? _b : '#888888',
            transparent: alpha < 1,
            opacity: alpha,
        };
        if (!lit || command.glow) {
            return new three.MeshBasicMaterial(shared);
        }
        return new three.MeshStandardMaterial({ ...shared, roughness: 0.85 });
    }
    mesh(geometry, command, lit) {
        var _a;
        const mesh = new this.three.Mesh(geometry, this.material(command, lit));
        mesh.castShadow = lit && !command.glow && ((_a = command.alpha) !== null && _a !== void 0 ? _a : 1) === 1;
        mesh.receiveShadow = lit;
        return mesh;
    }
    // Build the object of one command. Its place is set after, on each frame.
    build(command, lit) {
        var _a, _b, _c, _d, _e, _f, _g, _h, _j;
        const three = this.three;
        const radius = (_a = command.radius) !== null && _a !== void 0 ? _a : 0.5;
        const height = (_b = command.height) !== null && _b !== void 0 ? _b : 1;
        switch (command.op) {
            case 'box': {
                const [w, d, h] = (_c = command.sides) !== null && _c !== void 0 ? _c : [1, 1, 1];
                // The middle of the bottom corner edge is the origin, so a turn (yaw)
                // goes about the corner that the study gave.
                const geometry = new three.BoxGeometry(w, d, h).translate(w / 2, d / 2, h / 2);
                return this.mesh(geometry, command, lit);
            }
            case 'sphere':
                return this.mesh(new three.SphereGeometry(radius, 24, 16), command, lit);
            case 'capsule': {
                const middle = Math.max(0, height - 2 * radius);
                const geometry = new three.CapsuleGeometry(radius, middle, 6, 16)
                    .rotateX(Math.PI / 2)
                    .translate(0, 0, height / 2);
                return this.mesh(geometry, command, lit);
            }
            case 'disc': {
                const geometry = new three.CylinderGeometry(radius, radius, height, 32)
                    .rotateX(Math.PI / 2)
                    .translate(0, 0, height / 2);
                return this.mesh(geometry, command, lit);
            }
            case 'beam': {
                // A bar of length one along the z axis. `place` makes it reach `end`.
                const geometry = new three.CylinderGeometry(radius, radius, 1, 8)
                    .rotateX(Math.PI / 2)
                    .translate(0, 0, 0.5);
                return this.mesh(geometry, command, lit);
            }
            case 'label':
                return this.words(command);
            case 'model':
                return this.figure(command);
            case 'sun': {
                const light = new three.DirectionalLight((_d = command.color) !== null && _d !== void 0 ? _d : '#ffffff', (_e = command.strength) !== null && _e !== void 0 ? _e : 1);
                light.castShadow = Boolean(command.shadows);
                light.shadow.mapSize.set(2048, 2048);
                const box = light.shadow.camera;
                box.left = box.bottom = -SHADOW_REACH;
                box.right = box.top = SHADOW_REACH;
                box.far = 4 * SHADOW_REACH;
                light.shadow.bias = -0.0005;
                const group = new three.Group();
                group.add(light, light.target);
                return group;
            }
            case 'lamp':
                return new three.PointLight((_f = command.color) !== null && _f !== void 0 ? _f : '#ffffff', (_g = command.strength) !== null && _g !== void 0 ? _g : 1, radius, 1);
            case 'daylight':
                return new three.AmbientLight((_h = command.color) !== null && _h !== void 0 ? _h : '#ffffff', (_j = command.strength) !== null && _j !== void 0 ? _j : 0.5);
            default:
                return new three.Group();
        }
    }
    place(object, command) {
        var _a, _b;
        const three = this.three;
        const [x, y, z] = (_a = command.at) !== null && _a !== void 0 ? _a : [0, 0, 0];
        if (command.op === 'sun') {
            // `at` is the direction in which the light goes. The light is far away
            // on the other side, and it points at the middle of the world.
            const toward = new three.Vector3(x, y, z).normalize();
            object.children[0].position.copy(toward.multiplyScalar(-2 * SHADOW_REACH));
            return;
        }
        object.position.set(x, y, z);
        if (command.op === 'beam' && command.end) {
            const along = new three.Vector3(...command.end).sub(object.position);
            const length = along.length() || 1e-6;
            object.scale.set(1, 1, length);
            object.quaternion.setFromUnitVectors(new three.Vector3(0, 0, 1), along.divideScalar(length));
            return;
        }
        if (command.op === 'box' || command.op === 'model') {
            object.rotation.z = (_b = command.yaw) !== null && _b !== void 0 ? _b : 0;
        }
    }
    // Text on a picture that turns to the camera.
    words(command) {
        var _a, _b, _c;
        const three = this.three;
        const text = (_a = command.text) !== null && _a !== void 0 ? _a : '';
        const paper = document.createElement('canvas');
        const pen = paper.getContext('2d');
        const font = '600 64px system-ui, sans-serif';
        pen.font = font;
        paper.width = Math.ceil(pen.measureText(text).width) + 16;
        paper.height = 80;
        pen.font = font;
        pen.fillStyle = (_b = command.color) !== null && _b !== void 0 ? _b : '#ffffff';
        pen.textBaseline = 'middle';
        pen.fillText(text, 8, 40);
        const sprite = new three.Sprite(new three.SpriteMaterial({ map: new three.CanvasTexture(paper), depthTest: false }));
        const high = (_c = command.radius) !== null && _c !== void 0 ? _c : 0.2;
        sprite.scale.set((high * paper.width) / paper.height, high, 1);
        return sprite;
    }
    // A model file. The group is empty until the file is here.
    figure(command) {
        var _a;
        const three = this.three;
        const group = new three.Group();
        const name = (_a = command.name) !== null && _a !== void 0 ? _a : '';
        const address = this.addressOf(name);
        if (address === null) {
            console.warn('the study declared no model named ' + name);
            return group;
        }
        let loaded = this.models.get(name);
        if (loaded === undefined) {
            loaded = import(/* @vite-ignore */ GLTF_URL).then((module) => new module.GLTFLoader().loadAsync(address));
            this.models.set(name, loaded);
        }
        void loaded.then((file) => {
            var _a;
            const copy = file.scene.clone(true);
            // A model file has its height on the y axis. Here height is z.
            copy.rotation.x = Math.PI / 2;
            copy.scale.setScalar((_a = command.scale) !== null && _a !== void 0 ? _a : 1);
            copy.traverse((part) => {
                part.castShadow = part.receiveShadow = true;
            });
            group.add(copy);
        }, (why) => console.warn('the model ' + name + ' could not be loaded: ' + String(why)));
        return group;
    }
}
// What makes an object a different object: when this text changes, the object
// is built again. A place or a direction is not in it.
function shapeOf(command, lit) {
    return JSON.stringify([
        command.op, command.sides, command.radius, command.height, command.color,
        command.alpha, command.glow, command.text, command.name, command.scale,
        command.strength, command.shadows, lit,
    ]);
}
