/**
 * Load the pictures a study declared, and hand them to the renderer by name.
 *
 * The handshake carries one entry per declared asset: the digest that addresses
 * it, the media type, the address to fetch it from, and the atlas frames when it
 * has any. This module fetches them all, decodes them, and answers the renderer's
 * two questions -- what image is `ball`, and where is `hero`'s "walk-1.png".
 *
 * **Nothing is drawn from a name nobody declared.** An unknown name answers null
 * and the renderer draws nothing, rather than a placeholder that would let a
 * missing sprite reach a participant unnoticed.
 *
 * The decoder is injected, so a test drives the whole table with no browser: the
 * browser passes one that builds an `Image` from a blob, and a test passes one
 * that returns a stand-in.
 */
import { prepareSound } from './sounds.js';
/** The renderer's asset table, plus the loading it needs done first. */
export class LoadedAssets {
    constructor() {
        this.images = new Map();
        this.frames = new Map();
        this.addresses = new Map();
    }
    image(name) {
        var _a;
        return (_a = this.images.get(name)) !== null && _a !== void 0 ? _a : null;
    }
    /**
     * Where a declared file is served, by the name the study gave it.
     *
     * A written page shows a picture by name and the address is looked up here, so
     * nothing a study writes becomes a request to somewhere it did not declare.
     */
    url(name) {
        var _a;
        return (_a = this.addresses.get(name)) !== null && _a !== void 0 ? _a : null;
    }
    /**
     * One frame of a sheet, by the name it was packed under.
     *
     * A name the sheet does not hold answers null and the renderer draws the whole
     * image, rather than drawing whichever sprite happened to sit at an index.
     */
    frame(name, packed) {
        var _a;
        const sheet = this.frames.get(name);
        if (sheet === undefined) {
            return null;
        }
        return (_a = sheet[packed]) !== null && _a !== void 0 ? _a : null;
    }
    /** Whether anything at all was loaded, so a caller can skip the table. */
    get empty() {
        return this.images.size === 0;
    }
    /**
     * Load every declared asset, and keep the ones that arrived.
     *
     * One picture that fails to load does not fail the rest: the study loses that
     * one drawing and the participant keeps their session, which is the better
     * trade in every study where the picture is not the experiment.
     */
    async load(manifest, decode) {
        const names = Object.keys(manifest).sort();
        await Promise.all(names.map(async (name) => {
            var _a;
            const declared = manifest[name];
            if (declared === undefined) {
                return;
            }
            this.addresses.set(name, declared.url);
            if (declared.frames !== undefined &&
                Object.keys(declared.frames).length > 0) {
                this.frames.set(name, declared.frames);
            }
            // A study may ship a file that is not a picture -- an exported network a
            // browser-run partner plays with. It is served the same way and has an
            // address like everything else, but decoding it as an image would fail
            // once per load and say nothing, so it is not attempted.
            if ((_a = declared.media_type) === null || _a === void 0 ? void 0 : _a.startsWith('audio/')) {
                await prepareSound(declared.url);
                return;
            }
            if (declared.media_type && !declared.media_type.startsWith('image/')) {
                return;
            }
            try {
                const image = await decode(declared);
                if (image !== null) {
                    this.images.set(name, image);
                }
            }
            catch {
                // A picture that will not decode is a picture the study does not draw.
            }
        }));
    }
}
/** Build the browser decoder: fetch the bytes and decode them into an image. */
export function browserDecoder(fetchAsset) {
    return async (asset) => {
        const response = await fetchAsset(asset.url);
        if (!response.ok) {
            return null;
        }
        const blob = await response.blob();
        if (typeof createImageBitmap === 'function') {
            return createImageBitmap(blob);
        }
        return await new Promise((resolve) => {
            const element = new Image();
            const address = URL.createObjectURL(blob);
            element.onload = () => resolve(element);
            element.onerror = () => resolve(null);
            element.src = address;
        });
    };
}
