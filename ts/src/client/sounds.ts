/**
 * The sounds of a game: the `sound` commands that a study's `render` makes.
 *
 * A drawing is made again on each frame, so a command is there for many frames.
 * Its sound plays one time: when its id is new. A two-person game can take frames
 * back and play them again, so an id that was here a moment ago is not new.
 */

import type { SolidCommand } from './scene3d.js';

/** How long an id that is gone is remembered, in milliseconds. */
const REMEMBER_MS = 2000;
/** A sound whose file arrives later than this is not played, in milliseconds. */
const LATE_MS = 300;
/** Nearer than this distance, a sound does not get louder. */
const NEAR = 5;

let context: AudioContext | null = null;
const files = new Map<string, Promise<AudioBuffer | null>>();

// A page has one audio context. A browser keeps it silent until the person does
// something on the page.
function audio(): AudioContext | null {
  if (context === null && typeof AudioContext !== 'undefined') {
    const made = new AudioContext();
    for (const does of ['pointerdown', 'keydown']) {
      addEventListener(does, () => {
        if (made.state !== 'running') void made.resume();
      });
    }
    context = made;
  }
  return context;
}

/** Get one sound file, so that it is ready when a game needs it. */
export function prepareSound(url: string): Promise<AudioBuffer | null> {
  const speaker = audio();
  let file = files.get(url);
  if (file === undefined) {
    file = (async () => {
      if (speaker === null) return null;
      const response = await fetch(url);
      if (!response.ok) throw new Error('status ' + response.status);
      return speaker.decodeAudioData(await response.arrayBuffer());
    })().catch((why: unknown) => {
      console.warn('the sound ' + url + ' could not be loaded: ' + String(why));
      return null;
    });
    files.set(url, file);
  }
  return file;
}

/** The names that `heard` does not hold yet. It then holds them, for a while. */
export function newSounds(
  heard: Map<string, number>, ids: readonly string[], now: number,
): Set<string> {
  const fresh = new Set(ids.filter((id) => !heard.has(id)));
  for (const id of ids) heard.set(id, now);
  for (const [id, last] of heard) {
    if (now - last > REMEMBER_MS) heard.delete(id);
  }
  return fresh;
}

export class Sounds {
  private readonly heard = new Map<string, number>();

  constructor(private readonly addressOf: (name: string) => string | null) {}

  /** Play what is new in one frame. `eyes` is where the person is, and looks. */
  play(commands: readonly SolidCommand[], eyes: SolidCommand | undefined): void {
    const speaker = audio();
    if (speaker === null) return;
    if (eyes?.at) {
      const [yaw, pitch] = [eyes.yaw ?? 0, eyes.pitch ?? 0];
      const flat = Math.cos(pitch);
      const up = Math.sin(pitch);
      speaker.listener.setPosition(...eyes.at);
      speaker.listener.setOrientation(
        flat * Math.cos(yaw), flat * Math.sin(yaw), up,
        -up * Math.cos(yaw), -up * Math.sin(yaw), flat,
      );
    }
    const now = performance.now();
    const fresh = newSounds(this.heard, commands.map((one) => one.id), now);
    for (const command of commands) {
      if (!fresh.has(command.id)) continue;
      const address = this.addressOf(command.name ?? '');
      if (address === null) {
        console.warn('the study declared no sound named ' + command.name);
        continue;
      }
      // `resume` waits until the browser lets the page make sounds. A sound that
      // waited too long is dropped, or all of them would play at once.
      void Promise.all([prepareSound(address), speaker.resume()]).then(([file]) => {
        if (file === null || performance.now() - now > LATE_MS) return;
        this.start(speaker, file, command);
      });
    }
  }

  private start(speaker: AudioContext, file: AudioBuffer, command: SolidCommand): void {
    const source = speaker.createBufferSource();
    source.buffer = file;
    const volume = speaker.createGain();
    volume.gain.value = command.strength ?? 1;
    source.connect(volume);
    if (command.at) {
      const place = speaker.createPanner();
      place.refDistance = NEAR;
      place.setPosition(...command.at);
      volume.connect(place).connect(speaker.destination);
    } else {
      volume.connect(speaker.destination);
    }
    source.start();
  }
}
