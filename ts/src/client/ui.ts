/**
 * Form, content, and completion rendering.
 *
 * These render the delivered activity into the app element and, for a form or a
 * content page, collect the answer and hand it to the driver, which submits a
 * `flow.advance`. They touch the DOM directly, so they run only in the browser;
 * the transport and the command minter stay DOM-free and testable without one.
 */

import { JsonValue } from '../kernel/index.js';
import { BrowserManifest } from './browserGame.js';
import { MeshManifest } from './p2pGame.js';
import { PictureAddresses, renderMarkdown } from './markdown.js';
import {
  ChatAxisFrame,
  ChatCandidatesFrame,
  LobbyChange,
  LobbyFrame,
  LobbyPerson,
} from './session.js';

/** A single form field. */
export interface FormField {
  field_key: string;
  kind: 'likert' | 'choice' | 'text' | 'number' | 'slider' | 'rating';
  label: string;
  required?: boolean;
  options?: string[];
  scale?: number;
}

/** A form activity. */
export interface FormDelivery {
  kind: 'form';
  activity_key: string;
  form: { form_key: string; version: number; fields: FormField[] };
}

/** A content-page activity. */
export interface ContentDelivery {
  kind: 'content';
  activity_key: string;
  content: {
    content_key: string;
    response_required: boolean;
    version: number;
    body: { text?: string };
  };
}

/**
 * An interactive activity: a game, or a conversation the participant holds.
 *
 * The mode names which runtime owns it. `server`, `browser`, and `peer` step an
 * environment; `chat` carries a recorded conversation instead, and the client
 * renders a transcript rather than a canvas.
 */
export interface GameDelivery {
  kind: 'game';
  activity_key: string;
  mode: 'server' | 'browser' | 'peer' | 'chat';
  countdown?: number;
  /** What the participant reads beside the game while they play it. */
  caption?: string;
  /**
   * How large the picture this game draws is, in pixels. A drawing is relative,
   * so it has no size of its own and only the study knows how large it should be.
   * With none said, 600 by 400 stands.
   */
  size?: readonly number[];
  manifest?: BrowserManifest | MeshManifest;
  /** True when people choose their own team in a lobby before this match. */
  lobby?: boolean;
  /**
   * Set when this activity is a game and a conversation at once, and where.
   * `icons` maps what the screen calls a speaker to the name of a declared
   * picture, drawn beside their lines.
   */
  chat?: { placement?: 'beside' | 'below' | 'drawer'; icons?: Record<string, string> };
  /**
   * False when this participant has no seat and only watches. A study may seat a
   * model or a bot in every agent and give the person none; their keys then move
   * nothing, and the screen must not say they do. Absent means they play.
   */
  plays?: boolean;
  /**
   * False when this participant watches and the study did not let watchers
   * write: the conversation is read only, and no message box is shown.
   */
  writes?: boolean;
  /** On the older `mode: 'chat'` spelling: a speaker's name to a declared picture. */
  icons?: Record<string, string>;
}

/**
 * A conversation activity: the participant talks, and the client renders a transcript.
 *
 * It is its own kind. A conversation used to be delivered as a game with `mode:
 * 'chat'` -- which still arrives, so both are read -- and the recorded activity kind
 * then said the participant played a game.
 */
export interface ChatDelivery {
  /** A workspace is a conversation with a shared document beside it. */
  kind: 'chat' | 'workspace';
  activity_key: string;
  occurrence_key?: string;
  /** What the screen calls a speaker, to the name of a declared picture. */
  icons?: Record<string, string>;
}

/** The shared document of a workspace, while it is on the screen. */
export interface WorkspaceScreen {
  /** Where the conversation is drawn. */
  talk: HTMLElement;
  /**
   * Show a version of the document. `base` is the text that a partner made the
   * change from: when the participant typed after that text, their typing stays.
   */
  show(text: string, base: string | undefined, byPartner: boolean): void;
}

/**
 * Draw a workspace: one shared document, and room for the conversation beside
 * it. A change by the participant is sent after they stop typing for a short time.
 */
export function renderWorkspace(
  app: HTMLElement,
  onEdit: (text: string) => void,
): WorkspaceScreen {
  app.innerHTML = '';
  const frame = document.createElement('div');
  frame.className = 'workspace';
  const side = document.createElement('section');
  side.className = 'workdoc';
  const name = document.createElement('label');
  name.className = 'workdoc__name';
  name.htmlFor = 'workspace-document';
  name.textContent = 'The shared document';
  const box = document.createElement('textarea');
  box.id = 'workspace-document';
  box.dataset['testid'] = 'workspace-document';
  box.spellcheck = false;
  const state = document.createElement('p');
  state.className = 'hint';
  state.dataset['testid'] = 'workspace-state';
  state.setAttribute('role', 'status');
  state.textContent = 'You and your partner can both change this document.';
  side.append(name, box, state);
  const talk = document.createElement('div');
  talk.className = 'worktalk';
  frame.append(side, talk);
  app.appendChild(frame);

  let timer: ReturnType<typeof setTimeout> | undefined;
  let sent = '';
  box.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (box.value === sent) {
        return;
      }
      sent = box.value;
      onEdit(sent);
    }, 1500);
  });
  return {
    talk,
    show(text, base, byPartner) {
      if (base !== undefined && box.value !== base) {
        return;
      }
      box.value = text;
      sent = text;
      if (byPartner) {
        state.textContent = 'Your partner changed the document.';
      }
    },
  };
}

/**
 * A comparison activity: one question about runs the participant already made.
 *
 * The delivery carries the question alone. The options are this participant's own
 * recorded runs, so the mount that owns the socket sends them once it has resolved
 * and blinded them (`ComparisonOptions`).
 */
export interface ComparisonDelivery {
  kind: 'comparison';
  activity_key: string;
  ask: string;
}

/** One blinded option: an opaque handle and what the run recorded. */
export interface ComparisonOption {
  handle: string;
  /** A run: which round of this visit it was, and what the round recorded. */
  played?: number;
  summary?: { frames: number; reward: number };
  /** A model output: the text the generation produced, and nothing else. */
  text?: string;
}

/** The options frame the comparison mount sends, in the order it committed to. */
export interface ComparisonOptions {
  ask: string;
  options: ComparisonOption[];
}

/** A background announcement to preload the browser runtime during the forms. */
export interface PreloadDelivery {
  kind: 'preload';
  manifest: BrowserManifest | MeshManifest;
}

/** The final activity: the completion code and the optional return link. */
export interface CompleteDelivery {
  kind: 'complete';
  completion_code?: string;
  return_url?: string;
}

/** Any activity the flow delivers. */
export type Delivery =
  | PreloadDelivery
  | FormDelivery
  | ContentDelivery
  | GameDelivery
  | ChatDelivery
  | ComparisonDelivery
  | CompleteDelivery;

/** The collected form answers, keyed by field. */
export type Answers = { [field: string]: string | number };

function addRadio(
  parent: HTMLElement,
  name: string,
  value: string,
  required?: boolean,
): void {
  // The label wraps the input, so clicking the text selects the option and a
  // screen reader reads the option's own name with it.
  const wrap = document.createElement('label');
  const input = document.createElement('input');
  input.type = 'radio';
  input.name = name;
  input.value = value;
  if (required) input.required = true;
  wrap.appendChild(input);
  wrap.append(' ' + value);
  parent.appendChild(wrap);
}

/**
 * One cell of a scale.
 *
 * The whole cell is the hit area, and nothing is chosen at the start: a control
 * that starts in the middle sends the middle when nobody touches it, so the
 * study would record an answer that was never given.
 */
function addCell(
  parent: HTMLElement,
  name: string,
  value: string,
  required?: boolean,
): void {
  const wrap = document.createElement('label');
  const input = document.createElement('input');
  input.type = 'radio';
  input.name = name;
  input.value = value;
  if (required) input.required = true;
  wrap.appendChild(input);
  wrap.append(value);
  parent.appendChild(wrap);
}

/** A question that must be answered says so where it is asked. */
function needMark(text: string): HTMLElement {
  const mark = document.createElement('span');
  mark.className = 'field__need';
  mark.textContent = text;
  return mark;
}

/** Render a form and submit the collected answers through `onAdvance`. */
export function renderForm(
  app: HTMLElement,
  delivery: FormDelivery,
  onAdvance: (answers: JsonValue) => void,
): void {
  const spec = delivery.form;
  app.innerHTML = '';
  const sheet = document.createElement('div');
  sheet.className = 'sheet';
  const panel = document.createElement('section');
  panel.className = 'panel';
  const head = document.createElement('div');
  head.className = 'panel__head';
  const key = document.createElement('div');
  key.className = 'key';
  key.textContent = 'A few questions';
  head.appendChild(key);
  const heading = document.createElement('h2');
  heading.className = 'panel__ask';
  heading.textContent = spec.form_key;
  head.appendChild(heading);
  panel.appendChild(head);
  const form = document.createElement('form');
  panel.appendChild(form);
  sheet.appendChild(panel);

  for (const field of spec.fields) {
    // A choice or a scale is a group of radios, so it is a fieldset with a
    // legend: that is what tells a screen reader which question the options
    // belong to. A free-text field is one control, so its label is tied by id.
    if (field.kind === 'choice' || field.kind === 'likert') {
      const group = document.createElement('fieldset');
      group.className = 'field';
      const legend = document.createElement('legend');
      legend.className = 'field__label';
      legend.textContent = field.label;
      if (field.required) legend.appendChild(needMark('Needed'));
      group.appendChild(legend);
      if (field.kind === 'likert') {
        const cells = document.createElement('div');
        cells.className = 'cells';
        for (let n = 1; n <= (field.scale ?? 0); n++) {
          addCell(cells, field.field_key, String(n), field.required);
        }
        group.appendChild(cells);
      } else {
        const choices = document.createElement('div');
        choices.className = 'choices';
        for (const option of field.options ?? []) {
          addRadio(choices, field.field_key, option, field.required);
        }
        group.appendChild(choices);
      }
      form.appendChild(group);
    } else {
      const id = `field-${field.field_key}`;
      const wrap = document.createElement('div');
      wrap.className = 'field';
      const label = document.createElement('label');
      label.className = 'field__label';
      label.textContent = field.label;
      label.htmlFor = id;
      if (field.required) label.appendChild(needMark('Needed'));
      wrap.appendChild(label);
      const input = document.createElement('input');
      input.type = 'text';
      input.name = field.field_key;
      input.id = id;
      if (field.required) input.required = true;
      wrap.appendChild(input);
      form.appendChild(wrap);
    }
  }

  const foot = document.createElement('div');
  foot.className = 'panel__foot';
  const submit = document.createElement('button');
  submit.type = 'submit';
  submit.className = 'btn btn--primary';
  submit.textContent = 'Continue';
  foot.appendChild(submit);
  form.appendChild(foot);

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const answers: Answers = {};
    for (const field of spec.fields) {
      const value = new FormData(form).get(field.field_key);
      if (value === null || value === '' || typeof value !== 'string') {
        continue;
      }
      answers[field.field_key] = field.kind === 'likert' ? Number(value) : value;
    }
    onAdvance(answers);
  });
  app.appendChild(sheet);
}

/** Render a content page with a Continue button that advances the flow. */
export function renderContent(
  app: HTMLElement,
  delivery: ContentDelivery,
  onAdvance: (answers: JsonValue) => void,
  assets: PictureAddresses | null = null,
): void {
  app.innerHTML = '';
  const sheet = document.createElement('div');
  sheet.className = 'sheet';
  const page = document.createElement('div');
  page.dataset['testid'] = 'content-page';
  page.className = 'prose';
  // The page is not a landmark, so name the region and let a keyboard reach it:
  // long instructions must be scrollable without a mouse.
  page.tabIndex = 0;
  page.setAttribute('role', 'region');
  page.setAttribute('aria-label', 'Study instructions');
  renderMarkdown(page, delivery.content.body.text ?? '', assets);
  sheet.appendChild(page);
  const actions = document.createElement('div');
  actions.className = 'actions';
  const next = document.createElement('button');
  next.type = 'button';
  next.className = 'btn btn--primary';
  next.textContent = 'Continue';
  next.addEventListener('click', () => onAdvance({}));
  actions.appendChild(next);
  sheet.appendChild(actions);
  app.appendChild(sheet);
}

/** One between-rounds screen, as the mount describes it. */
export interface IntervalFrame {
  type: 'interval';
  markdown?: string;
  round: number;
  of: number;
}

/**
 * Render the screen between rounds of one game activity.
 *
 * It is participant-paced: the server holds the next round until `onContinue`
 * says to go on, because a rest that ends while someone is still reading is not
 * a rest. The Continue button takes focus, so a keyboard reaches it with no Tab.
 */
export function renderInterval(
  app: HTMLElement,
  frame: IntervalFrame,
  onContinue: () => void,
  assets: PictureAddresses | null = null,
): void {
  clearKeepingHead(app);
  // The rest owns everything it puts on the screen, in one element, so it can be
  // told apart from a content page whether or not the study wrote anything to
  // read. It is drawn inside the game's own host, which the next round clears.
  const rest = document.createElement('div');
  rest.dataset['testid'] = 'between-rounds';
  app.appendChild(rest);
  const heading = document.createElement('h2');
  heading.textContent = 'Round ' + frame.round + ' of ' + frame.of;
  rest.appendChild(heading);
  if (frame.markdown) {
    const body = document.createElement('div');
    body.className = 'prose';
    body.tabIndex = 0;
    body.setAttribute('role', 'region');
    body.setAttribute('aria-label', 'Between rounds');
    renderMarkdown(body, frame.markdown, assets);
    rest.appendChild(body);
  }
  const next = document.createElement('button');
  next.textContent = 'Continue';
  next.addEventListener('click', () => onContinue());
  rest.appendChild(next);
  next.focus();
}

/** The two panes of a composed activity, and where the keyboard is. */
export interface Panes {
  /** The grid the two panes are laid out in. */
  frame: HTMLElement;
  /** The pane the game draws into. */
  game: HTMLElement;
  /** The pane the conversation is mounted in. */
  chat: HTMLElement;
  /** Whether the two panes are side by side, or the conversation is below. */
  beside: boolean;
  /** Say which pane owns the keyboard, and let go of any key the game held. */
  showFocus(): void;
  /** Move the keyboard on one stop, or back one when `back` is set. */
  cycle(back: boolean): void;
  /** Give the keyboard back to the game. */
  toGame(): void;
  /** Take the canvas as the game pane's focus stop, once it is mounted. */
  useCanvas(canvas: HTMLElement): void;
  /** Say that the game's pane shows the lobby, or the game again. */
  inLobby(on: boolean): void;
}

/**
 * Mount the two panes of an activity that is a game and a conversation at once.
 *
 * Each pane is repainted on its own, which is what lets the conversation stay
 * usable while the game pane shows the screen between rounds: the room belongs to
 * the activity, and a rest from the game is not a rest from the person you are
 * playing with.
 *
 * The keyboard belongs to whichever pane has focus, because the arrow keys both
 * steer and move a caret. Tab **cycles** the stops -- canvas, message box, channel
 * tabs -- rather than toggling between two, because a two-way toggle would leave
 * the channel tabs unreachable, and a private channel that needs a mouse is not
 * usable by keyboard. Escape is the fast way back to the game.
 */
/**
 * A pane's head: what it is, and whether the keys are going to it.
 *
 * The badge is the answer beside the thing it is about, so a participant who
 * presses a key and sees nothing move does not have to look elsewhere.
 */
function paneHead(name: string, on: string, off: string): HTMLElement {
  const head = document.createElement('div');
  head.className = 'pane__head';
  const label = document.createElement('span');
  label.className = 'pane__name';
  label.textContent = name;
  const badge = document.createElement('span');
  badge.className = 'pane__badge';
  badge.dataset['on'] = on;
  badge.dataset['off'] = off;
  badge.textContent = off;
  head.appendChild(label);
  head.appendChild(badge);
  return head;
}

/**
 * One turn of a conversation: a name with a mark, and a bubble under it.
 *
 * The two parties are on opposite sides, which is what makes a conversation
 * readable without reading it. The screen never says whether the other party is
 * a person or a model, so the mark carries no meaning beyond "not you".
 */
export function renderTurn(
  author: string,
  name: string,
  iconSrc: string | null = null,
): HTMLElement {
  const one = document.createElement('div');
  one.className = author === 'you' ? 'turn turn--you' : 'turn turn--them';
  one.dataset['author'] = author;
  one.dataset['name'] = name;
  const who = document.createElement('div');
  who.className = 'turn__who';
  // A speaker the study gave a picture gets it beside the name. The address
  // comes from the same table the drawing reads, never from the study's words.
  if (iconSrc !== null) {
    const icon = document.createElement('img');
    icon.className = 'turn__icon';
    icon.src = iconSrc;
    icon.alt = '';
    icon.draggable = false;
    who.appendChild(icon);
  }
  const mark = document.createElement('span');
  mark.className = 'turn__mark';
  who.appendChild(mark);
  who.append(name);
  const bubble = document.createElement('div');
  bubble.className = 'bubble';
  one.appendChild(who);
  one.appendChild(bubble);
  return one;
}

/**
 * Empty one host, and keep the pane head if it has one.
 *
 * A pane's head says what the pane is and where the keys are going. It belongs to
 * the pane and not to the activity inside it, so it survives the activity being
 * drawn again -- the badge used to disappear the first time a canvas mounted.
 */
/**
 * Put a pane's body inside it and return the body.
 *
 * A pane is a frame: its head says what it is and whether the keyboard is going
 * to it, and everything else lives in one scrolling body under that head. The
 * stylesheet is written for this shape.
 */
export function paneBody(host: HTMLElement): HTMLElement {
  const body = document.createElement('div');
  body.className = 'pane__body';
  host.appendChild(body);
  return body;
}

export function clearKeepingHead(host: HTMLElement): HTMLElement {
  const head = host.querySelector(':scope > .pane__head');
  host.innerHTML = '';
  if (head !== null) {
    host.appendChild(head);
  }
  return host;
}

export function renderPanes(
  app: HTMLElement,
  placement: 'beside' | 'below' | 'drawer',
  onRelease: () => void,
  plays = true,
  writes = true,
  onPlay: () => void = () => undefined,
): Panes {
  app.innerHTML = '';
  const frame = document.createElement('div');
  frame.dataset['testid'] = 'composed';
  frame.dataset['placement'] = placement;
  frame.className = 'panes';
  const beside = placement === 'beside' && window.innerWidth >= 760;
  if (!beside) {
    frame.style.gridTemplateColumns = 'minmax(0, 1fr)';
  }

  const game = document.createElement('section');
  game.dataset['testid'] = 'game-pane';
  game.dataset['pane'] = 'game';
  game.className = 'pane';
  game.setAttribute('aria-label', 'The game');
  const chat = document.createElement('section');
  chat.dataset['testid'] = 'chat-pane';
  chat.dataset['pane'] = 'chat';
  chat.className = 'pane';
  chat.setAttribute('aria-label', 'The conversation');
  frame.appendChild(game);
  frame.appendChild(chat);

  // Which pane has the keyboard, said out loud. A participant whose arrow keys
  // stopped working needs to be able to see why, not guess. It is a badge in
  // each pane's head as well, so the answer is beside the thing it is about.
  const where = document.createElement('p');
  where.dataset['testid'] = 'focus-hint';
  where.setAttribute('role', 'status');
  where.setAttribute('aria-live', 'polite');
  where.className = 'hint';
  app.appendChild(frame);
  app.appendChild(where);

  // A participant with no seat is told so: a badge that says "Your keys play"
  // over a game they cannot touch is a lie beside the thing it is about.
  const [held, idle] = plays
    ? ['Your keys play', 'The game is paused']
    : ['You are watching', 'You are watching'];
  game.appendChild(paneHead('The game', held, idle));
  // A watcher the study did not let write reads the conversation and is told
  // so: no badge that promises their keys write anywhere.
  chat.appendChild(
    writes
      ? paneHead('The conversation', 'Your keys write here', 'Not writing')
      : paneHead('The conversation', 'Reading only', 'Reading only'),
  );

  let lobby = false;
  let canvas: HTMLElement | null = null;
  const stops = (): HTMLElement[] => {
    const input = chat.querySelector('[name=message]');
    const tab = chat.querySelector('[role=tablist] button');
    return [canvas, input as HTMLElement | null, tab as HTMLElement | null].filter(
      (one): one is HTMLElement => one !== null,
    );
  };

  const panes: Panes = {
    frame,
    game,
    chat,
    beside,
    showFocus() {
      const inGame = game.contains(document.activeElement);
      const held = inGame ? game : chat;
      for (const pane of [game, chat]) {
        const mine = pane === held;
        pane.classList.toggle('pane--held', mine);
        const badge = pane.querySelector('.pane__badge');
        if (badge instanceof HTMLElement) {
          badge.textContent = mine
            ? (badge.dataset['on'] ?? '')
            : (badge.dataset['off'] ?? '');
        }
      }
      where.textContent = lobby ? '' : focusHint(inGame, plays, writes);
      if (!inGame) {
        onRelease();
      }
    },
    cycle(back) {
      const found = stops();
      if (found.length < 2) {
        return;
      }
      const at = found.indexOf(document.activeElement as HTMLElement);
      const step = back ? -1 : 1;
      const next = (at + step + found.length) % found.length;
      found[next]?.focus();
      if (found[next] === canvas) {
        onPlay();
      }
    },
    toGame() {
      canvas?.focus();
      onPlay();
    },
    inLobby(on) {
      lobby = on;
      frame.classList.toggle('panes--lobby', on);
      const name = game.querySelector('.pane__name');
      if (name !== null) {
        name.textContent = on ? 'The lobby' : 'The game';
      }
    },
    useCanvas(mounted) {
      canvas = mounted;
      mounted.focus();
    },
  };

  frame.addEventListener('focusin', () => panes.showFocus());
  frame.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      panes.toGame();
      return;
    }
    if (event.key !== 'Tab') {
      return;
    }
    // With one stop there is nothing to cycle, and Tab stays the browser's.
    if (stops().length < 2) {
      return;
    }
    event.preventDefault();
    panes.cycle(event.shiftKey);
  });
  return panes;
}

/** The line under the panes that says where the keyboard is. A watcher's keys
 * play nothing, so it does not tell them to play. */
function focusHint(inGame: boolean, plays: boolean, writes = true): string {
  if (inGame) {
    if (!plays && !writes) {
      return 'You are watching the game and reading the conversation.';
    }
    return plays
      ? 'The game has the keyboard. Press Tab to write a message.'
      : 'You are watching the game. Press Tab to write a message.';
  }
  return plays
    ? 'The conversation has the keyboard. Press Tab or Escape to play.'
    : 'The conversation has the keyboard. Press Tab or Escape to go back to the game.';
}

/** What the lobby screen offers its driver. */
export interface LobbyScreen {
  /** Draw the lobby as the server says it is now. */
  show(frame: LobbyFrame): void;
}

/** One person of the lobby in a list. The name is text, never markup. */
function lobbyPerson(one: LobbyPerson): HTMLElement {
  const row = document.createElement('li');
  row.className = one.you ? 'lobby__person lobby__person--you' : 'lobby__person';
  const name = document.createElement('span');
  name.className = 'lobby__name';
  name.textContent = one.name || 'New player';
  row.appendChild(name);
  if (one.you) {
    const you = document.createElement('span');
    you.className = 'lobby__you';
    you.textContent = 'you';
    row.appendChild(you);
  }
  if (one.ready) {
    const ready = document.createElement('span');
    ready.className = 'lobby__ready';
    ready.textContent = '✓ Ready';
    row.appendChild(ready);
  }
  return row;
}

/**
 * The lobby before a match: a nickname, the teams with who is in each, and "Ready".
 *
 * The server decides everything. The screen asks for a change and draws what comes
 * back, so two people who press at the same time see the same result.
 */
export function renderLobby(
  app: HTMLElement,
  ask: (change: LobbyChange) => void,
): LobbyScreen {
  const lobby = document.createElement('div');
  lobby.className = 'lobby';
  lobby.dataset['testid'] = 'lobby';

  const form = document.createElement('form');
  form.className = 'lobby__who';
  const label = document.createElement('label');
  label.className = 'key';
  label.htmlFor = 'lobby-nickname';
  label.textContent = 'Your nickname';
  const input = document.createElement('input');
  input.id = 'lobby-nickname';
  input.name = 'nickname';
  input.className = 'input';
  input.maxLength = 20;
  input.autocomplete = 'off';
  const save = plainButton('Save', 'btn--small');
  save.type = 'submit';
  const line = document.createElement('div');
  line.className = 'lobby__line';
  line.append(input, save);
  form.append(label, line);
  const problem = document.createElement('p');
  problem.className = 'lobby__problem';
  problem.setAttribute('role', 'alert');
  const teams = document.createElement('div');
  teams.className = 'lobby__teams';
  const others = document.createElement('div');
  const foot = document.createElement('div');
  foot.className = 'lobby__foot';
  const ready = plainButton('Ready', 'btn--primary');
  const count = document.createElement('p');
  count.className = 'hint';
  count.setAttribute('role', 'status');
  foot.append(ready, count);
  lobby.append(form, problem, teams, others, foot);
  app.appendChild(lobby);

  let me: LobbyFrame['me'] = { name: '', team: null, ready: false };
  // "Save" is for a name that is not the saved one.
  const typed = (): void => {
    const now = input.value.trim();
    save.disabled = me.ready || now === '' || now === me.name;
  };
  input.addEventListener('input', typed);
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    if (!save.disabled) {
      ask({ name: input.value });
    }
  });
  ready.addEventListener('click', () => ask({ ready: !me.ready }));

  const cards = new Map<
    string,
    { list: HTMLElement; count: HTMLElement; button: HTMLButtonElement }
  >();
  const card = (team: string): { list: HTMLElement; count: HTMLElement; button: HTMLButtonElement } => {
    const held = cards.get(team);
    if (held !== undefined) {
      return held;
    }
    const box = document.createElement('section');
    box.className = 'lobby__team';
    box.dataset['team'] = team;
    box.setAttribute('aria-label', team);
    const head = document.createElement('div');
    head.className = 'lobby__head';
    const name = document.createElement('h2');
    name.textContent = team;
    const full = document.createElement('span');
    full.className = 'pane__badge';
    head.append(name, full);
    const list = document.createElement('ul');
    list.className = 'lobby__list';
    const button = plainButton('Join ' + team, 'btn--small btn--wide');
    button.addEventListener('click', () => ask({ team: me.team === team ? null : team }));
    box.append(head, list, button);
    teams.appendChild(box);
    const made = { list, count: full, button };
    cards.set(team, made);
    return made;
  };

  typed();
  input.focus();
  return {
    show(frame) {
      const renamed = frame.me.name !== me.name;
      me = frame.me;
      if (renamed) {
        input.value = me.name;
      }
      input.disabled = me.ready;
      typed();
      problem.textContent = frame.problem ?? '';
      for (const team of frame.teams) {
        const { list, count: full, button } = card(team.name);
        const mine = me.team === team.name;
        const free = team.seats - team.people.length;
        full.textContent = `${team.people.length} of ${team.seats}`;
        list.replaceChildren(...team.people.map(lobbyPerson));
        for (let at = 0; at < free; at++) {
          const empty = document.createElement('li');
          empty.className = 'lobby__person lobby__person--free';
          empty.textContent = 'Free';
          list.appendChild(empty);
        }
        button.textContent = mine
          ? 'Leave ' + team.name
          : free === 0
            ? team.name + ' is full'
            : 'Join ' + team.name;
        button.disabled = me.ready || me.name === '' || (!mine && free === 0);
      }
      others.replaceChildren();
      if (frame.no_team.length > 0) {
        const head = document.createElement('div');
        head.className = 'key';
        head.textContent = 'Choosing a team';
        const list = document.createElement('ul');
        list.className = 'lobby__list lobby__list--row';
        list.replaceChildren(...frame.no_team.map(lobbyPerson));
        others.append(head, list);
      }
      ready.textContent = me.ready ? 'Not ready' : 'Ready';
      ready.classList.toggle('btn--primary', !me.ready);
      ready.disabled = me.name === '' || me.team === null;
      const missing = frame.size - frame.here;
      count.textContent =
        me.name === ''
          ? 'Write a nickname. The other players see it.'
          : me.team === null
            ? 'Choose a team.'
            : !me.ready
              ? 'Press Ready when you want to play.'
              : missing > 0
                ? `Waiting for ${missing} more ${missing === 1 ? 'player' : 'players'}.`
                : 'Waiting until everyone is ready.';
    },
  };
}

/** What the mounted chat screen offers its driver. */
export interface ChatScreen {
  /**
   * Add one message to the transcript, from the participant or from a seat.
   *
   * ``called`` is what the **study** calls the author, and "Them" stands in when
   * it says nothing. It is what a room of more than two needs: every message that
   * is not the reader's own labelled the same word is a transcript that says who
   * spoke to nobody. It never says what a speaker *is* -- whether the other party
   * is a person or a model is the study's to disclose and the study's alone.
   */
  append(
    author: 'you' | 'them',
    text: string,
    channel?: string,
    called?: string,
  ): void;
  /** Name the channels this participant is in; two or more get a tab each. */
  channels(keys: string[], seat?: string): void;
  /** Show, or take away, the placeholder that stands where a reply will be. */
  waiting(on: boolean): void;
  /** Say that a reply is not coming, rather than leave the pane empty. */
  notice(text: string): void;
  /** Ask the participant to choose between the replies this turn wrote. */
  elicit(frame: ChatCandidatesFrame): void;
  /** Take the elicitation off the screen, once the judgement is recorded. */
  settled(): void;
  /** Stop the participant writing for now, and say why in the message box. */
  hold(on: boolean, why: string): void;
  /** Stop accepting messages, after the participant leaves the conversation. */
  close(): void;
}

/** One axis answer on its way back: which reply it is about, and how much. */
export interface ChatAxisAnswer {
  axis: string;
  option?: string;
  value: number;
}

/** What the chat screen does when the participant acts. */
export interface ChatHandlers {
  onSend(text: string, channel?: string): void;
  onEnd(): void;
  /** The participant chose a reply. The thread goes on from the one they chose. */
  onChoose?(
    handle: string,
    verdict: 'choice' | 'tie' | 'both-bad',
    ratings: ChatAxisAnswer[],
    responseTimeMs: number,
  ): void;
  /** The participant passed. No preference is recorded and the thread goes on. */
  onSkip?(): void;
}

/** What one drawn axis holds: one row of cells, or one row for each reply. */
interface AxisControl {
  scope: 'pair' | 'each';
  input: HTMLElement | null;
  each: Map<string, HTMLElement>;
}

/** A small heading over one part of a panel, with its step number. */
function sectionKey(text: string, step?: number): HTMLElement {
  const key = document.createElement('div');
  key.className = step ? 'key key--step' : 'key';
  if (step) {
    const n = document.createElement('span');
    n.className = 'key__n';
    n.textContent = String(step);
    key.appendChild(n);
  }
  key.append(text);
  return key;
}

function plainButton(label: string, kind: string): HTMLButtonElement {
  const one = document.createElement('button');
  one.type = 'button';
  one.className = 'btn ' + kind;
  one.textContent = label;
  return one;
}

/**
 * Draw one axis: a comparison between the two replies, or one scale for each
 * reply. The answer names a reply and never a side of the screen.
 *
 * It is a row of cells with nothing chosen, not a slider. A slider must start
 * somewhere, so a participant who never touches it sends the value it started
 * on, and the study records a judgement that nobody gave.
 */
function renderAxis(
  axis: ChatAxisFrame,
  order: string[],
  panel: HTMLElement,
  letters: string,
): AxisControl {
  const block = document.createElement('fieldset');
  block.className = 'axis';
  block.dataset['testid'] = 'chat-axis';
  block.dataset['axis'] = axis.key;
  const legend = document.createElement('legend');
  legend.className = 'axis__ask';
  legend.textContent = axis.ask;
  block.appendChild(legend);
  const each = new Map<string, HTMLElement>();

  // The screen says back what was answered, in words. A mark on a row of cells
  // is never the only record of what somebody meant.
  const readoutFor = (): HTMLElement => {
    const one = document.createElement('div');
    one.className = 'readout';
    one.setAttribute('role', 'status');
    return one;
  };
  const cellRow = (
    name: string,
    values: [number, boolean][],
    say: (value: number) => string,
    readout: HTMLElement,
    numbered: boolean,
  ): HTMLElement => {
    const cells = document.createElement('div');
    cells.className = 'cells';
    for (const [value, middle] of values) {
      const wrap = document.createElement('label');
      if (middle) {
        wrap.dataset['middle'] = '';
        wrap.append('=');
      }
      const one = document.createElement('input');
      one.type = 'radio';
      one.name = name;
      one.value = String(value);
      one.dataset['axis'] = axis.key;
      one.setAttribute('aria-label', say(value));
      one.addEventListener('change', () => {
        readout.textContent = 'You said: ' + say(value);
        readout.classList.add('readout--set');
      });
      wrap.appendChild(one);
      if (numbered) {
        // The cells carry their number, because an absolute scale is a number.
        wrap.append(String(value));
      }
      cells.appendChild(wrap);
    }
    return cells;
  };

  if (axis.scope === 'each') {
    const grid = document.createElement('div');
    grid.className = 'each';
    order.forEach((handle, at) => {
      const letter = letters[at] ?? String(at + 1);
      const one = document.createElement('fieldset');
      one.className = 'axis';
      one.style.margin = '0';
      const head = document.createElement('legend');
      head.className = 'each__head';
      const badge = document.createElement('span');
      badge.className = 'badge';
      badge.textContent = letter;
      head.appendChild(badge);
      const name = document.createElement('span');
      name.className = 'each__name';
      name.textContent = 'Reply ' + letter;
      head.appendChild(name);
      one.appendChild(head);
      const values: [number, boolean][] = [];
      for (let n = 1; n <= axis.points; n++) values.push([n, false]);
      const readout = readoutFor();
      const row = cellRow(
        'axis-' + axis.key + '-' + handle,
        values,
        (n) => 'Reply ' + letter + ' is ' + n + ' of ' + axis.points,
        readout,
        true,
      );
      one.appendChild(row);
      const ends = document.createElement('div');
      ends.className = 'ends';
      for (const word of [axis.low ?? 'Not at all', axis.high ?? 'Exactly']) {
        const end = document.createElement('span');
        end.textContent = word;
        ends.appendChild(end);
      }
      one.appendChild(ends);
      one.appendChild(readout);
      grid.appendChild(one);
      each.set(handle, row);
    });
    block.appendChild(grid);
    panel.appendChild(block);
    return { input: null, scope: 'each', each };
  }

  // The two ends of a comparison carry the same badges as the two replies, so
  // which end is which is read and not remembered.
  const scaleEnd = (letter: string): HTMLElement => {
    const end = document.createElement('span');
    end.className = 'scale__end';
    const badge = document.createElement('span');
    badge.className = 'badge';
    badge.textContent = letter;
    end.appendChild(badge);
    end.append('more');
    return end;
  };
  const first = letters[0] ?? 'A';
  const second = letters[1] ?? 'B';
  const values: [number, boolean][] = [];
  for (let n = -axis.points; n <= axis.points; n++) values.push([n, n === 0]);
  const readout = readoutFor();
  const scale = document.createElement('div');
  scale.className = 'scale';
  scale.appendChild(scaleEnd(first));
  const row = cellRow(
    'axis-' + axis.key,
    values,
    (n) =>
      n === 0
        ? 'they are the same'
        : 'Reply ' + (n < 0 ? first : second) + ' is ' + Math.abs(n) + ' of ' +
          axis.points + ' more',
    readout,
    false,
  );
  scale.appendChild(row);
  scale.appendChild(scaleEnd(second));
  block.appendChild(scale);
  block.appendChild(readout);
  panel.appendChild(block);
  return { input: row, scope: 'pair', each };
}

/**
 * Render the conversation screen: a transcript, a message box, and a way out.
 *
 * The participant's own message is added here when they send it, because the
 * mount does not echo it: it records the message and answers with the reply. The
 * two authors are labelled "You" and "Them" -- the screen never says whether the
 * other party is a person or a model, because only the study knows, and only the
 * study may say.
 */
export function renderChat(
  app: HTMLElement,
  handlers: ChatHandlers,
  composed = false,
  writes = true,
  icons: Record<string, string> = {},
  iconUrl: (name: string) => string | null = () => null,
): ChatScreen {
  // A pane's head belongs to the pane and not to the activity inside it, so it
  // survives the activity being drawn again.
  const keepHead = app.querySelector(':scope > .pane__head');
  app.innerHTML = '';
  // What this participant's own seat is called, so their own lines -- labelled
  // "You" -- carry the picture the study gave that seat.
  let seatKey: string | null = null;
  if (keepHead !== null) {
    app.appendChild(keepHead);
  }

  // A standalone conversation owns the screen, so it scrolls the thread and
  // docks what the participant writes at the foot. Inside a pane the pane is
  // already the frame, so the same parts sit in it without a second one.
  const scroll = document.createElement('div');
  scroll.className = composed ? 'pane__body' : 'scroll';
  const thread = document.createElement('div');
  thread.className = composed ? '' : 'thread';
  const scrollDown = (): void => {
    scroll.scrollTop = scroll.scrollHeight;
  };

  const tabs = document.createElement('div');
  tabs.setAttribute('role', 'tablist');
  tabs.dataset['testid'] = 'chat-channels';
  tabs.className = 'channels';
  tabs.hidden = true;
  thread.appendChild(tabs);

  const transcript = document.createElement('div');
  transcript.setAttribute('role', 'log');
  transcript.setAttribute('aria-label', 'Conversation');
  transcript.dataset['testid'] = 'chat-transcript';
  // The transcript keeps a size before anything is said. A pane that collapses
  // to nothing reads as broken rather than empty.
  transcript.className = 'log';
  thread.appendChild(transcript);
  scroll.appendChild(thread);
  app.appendChild(scroll);

  const dock = document.createElement('div');
  dock.className = composed ? 'pane__foot' : 'dock';
  const form = document.createElement('form');
  form.className = 'composer';
  // The box grows to what is written and stops. A held size tells a participant
  // to write one line; an unbounded one pushes the conversation off the screen.
  const input = document.createElement('textarea');
  input.name = 'message';
  input.rows = 1;
  input.autocomplete = 'off';
  input.placeholder = 'Write a message';
  input.setAttribute('aria-label', 'Your message');
  const send = document.createElement('button');
  send.type = 'submit';
  send.className = 'send';
  send.disabled = true;
  send.setAttribute('aria-label', 'Send');
  send.innerHTML =
    '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">' +
    '<path d="M8 13V3.5M8 3.5 3.8 7.7M8 3.5l4.2 4.2" stroke="currentColor" ' +
    'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  form.appendChild(input);
  form.appendChild(send);
  dock.appendChild(form);

  const grow = (): void => {
    input.style.height = 'auto';
    input.style.height = String(Math.min(input.scrollHeight, 160)) + 'px';
    send.disabled = input.value.trim() === '';
  };
  input.addEventListener('input', grow);
  // Return sends and shift with return breaks the line, which is what a person
  // who has used any other message box expects.
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      form.requestSubmit();
    }
  });

  // Only a standalone conversation is ended by the participant. A composed
  // activity ends when its rounds end, so leaving the conversation early would
  // leave them playing a game they can no longer talk about.
  const leave = document.createElement('button');
  leave.type = 'button';
  leave.className = 'btn btn--quiet btn--small';
  leave.textContent = 'End the conversation';
  if (!composed) {
    const hint = document.createElement('p');
    hint.className = 'hint';
    hint.textContent = 'Return sends. Shift and return make a new line.';
    dock.appendChild(hint);
    const foot = document.createElement('div');
    foot.className = 'hint';
    foot.appendChild(leave);
    dock.appendChild(foot);
  }
  // A watcher the study did not let write gets no message box at all. The
  // server refuses such a frame anyway; the box would be a promise it breaks.
  if (writes) {
    app.appendChild(dock);
  }
  grow();

  // One channel is shown at a time. A message that belongs to another channel is
  // held rather than dropped, so moving to it shows what was said there.
  const lines = new Map<string, HTMLElement[]>();
  let current: string | null = null;
  // The placeholder that stands where a reply is going to be, or null when the
  // conversation is not waiting for one.
  let pending: HTMLElement | null = null;

  const show = (channel: string): void => {
    current = channel;
    transcript.innerHTML = '';
    for (const line of lines.get(channel) ?? []) {
      transcript.appendChild(line);
    }
    scrollDown();
    for (const tab of Array.from(tabs.children)) {
      tab.setAttribute(
        'aria-selected',
        String((tab as HTMLElement).dataset['channel'] === channel),
      );
    }
  };

  // The open elicitation's panel and its controls, or null when the turn is not
  // asking. Only blinded handles are held: which model wrote which reply is what
  // the screen must not be able to say.
  let asking: {
    panel: HTMLElement;
    order: string[];
    axes: Map<string, AxisControl>;
    shown: number;
  } | null = null;

  // An axis that nobody answered sends nothing. The scales start with no mark,
  // so a value here means that somebody put it there.
  const answers = (): ChatAxisAnswer[] => {
    const written: ChatAxisAnswer[] = [];
    if (asking === null) {
      return written;
    }
    const marked = (cells: HTMLElement | null): number | null => {
      const picked = cells?.querySelector<HTMLInputElement>('input:checked');
      return picked ? Number(picked.value) : null;
    };
    for (const [key, control] of asking.axes) {
      if (control.scope === 'each') {
        for (const [option, cells] of control.each) {
          const value = marked(cells);
          if (value !== null) {
            written.push({ axis: key, option, value });
          }
        }
        continue;
      }
      const value = marked(control.input);
      if (value === null) {
        continue;
      }
      const side = value < 0 ? asking.order[0] : asking.order[1];
      if (value === 0 || side === undefined) {
        // The midpoint favours neither reply, and it names none.
        written.push({ axis: key, value: 0 });
      } else {
        written.push({ axis: key, option: side, value: Math.abs(value) });
      }
    }
    return written;
  };

  // Stop the participant writing, and say why. The box stays on the screen: a
  // box that goes away leaves a hole where the thing they were about to use was.
  const hold = (on: boolean, why = ''): void => {
    input.disabled = on;
    send.disabled = on || input.value.trim() === '';
    input.placeholder = on ? why : 'Write a message';
  };

  const screen: ChatScreen = {
    hold,
    elicit(frame) {
      screen.settled();
      const letters = 'ABCDEFGH';
      const panel = document.createElement('section');
      panel.dataset['testid'] = 'chat-candidates';
      panel.className = 'panel';
      const head = document.createElement('div');
      head.className = 'panel__head';
      head.appendChild(sectionKey('A judgement'));
      const ask = document.createElement('h2');
      ask.className = 'panel__ask';
      ask.id = 'chat-candidates-ask';
      ask.textContent = frame.ask;
      head.appendChild(ask);
      const note = document.createElement('div');
      note.className = 'panel__note';
      note.textContent = 'The conversation goes on from the one you choose.';
      head.appendChild(note);
      panel.appendChild(head);

      // The work runs 1 read and pick, 2 compare, then send. A participant
      // must never have to work out what to do first.
      const readBlock = document.createElement('div');
      readBlock.className = 'block block--flush';
      const readHead = document.createElement('div');
      readHead.className = 'block__head';
      readHead.appendChild(sectionKey('Read both, and pick the one you want', 1));
      readBlock.appendChild(readHead);

      const list = document.createElement('div');
      list.dataset['testid'] = 'chat-candidate-options';
      list.className = 'pair';
      list.setAttribute('role', 'radiogroup');
      list.setAttribute('aria-labelledby', ask.id);
      const order: string[] = [];
      const answer = (
        handle: string,
        verdict: 'choice' | 'tie' | 'both-bad',
      ): void => {
        const elapsed = asking === null ? 0 : Date.now() - asking.shown;
        handlers.onChoose?.(handle, verdict, answers(), elapsed);
      };
      const go = plainButton('Pick a reply above', 'btn--primary');
      go.disabled = true;
      go.dataset['testid'] = 'chat-candidate-send';
      (frame.options ?? []).forEach((option, at) => {
        order.push(option.handle);
        const letter = letters[at] ?? String(at + 1);
        const cell = document.createElement('label');
        cell.className = 'option option--pick';
        cell.dataset['handle'] = option.handle;
        const pick = document.createElement('input');
        pick.type = 'radio';
        pick.name = 'candidate-choice';
        pick.value = option.handle;
        cell.appendChild(pick);
        const top = document.createElement('div');
        top.className = 'option__head';
        const badge = document.createElement('span');
        badge.className = 'badge badge--lg';
        badge.textContent = letter;
        top.appendChild(badge);
        const name = document.createElement('span');
        name.className = 'option__name';
        name.textContent = 'Reply ' + letter;
        top.appendChild(name);
        cell.appendChild(top);
        const body = document.createElement('div');
        body.className = 'option__text';
        body.textContent = option.text;
        cell.appendChild(body);
        const choose = document.createElement('div');
        choose.className = 'option__pick';
        const dot = document.createElement('span');
        dot.className = 'option__dot';
        dot.setAttribute('aria-hidden', 'true');
        dot.textContent = '✓';
        choose.appendChild(dot);
        const word = document.createElement('span');
        word.textContent = 'Choose this reply';
        choose.appendChild(word);
        cell.appendChild(choose);
        pick.addEventListener('change', () => {
          go.disabled = false;
          go.textContent = 'Go on with Reply ' + letter;
        });
        list.appendChild(cell);
      });
      readBlock.appendChild(list);
      panel.appendChild(readBlock);

      const axes = new Map<string, AxisControl>();
      if ((frame.axes ?? []).length > 0) {
        const axisBlock = document.createElement('div');
        axisBlock.className = 'block';
        const axisHead = document.createElement('div');
        axisHead.className = 'block__head';
        axisHead.appendChild(sectionKey('How do they compare?', 2));
        axisBlock.appendChild(axisHead);
        for (const axis of frame.axes) {
          axes.set(axis.key, renderAxis(axis, order, axisBlock, letters));
        }
        panel.appendChild(axisBlock);
      }

      const foot = document.createElement('div');
      foot.className = 'panel__foot';
      go.addEventListener('click', () => {
        const picked = list.querySelector<HTMLInputElement>('input:checked');
        if (picked) {
          answer(picked.value, 'choice');
        }
      });
      foot.appendChild(go);
      if (frame.ties) {
        // A tie still resolves to the reply the thread goes on with, and the one
        // they read first is the honest choice for it.
        for (const [verdict, label] of [
          ['tie', 'They are about the same'],
          ['both-bad', 'Both are bad'],
        ] as const) {
          const one = plainButton(label, 'btn--small');
          one.dataset['verdict'] = verdict;
          one.addEventListener('click', () => answer(order[0] ?? '', verdict));
          foot.appendChild(one);
        }
      }
      if (frame.skippable) {
        const skip = plainButton('Skip this one', 'btn--quiet btn--small');
        skip.dataset['testid'] = 'chat-candidate-skip';
        skip.style.marginLeft = 'auto';
        skip.addEventListener('click', () => {
          screen.settled();
          handlers.onSkip?.();
        });
        foot.appendChild(skip);
      }
      panel.appendChild(foot);
      // The judgement is a turn in the conversation, so it goes at the end of
      // the conversation, not under the message box.
      scroll.appendChild(panel);
      scrollDown();
      // The next thing the participant says follows from the reply they pick,
      // so nothing can be written until then.
      hold(true, 'Choose a reply above to go on');
      asking = { panel, order, axes, shown: Date.now() };
    },
    settled() {
      if (asking !== null) {
        asking.panel.remove();
        asking = null;
        hold(false);
      }
    },
    channels(keys, seat) {
      seatKey = seat ?? null;
      current = keys[0] ?? null;
      tabs.innerHTML = '';
      tabs.hidden = keys.length < 2;
      tabs.dataset['seat'] = seat ?? '';
      if (keys.length < 2) {
        return;
      }
      for (const key of keys) {
        const tab = document.createElement('button');
        tab.type = 'button';
        tab.setAttribute('role', 'tab');
        tab.dataset['channel'] = key;
        tab.textContent = key;
        tab.addEventListener('click', () => show(key));
        tabs.appendChild(tab);
      }
      if (current !== null) {
        show(current);
      }
    },
    // What the screen says between a message and its reply. A model on a local
    // runner takes seconds to answer, and a pane that shows nothing at all while
    // it thinks reads as a broken study rather than a slow one.
    waiting(on) {
      if (on) {
        if (pending !== null) {
          return;
        }
        // It is the same bubble the words will arrive in, so nothing on the
        // screen moves when they do.
        const picture = icons['Them'];
        pending = renderTurn('them', 'Them', picture ? iconUrl(picture) : null);
        pending.dataset['testid'] = 'chat-waiting';
        const dots = document.createElement('span');
        dots.className = 'dots';
        dots.setAttribute('role', 'status');
        dots.setAttribute('aria-label', 'Waiting for a reply');
        dots.innerHTML = '<span></span><span></span><span></span>';
        pending.querySelector('.bubble')?.appendChild(dots);
        transcript.appendChild(pending);
        scrollDown();
        return;
      }
      if (pending !== null) {
        pending.remove();
      }
      pending = null;
    },
    // A reply that is never coming. The mount says so rather than leaving the
    // participant to work it out from an empty pane. It is not a bubble,
    // because nobody said it.
    notice(text) {
      screen.waiting(false);
      const line = document.createElement('div');
      line.className = 'notice';
      line.dataset['testid'] = 'chat-notice';
      line.setAttribute('role', 'status');
      const mark = document.createElement('b');
      mark.setAttribute('aria-hidden', 'true');
      mark.textContent = '!';
      line.appendChild(mark);
      const words = document.createElement('span');
      words.textContent = text;
      line.appendChild(words);
      transcript.appendChild(line);
      scrollDown();
    },
    append(author, text, channel, called) {
      // The reply has arrived, so what stood in for it goes.
      if (author !== 'you') {
        screen.waiting(false);
      }
      const key = channel ?? current ?? '';
      const named = author === 'you' ? 'You' : called || 'Them';
      const picture = icons[author === 'you' ? (seatKey ?? '') : named];
      const line = renderTurn(author, named, picture ? iconUrl(picture) : null);
      line.dataset['channel'] = key;
      line.querySelector('.bubble')?.append(text);
      const held = lines.get(key) ?? [];
      held.push(line);
      lines.set(key, held);
      if (current === null || key === current) {
        transcript.appendChild(line);
        scrollDown();
      }
    },
    close() {
      screen.waiting(false);
      input.disabled = true;
      send.disabled = true;
      leave.disabled = true;
    },
  };

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (text === '') {
      return;
    }
    input.value = '';
    screen.append('you', text, current ?? undefined);
    // Only a conversation that is the whole activity is owed a reply, so only it
    // says one is coming. Beside a game the other party is a **player**: it
    // answers when it is free and it is allowed to say nothing at all, so a
    // "typing" bubble raised by every message is a promise nobody made -- and
    // one the participant then watches for the rest of the round.
    if (!composed) {
      screen.waiting(true);
    }
    handlers.onSend(text, current ?? undefined);
  });
  leave.addEventListener('click', () => {
    screen.close();
    handlers.onEnd();
  });
  return screen;
}

/** What the mounted comparison screen offers its driver. */
export interface ComparisonScreen {
  /** Draw the options the mount committed to, in the order it sent them. */
  present(options: ComparisonOptions): void;
  /** Let the participant answer again, after the server refused their answer. */
  reopen(): void;
  /** Stop accepting answers, once one is sent. */
  close(): void;
  /** Take the options off the screen, once the answer is recorded. */
  done(): void;
}

/**
 * Render the comparison screen: the question, then the options once they arrive.
 *
 * The screen shows what each run recorded and which round of this participant's
 * own visit it was. It never shows the author's label for an option, because that
 * label is the condition the study is measuring; the handle it sends back is
 * opaque and carries no position.
 */
export function renderComparison(
  app: HTMLElement,
  delivery: ComparisonDelivery,
  onChoose: (handle: string) => void,
): ComparisonScreen {
  app.innerHTML = '';
  const sheet = document.createElement('div');
  sheet.className = 'scroll';
  const panel = document.createElement('section');
  panel.className = 'panel';
  const head = document.createElement('div');
  head.className = 'panel__head';
  const key = document.createElement('div');
  key.className = 'key';
  key.textContent = 'A comparison';
  head.appendChild(key);
  const heading = document.createElement('h2');
  heading.className = 'panel__ask';
  heading.textContent = delivery.ask || 'Which was better?';
  head.appendChild(heading);
  panel.appendChild(head);
  const waiting = document.createElement('p');
  waiting.dataset['testid'] = 'comparison-waiting';
  waiting.className = 'block';
  waiting.textContent = 'Loading what you are being asked about...';
  panel.appendChild(waiting);
  sheet.appendChild(panel);
  app.appendChild(sheet);

  const list = document.createElement('div');
  list.dataset['testid'] = 'comparison-options';
  // The options are a group and the question is its name, so a screen reader
  // announces what is being asked before it reads the first option.
  heading.id = 'comparison-ask';
  list.className = 'pair';
  list.setAttribute('role', 'radiogroup');
  list.setAttribute('aria-labelledby', 'comparison-ask');

  const foot = document.createElement('div');
  foot.className = 'panel__foot';
  // One submit. The choice is made on the option, which is where the
  // participant is already looking; the button says which one it will send.
  const submit = document.createElement('button');
  submit.type = 'button';
  submit.className = 'btn btn--primary';
  submit.dataset['testid'] = 'comparison-submit';
  submit.textContent = 'Pick one above';
  submit.disabled = true;
  foot.appendChild(submit);

  const inputs = (): HTMLInputElement[] =>
    Array.from(list.querySelectorAll('input'));

  const LETTERS = 'ABCDEFGH';

  return {
    present(options) {
      heading.textContent = options.ask;
      waiting.remove();
      list.innerHTML = '';
      options.options.forEach((option, at) => {
        // The option cell is the control. Both cells are one grid with one
        // track rule, they stretch together, and both badges are the same ink,
        // so the layout carries no signal about which is which.
        const cell = document.createElement('label');
        cell.className = 'option option--pick';
        cell.dataset['handle'] = option.handle;
        const input = document.createElement('input');
        input.type = 'radio';
        input.name = 'comparison-choice';
        input.value = option.handle;
        cell.appendChild(input);

        const top = document.createElement('div');
        top.className = 'option__head';
        const badge = document.createElement('span');
        badge.className = 'badge badge--lg';
        badge.textContent = LETTERS[at] ?? String(at + 1);
        top.appendChild(badge);
        const name = document.createElement('span');
        name.className = 'option__name';
        const body = document.createElement('div');
        body.className = 'option__text';
        // An option shows what it recorded: a run shows how long it went and
        // what it earned, a model output shows the text it produced. Neither
        // says which condition it was, which is what the blinding is for.
        if (typeof option.text === 'string') {
          name.textContent = 'Option ' + String(badge.textContent);
          body.textContent = option.text;
        } else {
          const summary = option.summary ?? { frames: 0, reward: 0 };
          name.textContent = 'Round ' + String(option.played ?? 0);
          body.textContent =
            String(summary.frames) + ' frames, score ' + String(summary.reward);
        }
        top.appendChild(name);
        cell.appendChild(top);
        cell.appendChild(body);

        const pick = document.createElement('div');
        pick.className = 'option__pick';
        const dot = document.createElement('span');
        dot.className = 'option__dot';
        dot.setAttribute('aria-hidden', 'true');
        dot.textContent = '✓';
        pick.appendChild(dot);
        const word = document.createElement('span');
        word.textContent = 'Choose this one';
        pick.appendChild(word);
        cell.appendChild(pick);

        input.addEventListener('change', () => {
          submit.disabled = false;
          submit.textContent = 'Send: option ' + String(badge.textContent);
        });
        list.appendChild(cell);
      });
      panel.appendChild(list);
      panel.appendChild(foot);
      submit.addEventListener('click', () => {
        const picked = inputs().find((one) => one.checked);
        if (!picked) return;
        this.close();
        onChoose(picked.value);
      });
    },
    reopen() {
      for (const input of inputs()) {
        input.disabled = false;
      }
      submit.disabled = false;
    },
    close() {
      for (const input of inputs()) {
        input.disabled = true;
      }
      submit.disabled = true;
    },
    done() {
      list.remove();
    },
  };
}

/** Render the completion screen: the code and the optional return link. */
export function renderComplete(app: HTMLElement, delivery: CompleteDelivery): void {
  app.innerHTML = '';
  const done = document.createElement('div');
  done.className = 'sheet done';
  const heading = document.createElement('h1');
  heading.textContent = 'All done. Thank you.';
  done.appendChild(heading);
  if (delivery.completion_code) {
    // The code is what the participant is paid on, so it is the largest thing
    // on the screen and it selects in one press.
    const note = document.createElement('p');
    note.className = 'panel__note';
    note.textContent = 'Copy this code before you close the page.';
    done.appendChild(note);
    const line = document.createElement('p');
    const code = document.createElement('span');
    code.className = 'code';
    code.textContent = delivery.completion_code;
    line.appendChild(code);
    done.appendChild(line);
  }
  if (delivery.return_url) {
    const actions = document.createElement('div');
    actions.className = 'actions';
    actions.style.justifyContent = 'center';
    const link = document.createElement('a');
    link.className = 'btn btn--primary';
    link.href = delivery.return_url;
    link.textContent = 'Return to the study';
    actions.appendChild(link);
    done.appendChild(actions);
  }
  app.appendChild(done);
}
