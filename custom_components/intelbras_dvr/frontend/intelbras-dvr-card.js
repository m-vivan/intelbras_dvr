import { t, tn } from "./i18n.js";

const PLATFORM = "intelbras_dvr";
// iCSee cameras keep their recordings on their own card: one quality, handed over as they are.
// A Tapo camera does too, but any integration may show it live, so its card says `on_card: true`.
const CARD_PLATFORM = "icsee_ptz";
// How much video one request to the DVR covers, in seconds.
const WINDOW = 1800;
const RATES = [1, 2, 4, 8];
// Four conversions at 4x take the whole N100; at 2x they use about half of it.
const RATES_ALL = [1, 2];
// Nothing is converted for an iCSee camera, so the browser itself plays faster.
const RATES_OWN = [1, 2, 4];
// How often a list that failed is asked for again.
const RETRY_LIST = 30000;
// An iCSee camera refuses the first seconds of every file. The clock knows about them; the strip
// is drawn across them, so only a real gap in the footage shows as one.
const SEAM = 8;
const SMALL_WIDTH = 640;
const HD_WIDTH = 1920;
// A paused recording is dropped by the server after a while; past this it is asked for again.
const PAUSE_LIMIT = 240000;
const DAY = 86400;
const LIVE_CHECK = 700;
// A live picture with no frame by then counts as failed; a failed one is rebuilt after RETRY.
const STALL = 45000;
const RETRY = 30000;
const LOADING_LOGO = "/static/images/home-assistant-logo-loading.svg";
// HD is the DVR's main stream converted on the server; it gets this long for a first frame,
// and counts as dead once frozen this long.
const HD_START = 25000;
const HD_STALL = 12000;
// A recording still for this long waits, paused, until this many seconds are ready ahead: at 8x the DVR
// hands the recording over at about the speed it plays, and a player left alone freezes on its own.
const HOLD_AFTER = 2000;
const REFILL = 6;
const ZOOM_MAX = 4;
const ZOOM_TAP = 2.5;
// That logo held still and in red; the instance only serves the animated one.
const FAILED_LOGO = `<svg viewBox="0 0 120 120" aria-hidden="true">
  <g transform="matrix(1.5 0 0 1.5 -45 -14.45)">
    <path class="house" d="M73.5367 13.0937 106.463 46.0524v.0033C108.41 48.0043 110 51.848 110 54.6007v30.0292c0 2.7527-2.25 5.0049-5 5.0049l-70-.0034c-2.75 0-5-2.2522-5-5.0048V54.5974c0-2.7527 1.5933-6.5998 3.5367-8.545l32.93-32.9587c1.9433-1.9452 5.1266-1.9452 7.07 0Z"/>
    <path class="mark" d="m70 89.6348-20-20M70 89.6348v-52M90 58.1348l-20 20"/>
    <circle class="dot" r="7" cx="50" cy="69.6348"/>
    <circle class="dot" r="7" cx="90" cy="58.6348"/>
    <circle class="dot" r="7" cx="70" cy="37.6348"/>
  </g>
</svg>`;
// How much of the day fits across the timeline, and the gap between its labels.
const SPANS = [
  { seconds: 600, label: "10 min", step: 120 },
  { seconds: 3600, label: "1 h", step: 600 },
  { seconds: 21600, label: "6 h", step: 3600 },
  { seconds: 86400, label: "24 h", step: 14400 },
];

// A visit is played from a little before the DVR noticed it.
const PERSON_LEAD = 3;

const STYLE = `
  /* The picture area takes the theme's colors; only full screen stays black, like a player. */
  :host { display:block; --person:var(--warning-color, #ffa600); --screen:var(--secondary-background-color, #e5e5e5);
    --screen-text:var(--secondary-text-color); --screen-strong:var(--primary-text-color) }
  :host(.full), :host(:fullscreen) { --screen:#000; --screen-text:rgba(255,255,255,.78);
    --screen-strong:rgba(255,255,255,.9) }
  [hidden] { display:none !important }
  ha-card { overflow:hidden; display:flex; flex-direction:column; container-type:inline-size }
  :host(.full) { position:fixed; inset:0; z-index:9999; width:100%; height:100%; max-width:none;
    max-height:none; margin:0; border:0; overflow:hidden; box-sizing:border-box; background:#000;
    padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom)
      env(safe-area-inset-left) }
  :host(.full) ha-card, :host(:fullscreen) ha-card { height:100%; border-radius:0; border:0; background:#000 }
  .bar { display:flex; align-items:center; gap:4px; padding:6px 8px 6px 14px; min-height:44px }
  .bar .title { flex:1; min-width:0; font-size:16px; font-weight:500; white-space:nowrap;
    overflow:hidden; text-overflow:ellipsis; color:var(--primary-text-color) }
  :host(.full) .bar .title, :host(:fullscreen) .bar .title { color:#fff }
  button { all:unset; box-sizing:border-box; cursor:pointer; display:inline-flex; align-items:center;
    justify-content:center; gap:6px; -webkit-tap-highlight-color:transparent; --mdc-icon-size:20px }
  button:focus-visible { outline:2px solid var(--primary-color); outline-offset:1px }
  button:not([disabled]):active { opacity:.6 }
  button[disabled] { opacity:.35; cursor:default }
  .bar button { min-height:36px; padding:0 10px; border-radius:18px; font-size:13px;
    color:var(--secondary-text-color) }
  .bar button.on { color:var(--primary-color);
    background:color-mix(in srgb, var(--primary-color) 14%, transparent) }
  .bar button.icon { padding:0 8px }
  :host(.full) .bar button:not(.on), :host(:fullscreen) .bar button:not(.on) { color:#fff }
  /* hide_title with one camera: no bar, and full screen floats over the picture. */
  .bar.bare { position:absolute; right:8px; bottom:8px; z-index:2; min-height:0; padding:0 }
  .bar.bare button { background:rgba(0,0,0,.55); color:#fff }
  @container (max-width: 369px) { .bar button span { display:none } .bar button { padding:0 8px } }
  /* The pictures never get taller than the window: on a wide screen they stop growing. */
  .wrap { position:relative; background:var(--screen); flex:1; min-height:0; display:flex; flex-direction:column;
    justify-content:center }
  /* Fixed 3:2 cells and a plain max-width: Safari left black bands under the pictures. */
  .grid { display:grid; gap:3px; background:var(--screen); box-sizing:border-box; margin:0 auto; width:100%;
    max-width:calc(max(200px, 100vh - var(--chrome, 150px) - var(--below, 0px)) * var(--aspect, 1.5) * var(--ratio, 1)) }
  .cell { position:relative; background:var(--screen); overflow:hidden; min-width:0; aspect-ratio:var(--shape, 3/2) }
  .stream { position:relative; container-type:inline-size }
  .cell > .stream, .player.live > .stream { position:absolute; inset:0; display:flex;
    flex-direction:column; justify-content:center }
  .stream > * { display:block; --ha-card-border-radius:0; --ha-card-border-width:0;
    --ha-card-box-shadow:none; --ha-card-background:var(--screen) }
  .grid > [role=button] { cursor:pointer }
  /* HA's picture card cancels the touch, so on a phone a tap on it never reached the cell. */
  .grid > [role=button] .stream { pointer-events:none }
  .grid > [role=button]:focus-visible { outline:2px solid var(--primary-color); outline-offset:-2px }
  .grid .name { position:absolute; right:8px; bottom:8px; padding:2px 8px; border-radius:10px;
    background:rgba(0,0,0,.55); color:#fff; font-size:12px; pointer-events:none }
  :host(.full) .grid, :host(:fullscreen) .grid { align-content:center }
  :host(.full) .wrap, :host(:fullscreen) .wrap { container-type:size; overflow:hidden }
  :host(.full) .grid, :host(:fullscreen) .grid { max-width:calc(100cqh * var(--aspect, 1.5) * var(--ratio, 1)) }
  .empty { padding:24px 16px; color:var(--secondary-text-color); text-align:center }

  .body { display:flex; flex-direction:column; min-height:0; flex:1 }
  .rec { background:var(--card-background-color); color:var(--primary-text-color) }
  /* Recordings are 16:9; the live substream is 3:2 and gets side bars here. */
  .rec .grid { --chrome:445px; --aspect:1.7778 }
  .rec.single .grid { --chrome:485px }
  .bare .rec.single .grid { --chrome:437px }
  .rec .grid.live { --aspect:1.5 }
  /* Wide: the date and the transport share one row and the time sits on the timeline. */
  @container (min-width: 590px) {
    .rec { display:grid; grid-template-columns:auto auto auto minmax(0, 1fr);
      grid-template-rows:minmax(0, 1fr) auto auto auto;
      grid-template-areas:"top top top top" "chips chips chips chips" "line line line line" "nav before after ctl" }
    .rec > .wrap { grid-area:top; justify-self:stretch }
    .rec > .chips { grid-area:chips; padding-bottom:10px }
    .rec > .timeline { grid-area:line }
    .rec > .when { display:contents }
    .rec > .when > .round { grid-area:after; align-self:center; margin-bottom:4px }
    .rec > .when > .round:first-child { grid-area:before; margin-left:4px }
    .rec > .when > .now { grid-area:line; align-self:start; justify-self:center; position:relative; z-index:1;
      margin-top:3px; padding:0 10px; border-radius:10px; background:var(--secondary-background-color);
      pointer-events:none }
    .rec > .nav { grid-area:nav; padding:10px 4px 14px 12px }
    .rec > .nav .gap { flex:0 0 4px }
    .rec > .transport { grid-area:ctl }
    .rec .grid { --chrome:345px }
    .rec.single .grid { --chrome:390px }
    .bare .rec.single .grid { --chrome:332px }
  }
  .player { position:relative; background:var(--screen); aspect-ratio:var(--shape, 16/9); overflow:hidden; min-width:0 }
  .player > .video { position:absolute; inset:0; display:block; width:100%; height:100% }
  .rec .grid.live > .player { aspect-ratio:var(--shape, 3/2) }
  /* One picture fills the grid; the others keep playing under it, so going back costs nothing. */
  .grid.solo { grid-template-columns:minmax(0, 1fr) !important; --ratio:1 !important; position:relative }
  .grid.solo > :not([data-picked]) { position:absolute; inset:0; z-index:0 }
  .grid.solo > [data-picked] { z-index:1 }
  .hint { position:absolute; inset:0; display:flex; align-items:center; justify-content:center;
    padding:16px; text-align:center; color:var(--screen-text); font-size:14px }
  .player { container-type:inline-size }
  .hint.busy { flex-direction:column; gap:10px; background:var(--screen); font-size:13px;
    animation:busy-in .25s ease-out both }
  .hint.busy img { width:64px; height:64px }
  .hint.fail { flex-direction:column; gap:10px; background:var(--screen); font-size:13px; line-height:1.3;
    animation:busy-in .25s ease-out both }
  .hint.fail svg { width:60px; height:60px; overflow:visible }
  .hint.fail .house { fill:var(--error-color, #db4437) }
  .hint.fail .mark { fill:none; stroke:#f2f4f9; stroke-width:6; stroke-linecap:round }
  .hint.fail .dot { fill:#f2f4f9 }
  .hint.fail strong { margin-top:2px; font-weight:500; color:var(--screen-strong) }
  .hint.fail span { margin-top:-6px; font-size:12px; color:var(--screen-text) }
  /* Room for the camera name in the corner. */
  .cell .hint.fail, .player .hint.fail { padding-bottom:30px }
  @keyframes busy-in { from { opacity:0 } }
  @container (max-width: 260px) { .hint.busy img { width:44px; height:44px } .hint.busy span { display:none }
    .hint.fail { gap:6px; font-size:12px } .hint.fail span { margin-top:-4px }
    .hint.fail svg { width:40px; height:40px } }
  @container (max-width: 200px) { .hint.fail span { display:none } .hint.fail svg { width:34px; height:34px } }
  .badge { position:absolute; left:8px; top:8px; display:flex; align-items:center; gap:6px;
    padding:3px 9px; border-radius:10px; background:rgba(0,0,0,.55); color:#fff; font-size:12px;
    pointer-events:none }
  .badge::before { content:""; width:7px; height:7px; border-radius:50%; background:#ff4d4d }
  .quality { position:absolute; right:8px; bottom:8px; display:none; min-height:32px; padding:0 12px;
    border-radius:16px; background:rgba(0,0,0,.55); color:#fff; font-size:12px; font-weight:600;
    letter-spacing:.04em }
  .rec.single .player > .quality { display:inline-flex }
  .rec.single .player:has(.hint.busy) > .quality { display:none }
  /* A stalled recording keeps its last picture, dimmed, under the loader. */
  .hint.busy.over { background:color-mix(in srgb, var(--screen) 60%, transparent) }
  .quality.on { background:var(--primary-color); color:var(--text-primary-color) }
  .quality.busy { animation:hd-wait .8s ease-in-out infinite alternate }
  @keyframes hd-wait { to { opacity:.45 } }
  /* HD loads invisible over the SD picture, which keeps playing until HD has a frame. */
  .hd.waiting { opacity:0 }
  .hd > .video { position:absolute; inset:0; display:block; width:100%; height:100% }
  /* Zoom moves only the pictures; the labels and the switch stay. Without zoom a finger scrolls the page. */
  .rec.single .player { touch-action:pan-x pan-y }
  .rec.single .player[data-zoomed] { touch-action:none; cursor:grab }
  .rec.single .player > .stream, .rec.single .player > .video { transform-origin:0 0;
    transform:translate(var(--zx, 0%), var(--zy, 0%)) scale(var(--zoom, 1)) }
  .chips { display:flex; gap:6px; padding:10px 12px 0; overflow-x:auto; scrollbar-width:none }
  .chips::-webkit-scrollbar { display:none }
  .pill { flex:none; min-height:36px; padding:0 14px; border-radius:18px; font-size:13px;
    white-space:nowrap; border:1px solid var(--outline-color, var(--divider-color)) }
  .pill.on { border-color:transparent; background:var(--primary-color); color:var(--text-primary-color) }
  .nav { display:flex; align-items:center; gap:6px; padding:10px 12px 0 }
  .nav input { box-sizing:border-box; flex:0 1 150px; min-width:0; font:inherit; font-size:14px;
    min-height:36px; padding:0 10px; border-radius:18px;
    border:1px solid var(--outline-color, var(--divider-color)); background:transparent;
    color:var(--primary-text-color); color-scheme:light dark }
  .nav input:focus-visible { outline:2px solid var(--primary-color); outline-offset:1px }
  .round { flex:none; width:36px; height:36px; border-radius:50% }
  .nav .gap { flex:1 }
  .when { display:grid; grid-template-columns:44px minmax(0, 1fr) 44px; align-items:center; padding:5px 12px 3px }
  .when > .now { grid-column:2; grid-row:1 }
  .when > .round { grid-column:3; grid-row:1; width:44px; height:40px; border-radius:20px; color:var(--person);
    --mdc-icon-size:24px }
  .when > .round:first-child { grid-column:1 }
  .when > .round[aria-disabled=true] { opacity:.35 }
  .now { padding:4px 0; text-align:center; font-size:15px; font-weight:500;
    font-variant-numeric:tabular-nums; color:var(--secondary-text-color) }
  .timeline { position:relative; margin:0 0 2px; overflow:hidden; contain:inline-size;
    background:var(--secondary-background-color) }
  .scroll { overflow-x:auto; overflow-y:hidden; scrollbar-width:none; cursor:grab;
    touch-action:pan-x; -webkit-overflow-scrolling:touch; overscroll-behavior-x:contain }
  .scroll::-webkit-scrollbar { display:none }
  .scroll.drag { cursor:grabbing }
  .pad { width:max-content }
  .track { position:relative; height:108px }
  .block { position:absolute; top:26px; height:40px; min-width:2px; border-radius:20px;
    background:var(--primary-color); opacity:.9 }
  .person { position:absolute; top:26px; height:40px; min-width:4px; border-radius:2px; background:var(--person) }
  .tick { position:absolute; bottom:0; height:30px; padding:0 0 4px 5px; display:flex;
    align-items:flex-end; font-size:11px; font-variant-numeric:tabular-nums; white-space:nowrap;
    color:var(--secondary-text-color); border-left:1px solid var(--divider-color) }
  .needle { position:absolute; top:0; bottom:0; left:50%; width:2px; margin-left:-1px;
    background:var(--primary-text-color); opacity:.55; pointer-events:none }
  .needle::after { content:""; position:absolute; left:-4px; bottom:0; border:5px solid transparent;
    border-bottom-color:var(--primary-text-color) }
  .transport { display:flex; align-items:center; gap:10px; padding:10px 12px 14px }
  .transport .side { flex:1; display:flex; align-items:center }
  .transport .side.end { justify-content:flex-end }
  .transport .round { width:44px; height:44px; --mdc-icon-size:24px }
  .transport .main { width:56px; height:56px; border:2px solid var(--primary-text-color);
    --mdc-icon-size:30px }
  .golive.on { border-color:transparent;
    background:color-mix(in srgb, var(--primary-color) 16%, transparent); color:var(--primary-color) }
  .golive::before { content:""; width:7px; height:7px; border-radius:50%; background:currentColor;
    opacity:.6 }
  .golive.on::before { background:#ff4d4d; opacity:1 }
  /* Small phones: the transport alone is wider than the card. */
  @container (max-width: 399px) {
    .transport { gap:4px; padding-left:8px; padding-right:8px }
    .transport .pill { padding:0 10px }
  }
  /* The shared row of the wide layout needs about 780px: below that it closes its gaps to fit. */
  @container (min-width: 700px) and (max-width: 799px) {
    .rec > .nav { gap:2px; padding-left:8px }
    .rec > .nav input { flex-basis:136px; padding:0 8px }
    .rec > .when > .round:first-child { margin-left:0 }
    .rec > .when > .round { width:40px }
    .rec > .transport { gap:4px; padding-left:4px; padding-right:8px }
    .rec > .nav .pill, .rec > .transport .pill { padding:0 9px }
  }
  /* On a phone the picture takes the whole width: the room kept below would only narrow it. */
  @container (max-width: 589px) {
    .rec.single .grid { --below:0px }
    .bare .rec.single .grid { --chrome:408px }
  }
  /* An upright picture leaves about 600px: the same row, with everything a size smaller. */
  @container (min-width: 590px) and (max-width: 699px) {
    .rec > .nav { gap:0; padding-left:4px }
    .rec > .nav .gap { flex-basis:2px }
    .rec > .nav input { flex:0 0 114px; padding:0 4px 0 8px; font-size:13px }
    .rec > .nav input::-webkit-calendar-picker-indicator { margin:0; padding:0; width:14px }
    .rec > .nav .round { width:28px }
    .rec > .when > .round:first-child { margin-left:0 }
    .rec > .when > .round { width:32px }
    .rec > .transport { gap:2px; padding-left:2px; padding-right:6px }
    .rec > .transport .round { width:38px }
    .rec > .transport .main { width:50px; height:50px }
    .rec > .nav .pill, .rec > .transport .pill { padding:0 7px; gap:4px; font-size:12px }
  }
  /* Only where a pointer can hover: a touch screen keeps :hover on the last button tapped. */
  @media (hover:hover) {
    .bar button:not(.on):hover { background:var(--secondary-background-color) }
    .bar.bare button:hover { background:rgba(0,0,0,.75) }
    :host(.full) .bar button:hover, :host(:fullscreen) .bar button:hover { background:rgba(255,255,255,.16) }
    .pill:not([disabled]):not(.on):hover { background:var(--secondary-background-color) }
    .round:not([disabled]):hover { background:var(--secondary-background-color) }
  }
`;

const pad = (n) => String(n).padStart(2, "0");

function clock(second, seconds = true) {
  const s = Math.max(0, Math.min(DAY - 1, Math.floor(second)));
  const text = `${pad(Math.floor(s / 3600))}:${pad(Math.floor((s % 3600) / 60))}`;
  return seconds ? `${text}:${pad(s % 60)}` : text;
}

// Home Assistant only defines loadCardHelpers once a dashboard has been opened. Opening the
// cameras page directly (a reload, a phone shortcut) needs that part of it loaded first.
async function cardHelpers() {
  if (!window.loadCardHelpers) {
    await customElements.whenDefined("partial-panel-resolver");
    const resolver = document.createElement("partial-panel-resolver");
    resolver.hass = { panels: [{ url_path: "tmp", component_name: "lovelace" }] };
    resolver._updateRoutes();
    await resolver.routerOptions.routes.tmp.load();
  }
  return window.loadCardHelpers();
}

// Texts that say "DVR" or "person", with a version for cameras that record by themselves.
const CARD_TEXTS = new Set(["starting", "person_prev", "person_next", "people_waiting",
  "people_none_before", "people_none_after"]);

function playsHevc() {
  const type = 'video/mp4; codecs="hvc1.1.6.L153.B0"';
  return !!document.createElement("video").canPlayType(type) ||
    !!(window.MediaSource && MediaSource.isTypeSupported(type));
}

// The shape of each camera's picture, kept so a popup opens again at its final size.
const SHAPES = new Map();

class IntelbrasDvrCard extends HTMLElement {
  static getStubConfig() {
    return { columns: 2 };
  }

  static getConfigForm() {
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        { name: "columns", selector: { number: { min: 1, max: 4, mode: "box" } } },
        { name: "entities", selector: { entity: { multiple: true, filter: { domain: "camera" } } } },
      ],
      computeLabel: (field) => tn(`field_${field.name}`),
    };
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._view = null;
    this._streams = [];
    this._rec = { channel: 1, day: null, ranges: null, people: null, peopleOn: null, span: 3600,
      at: null, cursor: null, rate: 1 };
    // The grid with its timeline open: the other channels follow the one in `_rec`.
    this._all = false;
    this._others = [];
    this._lives = new Set();
    // One cell per camera, never moved or rebuilt: the views only rearrange them.
    this._cells = new Map();
    // The channel shown alone over the grid, and whether that tap is what opened full screen.
    this._solo = null;
    this._soloFull = false;
    this._fromTap = false;
    // A camera always opens in SD: HD costs a conversion, so it runs only while asked for.
    this._quality = "sd";
    this._hd = null;
  }

  setConfig(config) {
    // Each camera may come as an id or as { entity, name }, as in Home Assistant's own cards.
    const listed = (config.entities || []).map((item) => (typeof item === "string" ? { entity: item } : item));
    this._names = Object.fromEntries(listed.filter((item) => item.name).map((item) => [item.entity, item.name]));
    this._config = { columns: 2, ...config, entities: listed.map((item) => item.entity) };
    // Room kept for what the popup shows under the card, so it needs no scrolling.
    this.style.setProperty("--below", `${Math.max(0, Number(this._config.space_below) || 0)}px`);
    if (!this._view) this._view = this._config.default_view === "timeline" ? "rec" : "live";
    if (this._hass) this._start();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) {
      this._start();
      return;
    }
    for (const live of this._lives) if (live.card) live.card.hass = hass;
    if (this._player && "hass" in this._player) this._player.hass = hass;
    for (const other of this._others) if (other.player && "hass" in other.player) other.player.hass = hass;
    // A camera that shows up later (the DVR loaded after the page) joins the grid.
    if (this._view === "live" && this._cameras().join() !== this._shown) this._render();
  }

  _start() {
    // `camera` picks where the timeline opens; otherwise it is the first of the chosen ones.
    const first = this._config.camera
      ? this._cameraChannel(this._config.camera) : this._chosenChannels()[0];
    if (first) this._rec.channel = first;
    if (this._view === "rec") this._loadDay();
    else this._render();
  }

  connectedCallback() {
    this._onFull = () => this._syncFullButton();
    document.addEventListener("fullscreenchange", this._onFull);
    this._onKey = (ev) => {
      if (ev.key === "Escape" && this.classList.contains("full")) this._toggleFull();
    };
    document.addEventListener("keydown", this._onKey);
    if (this._hass && this._view === "rec" && !this._tick) this._startTick();
    if (this._lives.size && !this._liveTick) this._startLiveCheck();
    if (this._parts) this._syncSingle();
    // A phone that leaves the app stops HD at once; coming back to the camera resumes it.
    this._onVisible = () => {
      if (document.visibilityState === "hidden") this._dropHd();
      else if (this._parts) this._syncSingle();
    };
    document.addEventListener("visibilitychange", this._onVisible);
  }

  disconnectedCallback() {
    document.removeEventListener("fullscreenchange", this._onFull);
    document.removeEventListener("keydown", this._onKey);
    clearInterval(this._tick);
    this._tick = null;
    clearInterval(this._liveTick);
    this._liveTick = null;
    document.removeEventListener("visibilitychange", this._onVisible);
    this._dropHd();
    this._quality = "sd";
    // Closing the dialog ends the conversion; a dashboard that only moves the card keeps it.
    setTimeout(() => {
      if (!this.isConnected && this._rec.at != null) this._stop();
    }, 2000);
  }

  getCardSize() {
    return 6;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  _t(key, vars) {
    return t(this._hass, this._onCard() && CARD_TEXTS.has(key) ? `${key}_card` : key, vars);
  }

  // Whether this card shows cameras which record on their own memory card.
  _onCard() {
    if (this._config && this._config.on_card) return true;
    const first = this._config && (this._config.camera || (this._config.entities || [])[0]);
    const known = first && this._hass && (this._hass.entities || {})[first];
    return !!known && known.platform === CARD_PLATFORM;
  }

  // Which recordings a request is about: a channel of the DVR, or a camera by its entity.
  _source(channel) {
    return this._onCard() ? { camera: this._channelCamera(channel) } : { channel };
  }

  _rates() {
    return this._onCard() ? RATES_OWN : this._all ? RATES_ALL : RATES;
  }

  // The speed the browser plays at; the DVR's recordings already come at the chosen one.
  _playRate() {
    return this._onCard() && this._rec.at != null ? this._rec.rate : 1;
  }

  // The live picture of the camera on screen: a video, or the photo while there is none.
  _livePicture() {
    const live = this._showsLive() && this._parts.cell.live;
    return live && live.card ? findVideo(live.card) || findVideo(live.card, "IMG") : null;
  }

  // Live pictures come in every shape, upright included, so the picture area takes theirs.
  // The DVR's recordings are converted to 16:9 and its mosaic keeps equal cells.
  _fitShape(video) {
    if (!this._parts) return;
    const el = this._parts.cell.el;
    if (!this._onCard() && (this._all || !this._showsLive())) {
      el.style.removeProperty("--shape");
      this._grid.style.removeProperty("--aspect");
      return;
    }
    const key = this._channelCamera(this._rec.channel) || this._rec.channel;
    const wide = video && (video.videoWidth || video.naturalWidth);
    if (wide) SHAPES.set(key, wide / (video.videoHeight || video.naturalHeight));
    const shape = SHAPES.get(key);
    if (shape) {
      el.style.setProperty("--shape", shape);
      this._grid.style.setProperty("--aspect", shape);
    } else {
      el.style.removeProperty("--shape");
      this._grid.style.removeProperty("--aspect");
    }
  }

  _cameras() {
    if (this._onCard()) return this._ownCameras();
    if (this._config.entities && this._config.entities.length) return this._config.entities;
    const registry = this._hass.entities || {};
    return Object.keys(registry)
      .filter(
        (id) =>
          id.startsWith("camera.") &&
          registry[id].platform === PLATFORM &&
          !registry[id].hidden &&
          (!this._config.device_id || registry[id].device_id === this._config.device_id)
      )
      .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
  }

  _name(entityId) {
    if (this._names[entityId]) return this._names[entityId];
    const registry = (this._hass.entities || {})[entityId];
    // The DVR names its channels in one language; a name the user gave is kept.
    const stock = registry && registry.platform === PLATFORM &&
      /^(DVR Canal )?(\d+)$/.exec(registry.name || (/(\d+)$/.exec(entityId) || [])[1] || "");
    if (stock) return this._t("channel", { n: stock[2] });
    const state = this._hass.states[entityId];
    // The friendly name carries the DVR's name in front; the camera's own is enough here.
    return (registry && registry.name) || (state && state.attributes.friendly_name) || entityId;
  }

  // Inside Home Assistant's shadow roots `document.fullscreenElement` is <home-assistant>.
  _ownsFullscreen() {
    const root = this.getRootNode();
    return (root.fullscreenElement || document.fullscreenElement) === this;
  }

  _isFull() {
    return this.classList.contains("full") || this._ownsFullscreen();
  }

  async _toggleFull() {
    if (this._isFull()) {
      if (this._ownsFullscreen()) await document.exitFullscreen();
      this._cover(false);
    } else if (this.requestFullscreen) {
      await this.requestFullscreen().catch(() => this._cover(true));
    } else {
      this._cover(true);
    }
    this._syncFullButton();
  }

  // The iPhone has no element fullscreen: the card covers the window from the top layer,
  // above the app header, so its own bar (and the way out) stays reachable.
  _cover(on) {
    if (this.hasAttribute("popover")) {
      try { this.hidePopover(); } catch (_) { /* already closed */ }
      this.removeAttribute("popover");
    }
    this.classList.toggle("full", on);
    if (on && this.showPopover) {
      this.setAttribute("popover", "manual");
      try { this.showPopover(); } catch (_) { this.removeAttribute("popover"); }
    }
  }

  _syncFullButton() {
    const button = this.shadowRoot.querySelector("button.fullbtn");
    if (!button) return;
    const full = this._isFull();
    button.title = this._t(full ? "exit_fullscreen" : "fullscreen");
    button.setAttribute("aria-label", button.title);
    button.querySelector("ha-icon").setAttribute(
      "icon", full ? "mdi:fullscreen-exit" : "mdi:fullscreen");
    const left = this._wasFull && !full;
    this._wasFull = full;
    if (!full && this._solo != null) {
      this._solo = null;
      this._soloFull = false;
      this._applySolo();
    }
    if (left && this._fromTap) {
      this._fromTap = false;
      this._show("live");
    }
  }

  // A tapped live camera opens in the camera view on the whole screen; Mosaico or leaving it brings the grid back.
  _open(channel) {
    this._show("rec", channel);
    if (this._isFull()) return;
    this._fromTap = true;
    this._toggleFull();
  }

  _close() {
    this._fromTap = false;
    this._show("live");
    if (this._isFull()) this._toggleFull();
  }

  // A tapped picture takes the whole screen; tapped again, the grid (and the screen) come back.
  _pick(channel) {
    this._solo = channel;
    if (channel != null && !this._isFull()) {
      this._soloFull = true;
      this._toggleFull();
    } else if (channel == null && this._soloFull) {
      this._soloFull = false;
      if (this._isFull()) this._toggleFull();
    }
    this._applySolo();
  }

  _applySolo() {
    const root = this.shadowRoot;
    const grid = this._grid;
    const cells = grid ? [...grid.children] : [];
    const picked = cells.find((cell) => !cell.hidden && Number(cell.dataset.channel) === this._solo);
    const solo = picked ? this._solo : null;
    if (grid) grid.classList.toggle("solo", solo != null);
    for (const cell of cells) cell.toggleAttribute("data-picked", cell === picked);
    const mosaic = root.querySelector("button.mosaicbtn");
    const camera = root.querySelector("button.camerabtn");
    const onGrid = this._view === "live" || this._all;
    if (mosaic) mosaic.classList.toggle("on", onGrid && solo == null);
    if (camera) camera.classList.toggle("on", !onGrid || solo != null);
  }

  _button(icon, label, onClick, { on = false, text = true, cls = "" } = {}) {
    const button = document.createElement("button");
    button.className = `${on ? "on" : ""} ${text ? "" : "icon"} ${cls}`.trim();
    button.title = label;
    button.setAttribute("aria-label", label);
    button.innerHTML = `${icon ? `<ha-icon icon="${icon}"></ha-icon>` : ""}${text ? "<span></span>" : ""}`;
    if (text) button.querySelector("span").textContent = label;
    button.addEventListener("click", onClick);
    return button;
  }

  _skeleton() {
    if (this._body) return;
    const style = document.createElement("style");
    style.textContent = STYLE;
    this._card = document.createElement("ha-card");
    this._body = document.createElement("div");
    this._wrap = document.createElement("div");
    this._wrap.className = "wrap";
    this._grid = document.createElement("div");
    this._grid.className = "grid";
    this._wrap.append(this._grid);
    this._body.append(this._wrap);
    this._card.append(this._body);
    this.shadowRoot.replaceChildren(style, this._card);
  }

  _render() {
    this._skeleton();
    if (this._view !== "rec" || this._all) this._quality = "sd";
    this._player = null;
    this._parts = null;
    const card = this._card;
    const bar = document.createElement("div");
    bar.className = "bar";
    const title = document.createElement("div");
    title.className = "title";
    const mosaic = this._view === "live" || this._all;
    // With other cameras one tap away, the title says which one is on screen.
    title.textContent = this._config.title ||
      (this._config.camera && !mosaic ? this._label(this._rec.channel) : this._t("cameras"));
    bar.append(
      title,
      this._button("mdi:view-grid-outline", this._t("mosaic"),
        () => (this._fromTap ? this._close() : this._solo != null ? this._pick(null) : this._show("live")),
        { on: mosaic, cls: "mosaicbtn" }),
      this._button("mdi:cctv", this._t("camera"), () => this._show("rec", this._solo || undefined),
        { on: !mosaic, cls: "camerabtn" })
    );
    if (mosaic) {
      bar.append(this._button("mdi:history", this._t("recordings"),
        () => this._show(this._all ? "live" : "all"), { on: this._all, text: false }));
    }
    // Shown once the picture turns out to carry sound; every camera opens muted.
    if (mosaic) this._sound = false;
    else {
      const sound = this._button("mdi:volume-off", this._t("sound_on"), () => this._toggleSound(),
        { text: false, cls: "soundbtn" });
      sound.hidden = true;
      bar.append(sound);
    }
    bar.append(this._button("mdi:fullscreen", this._t("fullscreen"), () => this._toggleFull(),
      { text: false, cls: "fullbtn" }));
    if (this._onCard()) {
      // Four full-size recordings at once are more than these cameras' Wi-Fi carries.
      for (const icon of bar.querySelectorAll('ha-icon[icon="mdi:history"]')) icon.parentNode.remove();
      if (this._cameras().length < 2) {
        for (const button of bar.querySelectorAll(".mosaicbtn, .camerabtn")) button.remove();
      }
    }
    const bare = !!this._config.hide_title && bar.querySelectorAll("button:not(.soundbtn)").length === 1;
    if (this._config.hide_title) title.textContent = "";
    if (bare) title.remove();
    bar.classList.toggle("bare", bare);
    card.classList.toggle("bare", bare);
    if (this._bar) this._bar.remove();
    if (bare) this._wrap.append(bar);
    else card.prepend(bar);
    this._bar = bar;
    this._syncFullButton();

    const body = this._body;
    for (const node of [...body.children]) if (node !== this._wrap) node.remove();
    body.className = this._view === "live" ? "body" : `body rec${this._all ? "" : " single"}`;
    this._wrap.hidden = false;
    if (this._view === "live") this._renderLive(body);
    else this._renderTimeline(body);
    this._applySolo();
    this._syncSound();
  }

  _toggleSound() {
    this._sound = !this._sound;
    this._syncSound();
  }

  // Home Assistant's players take `muted` from their parent, so each level is told.
  _setMuted(root, muted) {
    for (const el of (root.shadowRoot || root).querySelectorAll("*")) {
      if (/^(HA-CAMERA-STREAM|HA-WEB-RTC-PLAYER|HA-HLS-PLAYER|VIDEO)$/.test(el.tagName) &&
        el.muted !== muted) el.muted = muted;
      if (el.shadowRoot) this._setMuted(el, muted);
    }
  }

  _syncSound() {
    const cell = this._view === "rec" && !this._all && this._parts ? this._parts.cell : null;
    // A cell keeps playing under the other views, so the one that was heard is silenced.
    if (this._heard && (!this._sound || this._heard !== cell)) {
      this._setMuted(this._heard.el, true);
      this._heard = null;
    }
    const video = cell && (this._video() || this._livePicture());
    const button = this._bar && this._bar.querySelector(".soundbtn");
    if (!button) return;
    if (video && video.tagName === "VIDEO" && video.readyState > 1) button.hidden = !hasSound(video);
    if (this._sound && cell) {
      this._setMuted(cell.el, false);
      this._heard = cell;
      // Without a recent tap a browser stops a picture that turns its sound on: keep the picture.
      if (video && video.tagName === "VIDEO" && video.readyState > 1 && video.paused && !this._rec.paused && !this._seeking) {
        this._sound = false;
        this._setMuted(cell.el, true);
        this._heard = null;
        video.play().catch(() => {});
      }
    }
    const on = !!this._sound;
    button.classList.toggle("on", on);
    button.title = this._t(on ? "sound_off" : "sound_on");
    button.setAttribute("aria-label", button.title);
    button.querySelector("ha-icon").setAttribute("icon", on ? "mdi:volume-high" : "mdi:volume-off");
  }

  _show(target, channel) {
    const all = target === "all";
    const view = all ? "rec" : target;
    if (view === this._view && all === this._all && !channel) return;
    this._view = view;
    this._all = all;
    // The camera view is a screen of its own: what the tap opened stays open.
    if (view === "rec" && !all) {
      this._solo = null;
      this._soloFull = false;
    }
    if (view === "rec") {
      const first = all ? this._allChannels()[0] : channel;
      if (all && !RATES_ALL.includes(this._rec.rate)) this._rec.rate = 1;
      this._loadDay({ day: null, ...(first ? { channel: first } : {}) });
      return;
    }
    this._stop();
    this._others = [];
    clearInterval(this._tick);
    this._tick = null;
    this._render();
  }

  _liveCard(helpers, entityId) {
    // Home Assistant's own picture card carries the live stream, HLS or WebRTC.
    const live = helpers.createCardElement({
      type: "picture-entity",
      entity: entityId,
      camera_view: "live",
      show_name: false,
      show_state: false,
      tap_action: { action: "none" },
      hold_action: { action: "none" },
    });
    live.hass = this._hass;
    return live;
  }

  _ownCameras() {
    if (this._onCard()) return this._config.entities.length ? this._config.entities : [this._config.camera];
    const registry = this._hass.entities || {};
    return Object.keys(registry)
      .filter((id) => id.startsWith("camera.") && registry[id].platform === PLATFORM &&
        !registry[id].hidden)
      .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
  }

  _channelCamera(channel) {
    const own = this._ownCameras();
    if (this._onCard()) return own[channel - 1] || null;
    return own.find((id) => new RegExp(`\\D${channel}$`).test(id)) || own[channel - 1] || null;
  }

  _cameraChannel(entityId) {
    const own = this._ownCameras();
    if (this._onCard()) return own.indexOf(entityId) + 1 || 1;
    const tail = /\D(\d+)$/.exec(entityId);
    if (own.includes(entityId) && tail) return Number(tail[1]);
    return own.indexOf(entityId) + 1 || 1;
  }

  _allChannels() {
    return [...new Set(this._cameras().map((id) => this._cameraChannel(id)))];
  }

  _chosenChannels() {
    return (this._config.entities || []).length ? this._allChannels() : [];
  }

  _label(channel) {
    const camera = this._channelCamera(channel);
    return camera ? this._name(camera) : this._t("channel", { n: channel });
  }

  _cell(entityId, channel) {
    const key = entityId || `ch:${channel}`;
    let cell = this._cells.get(key);
    if (!cell) {
      const el = document.createElement("div");
      const badge = document.createElement("div");
      badge.className = "badge";
      badge.hidden = true;
      const tag = document.createElement("div");
      tag.className = "name";
      el.append(badge, tag);
      cell = { key, entity: entityId, channel, el, badge, tag, live: null, layer: [], shown: null };
      const tap = () => {
        if (this._view === "rec" && !this._all) return;
        if (this._view === "live") this._open(cell.channel);
        else this._pick(this._solo === cell.channel ? null : cell.channel);
      };
      el.addEventListener("click", tap);
      el.addEventListener("keydown", (ev) => {
        if (ev.key !== "Enter" && ev.key !== " ") return;
        ev.preventDefault();
        tap();
      });
      this._wireZoom(cell);
      this._grid.append(el);
      this._cells.set(key, cell);
    }
    cell.channel = channel;
    cell.el.dataset.channel = channel;
    return cell;
  }

  // The cells of this view, in its order; the rest stay hidden and keep what they were playing.
  _layout(used) {
    const count = Math.max(1, used.length);
    const columns = Math.max(1, Math.min(Number(this._config.columns) || 2, count));
    this._grid.style.gridTemplateColumns = `repeat(${columns}, minmax(0, 1fr))`;
    this._grid.style.setProperty("--ratio", columns / Math.ceil(count / columns));
    const single = this._view === "rec" && !this._all;
    if (!single && !this._onCard()) {
      for (const cell of this._cells.values()) cell.el.style.removeProperty("--shape");
      this._grid.style.removeProperty("--aspect");
    }
    used.forEach((cell, index) => {
      cell.el.hidden = false;
      cell.el.style.order = index;
      if (single) {
        cell.el.removeAttribute("role");
        cell.el.removeAttribute("tabindex");
        cell.el.removeAttribute("aria-label");
      } else {
        cell.el.setAttribute("role", "button");
        cell.el.tabIndex = 0;
        cell.el.setAttribute("aria-label", cell.tag.textContent);
      }
    });
    const known = new Set([...this._cameras(), ...this._ownCameras()]);
    for (const cell of this._cells.values()) {
      if (used.includes(cell)) continue;
      cell.el.hidden = true;
      // A recording left behind has lost its session; only a live picture is worth keeping.
      if (cell.layer.length) this._paint(cell, null);
      if (cell.entity && known.has(cell.entity)) continue;
      this._paint(cell, null);
      cell.el.remove();
      this._cells.delete(cell.key);
    }
  }

  // Shows the camera live, reusing the picture already there, or the given nodes over nothing.
  _paint(cell, camera, nodes = [], shown = null) {
    if (cell.live && cell.live.entity !== camera) {
      cell.live.holder.remove();
      this._lives.delete(cell.live);
      cell.live = null;
    }
    if (camera && !cell.live) {
      cell.live = this._newLive(camera);
      cell.el.prepend(cell.live.holder);
    }
    for (const node of cell.layer) node.remove();
    cell.layer = nodes;
    cell.badge.before(...nodes);
    cell.shown = shown;
  }

  // A live picture covered by the loader until its first frame, and by the reason when it fails.
  _newLive(entityId) {
    const holder = document.createElement("div");
    holder.className = "stream";
    const live = { entity: entityId, holder, card: null, veil: null, shown: null };
    this._lives.add(live);
    this._mountLive(live);
    this._paintVeil(live, { busy: true });
    if (!this._liveTick && this.isConnected) this._startLiveCheck();
    return live;
  }

  _mountLive(live) {
    live.since = Date.now();
    live.failedAt = 0;
    cardHelpers().then((helpers) => {
      const card = this._liveCard(helpers, live.entity);
      if (live.card) live.card.replaceWith(card);
      else live.holder.prepend(card);
      live.card = card;
    }).catch((err) => console.error("intelbras-dvr-card: live picture failed", err));
  }

  _startLiveCheck() {
    this._liveTick = setInterval(() => this._checkLives(), LIVE_CHECK);
  }

  _checkLives() {
    for (const live of this._lives) {
      if (!live.holder.isConnected) continue;
      const state = this._liveState(live);
      if (!state.fail) live.failedAt = 0;
      else if (!live.failedAt) live.failedAt = Date.now();
      this._paintVeil(live, state);
      // Home Assistant's player gives up for good on some errors; a new card starts over.
      if (state.fail === "camera_failed" && Date.now() - live.failedAt > RETRY) this._mountLive(live);
    }
    if (!this._lives.size) {
      clearInterval(this._liveTick);
      this._liveTick = null;
    }
  }

  _liveState(live) {
    const stateObj = this._hass.states[live.entity];
    if (!stateObj || stateObj.state === "unavailable") return { fail: "camera_offline" };
    const found = [];
    const walk = (root) => {
      for (const el of root.querySelectorAll("*")) {
        if (el.tagName === "VIDEO" || el.tagName === "IMG" || el.tagName === "HA-ALERT") found.push(el);
        if (el.shadowRoot) walk(el.shadowRoot);
      }
    };
    // Only the picture card: the veil's own logo is an image too.
    if (live.card && live.card.shadowRoot) walk(live.card.shadowRoot);
    const alert = found.find((el) => el.tagName === "HA-ALERT");
    if (alert) return { fail: "camera_failed", detail: alert.textContent.trim() };
    const playing = found.some((el) => (el.tagName === "VIDEO"
      ? el.readyState > 1 : el.tagName === "IMG" && el.complete && el.naturalWidth > 0));
    if (playing) return {};
    return Date.now() - live.since > STALL ? { fail: "camera_failed" } : { busy: true };
  }

  _paintVeil(live, state) {
    const key = state.fail ? `${state.fail}|${state.detail || ""}` : state.busy ? "busy" : "";
    if (live.shown === key) return;
    live.shown = key;
    if (live.veil) live.veil.remove();
    live.veil = state.fail ? this._failed(state) : state.busy ? this._busy() : null;
    // Last in the holder, so it paints over the picture card.
    if (live.veil) live.holder.append(live.veil);
  }

  _renderLive(body) {
    this._syncSingle();
    const cameras = this._cameras();
    this._shown = cameras.join();
    this._grid.classList.add("live");
    const used = cameras.map((entityId) => {
      const cell = this._cell(entityId, this._cameraChannel(entityId));
      cell.el.className = "cell";
      cell.tag.textContent = this._name(entityId);
      cell.tag.hidden = false;
      cell.badge.hidden = true;
      this._paint(cell, entityId);
      return cell;
    });
    this._layout(used);
    if (!cameras.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = this._t("no_cameras");
      this._wrap.hidden = true;
      body.append(empty);
    }
  }

  _day(offset = 0) {
    const [y, m, d] = this._rec.day.split("-").map(Number);
    const date = new Date(Date.UTC(y, m - 1, d + offset));
    return date.toISOString().slice(0, 10);
  }

  // The DVR's day is Home Assistant's, which may not be the clock of this browser.
  _nowSecond() {
    if (!this._zone) {
      this._zone = new Intl.DateTimeFormat("en-GB", {
        timeZone: this._hass.config.time_zone, hourCycle: "h23",
        hour: "2-digit", minute: "2-digit", second: "2-digit",
      });
    }
    const [h, m, s] = this._zone.format(new Date()).split(":").map(Number);
    return h * 3600 + m * 60 + s;
  }

  _haToday() {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: this._hass.config.time_zone, year: "numeric", month: "2-digit", day: "2-digit",
    }).format(new Date());
  }

  _isToday() {
    return !!this._rec.day && this._rec.day === this._rec.today;
  }

  // Today's live picture stays while today's recordings load, so switching views keeps it playing.
  _showsLive() {
    const rec = this._rec;
    return rec.at == null && !rec.note && (this._isToday() || (rec.day == null && !rec.error));
  }

  _fetchRanges(channel = this._rec.channel) {
    return this._hass.callWS({
      type: "intelbras_dvr/recordings",
      ...this._source(channel),
      ...(this._rec.day ? { day: this._rec.day } : {}),
    });
  }

  async _loadDay(change = {}) {
    this._stop();
    Object.assign(this._rec, change, { ranges: null, people: null, error: null, cursor: null });
    this._render();
    this._startTick();
    const asked = `${this._rec.channel}|${this._rec.day}`;
    try {
      const answer = await this._fetchRanges();
      if (asked !== `${this._rec.channel}|${this._rec.day}`) return;
      const others = await this._otherRanges(answer.day);
      if (asked !== `${this._rec.channel}|${this._rec.day}`) return;
      Object.assign(this._rec, {
        entry: answer.entry_id,
        day: answer.day,
        today: answer.today,
        channels: answer.channels,
        ranges: answer.ranges,
        others,
      });
      this._refreshed = Date.now();
    } catch (err) {
      if (asked !== `${this._rec.channel}|${this._rec.day}`) return;
      this._rec.ranges = [];
      this._rec.error = this._t("browse_failed", { err: err.message || String(err) });
      // Without the list the live picture still works, so it opens on today all the same.
      if (this._rec.day == null) this._rec.day = this._rec.today = this._haToday();
      this._refreshed = Date.now();
    }
    if (this._view !== "rec") return;
    // Another day opens on its first recording; today opens live, at the present.
    if (!this._isToday() && this._rec.ranges.length) this._rec.cursor = this._rec.ranges[0][0];
    this._render();
    this._loadPeople();
  }

  // The DVR's own detection; asked on its own so the recordings never wait for it.
  async _loadPeople() {
    const rec = this._rec;
    const key = () => `${rec.channel}|${rec.day}|${this._all}`;
    const asked = key();
    try {
      const answer = await this._hass.callWS({
        type: "intelbras_dvr/people",
        ...(this._onCard() ? this._source(rec.channel)
          : { channels: this._all ? this._allChannels() : [rec.channel] }),
        ...(rec.day ? { day: rec.day } : {}),
        ...(rec.entry ? { entry_id: rec.entry } : {}),
      });
      if (asked !== key()) return;
      Object.assign(rec, { people: answer.ranges, peopleOn: answer.enabled });
      if (!this._parts) return;
      this._drawBlocks();
      this._syncControls();
    } catch (_) { /* the timeline works without it */ }
  }

  // Where to play the visit before or after the moment shown; one under way counts as before.
  _person(step) {
    const second = this._shownSecond();
    const starts = (this._rec.people || []).map(([from]) => Math.max(0, from - PERSON_LEAD));
    return step > 0 ? starts.find((at) => at > second + 1) : starts.filter((at) => at < second - 4).pop();
  }

  _jumpPerson(step) {
    const { people, peopleOn } = this._rec;
    const at = this._person(step);
    if (at != null) {
      this._seeking = false;
      this._playAt(at);
    } else if (!people) {
      this._toast(this._t("people_waiting"));
    } else if (!people.length && peopleOn === false) {
      this._toast(this._t("people_off"));
    } else {
      this._toast(this._t(step > 0 ? "people_none_after" : "people_none_before"));
    }
  }

  // Each channel has its own gaps, and its video time has to be read against them.
  async _otherRanges(day) {
    const found = {};
    if (!this._all) return found;
    await Promise.all(this._allChannels().filter((channel) => channel !== this._rec.channel)
      .map(async (channel) => {
        try {
          found[channel] = (await this._hass.callWS({
            type: "intelbras_dvr/recordings", ...this._source(channel), ...(day ? { day } : {}),
          })).ranges;
        } catch (_) { /* played without knowing its gaps */ }
      }));
    return found;
  }

  _drop(token) {
    if (token) this._hass.callWS({ type: "intelbras_dvr/playback/stop", token }).catch(() => {});
  }

  _stop() {
    this._player = null;
    this._ask = (this._ask || 0) + 1;
    this._drop(this._rec.token);
    Object.assign(this._rec, { at: null, url: null, token: null, note: null, paused: false });
    for (const other of this._others) {
      this._drop(other.token);
      Object.assign(other, { at: null, url: null, token: null, note: null, player: null });
    }
  }

  _goLive() {
    this._stop();
    if (!this._isToday()) {
      this._loadDay({ day: null });
      return;
    }
    this._rec.cursor = null;
    this._fillPlayer();
    this._follow();
  }

  // The DVR joins the recorded stretches, so the video skips the gaps the clock has.
  _clockOf(offset) {
    const at = this._rec.at;
    let left = offset * (this._rec.speed || 1);
    let last = at;
    for (const [from, to] of this._rec.ranges || []) {
      if (to <= at) continue;
      const begin = Math.max(from, at);
      if (left < to - begin) return begin + left;
      left -= to - begin;
      last = to;
    }
    return last + left;
  }

  _offsetOf(second, at = this._rec.at, ranges = this._rec.ranges) {
    let total = 0;
    for (const [from, to] of ranges || []) {
      if (to <= at) continue;
      const begin = Math.max(from, at);
      if (second < begin) break;
      total += Math.min(second, to) - begin;
      if (second < to) break;
    }
    return total / (this._rec.speed || 1);
  }

  async _playAt(second) {
    this._clearStall();
    const rec = this._rec;
    const ranges = rec.ranges || [];
    const today = this._isToday();
    if (today && second >= this._nowSecond() - 5) {
      this._goLive();
      return;
    }
    const inside = ranges.find(([from, to]) => second >= from && second < to - 2);
    const next = inside ? null : ranges.find(([from]) => from > second);
    if (!inside && !next) {
      if (today) {
        this._goLive();
        return;
      }
      this._stop();
      rec.note = this._t("no_recording_there");
      rec.cursor = second;
      this._fillPlayer();
      return;
    }
    const at = Math.max(0, Math.floor(inside ? second : next[0]));
    // A moment the player already holds is only a jump inside the same video.
    const video = this._video();
    const hd = !this._all && this._quality === "hd";
    const speed = this._onCard() ? 1 : rec.rate;
    if (video && rec.url && rec.at != null && at >= rec.at && rec.speed === speed &&
        rec.hd === hd && video.seekable.length) {
      const offset = this._offsetOf(at);
      if (offset <= video.seekable.end(video.seekable.length - 1) - 2) {
        video.currentTime = offset;
        rec.cursor = at;
        if (!rec.paused) video.play().catch(() => {});
        this._syncOthers(0.5);
        this._follow();
        return;
      }
    }
    this._stop();
    Object.assign(rec, { at, cursor: at, speed, hd });
    this._fillPlayer();
    this._follow();
    const ask = this._ask;
    const start = (channel) => this._hass.callWS({
      type: "intelbras_dvr/playback/start",
      ...this._source(channel),
      day: rec.day,
      second: Math.min(at, DAY - 1),
      length: WINDOW,
      ...(rec.speed > 1 ? { speed: rec.speed } : {}),
      ...(this._all ? { width: SMALL_WIDTH } : hd ? { width: HD_WIDTH } : {}),
      ...(rec.entry ? { entry_id: rec.entry } : {}),
    });
    const address = (url) => new URL(url, this._hass.hassUrl ? this._hass.hassUrl() : location.origin).href;
    for (const other of this._others) {
      const ranges = (rec.others || {})[other.channel];
      if (ranges && !ranges.some(([from, to]) => at >= from && at < to - 2)) {
        other.note = this._t("no_recording_there");
        this._fillOther(other);
        continue;
      }
      other.at = at;
      this._fillOther(other);
      start(other.channel).then((media) => {
        if (this._ask !== ask) {
          this._drop(media.token);
          return;
        }
        other.token = media.token;
        other.url = address(media.url);
        this._fillOther(other);
      }).catch((err) => {
        if (this._ask !== ask) return;
        other.at = null;
        other.note = this._t("play_failed", { err: err.message || String(err) });
        this._fillOther(other);
      });
    }
    try {
      const media = await start(rec.channel);
      if (this._ask !== ask) {
        this._drop(media.token);
        return;
      }
      if (media.codec === "hevc" && !playsHevc()) {
        this._drop(media.token);
        throw new Error(this._t("no_hevc"));
      }
      rec.token = media.token;
      rec.url = address(media.url);
      // An iCSee camera starts at the full picture before the moment asked for.
      if (media.at != null) rec.at = media.at;
    } catch (err) {
      if (this._ask !== ask) return;
      this._stop();
      rec.note = this._t("play_failed", { err: err.message || String(err) });
    }
    if (this._view === "rec") this._fillPlayer();
  }

  _video(player = this._player) {
    if (!player) return null;
    return player.tagName === "VIDEO"
      ? player
      : player.shadowRoot && player.shadowRoot.querySelector("video");
  }

  _togglePause() {
    const rec = this._rec;
    if (rec.at == null) return;
    this._clearStall();
    const video = this._video();
    if (rec.paused) {
      if (!video || Date.now() - this._pausedAt > PAUSE_LIMIT) {
        this._playAt(rec.cursor);
        return;
      }
      rec.paused = false;
      video.play().catch(() => {});
    } else {
      rec.paused = true;
      this._pausedAt = Date.now();
      if (video) video.pause();
    }
    this._syncOthers();
    this._syncControls(rec.cursor);
  }

  // The server converts at the chosen speed, so a new speed asks again from the same moment.
  _setRate(rate) {
    const rec = this._rec;
    rec.rate = rate;
    if (this._onCard()) {
      const video = this._video();
      if (video) video.playbackRate = this._playRate();
      this._syncControls();
      return;
    }
    if (rec.at != null && rec.cursor != null) this._playAt(rec.cursor);
    this._syncControls();
  }

  // The DVR's videos always play at 1x; hls.js would otherwise speed up to catch the end of the playlist.
  _holdRate(video, player = this._player) {
    const keep = () => {
      const rate = this._playRate();
      if (this._video(player) === video && video.playbackRate !== rate) video.playbackRate = rate;
    };
    if (!video.dataset.held) {
      video.dataset.held = "1";
      video.addEventListener("ratechange", keep);
      const hls = player && player._hlsPolyfillInstance;
      if (hls && hls.config) hls.config.maxLiveSyncPlaybackRate = 1;
    }
    keep();
  }

  // The other channels are kept on the moment the first one shows.
  _syncOthers(slack = 3) {
    const rec = this._rec;
    if (rec.at == null || rec.cursor == null) return;
    const held = rec.paused || !!(this._stall && this._stall.veil);
    for (const other of this._others) {
      const video = this._video(other.player);
      if (!video || other.at == null) continue;
      this._holdRate(video, other.player);
      if (held) {
        if (!video.paused) video.pause();
      } else if (video.paused && video.readyState > 1) {
        video.play().catch(() => {});
      }
      if (!video.seekable.length) continue;
      const want = this._offsetOf(rec.cursor, other.at, (rec.others || {})[other.channel] || rec.ranges);
      const ready = video.seekable.end(video.seekable.length - 1);
      if (Math.abs((video.currentTime || 0) - want) > slack && want <= ready - 1) video.currentTime = want;
    }
  }

  _fillOther(other) {
    const rec = this._rec;
    const cell = other.cell;
    const camera = this._showsLive() ? this._channelCamera(other.channel) : null;
    const waiting = !other.note && (other.at != null || rec.at != null || (!rec.note && !rec.error &&
      rec.ranges === null));
    const hint = other.note || (other.at != null || rec.at != null
      ? this._t("starting")
      : rec.note || rec.error || (rec.ranges === null ? this._t("loading") : ""));
    const shown = camera ? `live|${camera}` : other.url ? `video|${other.url}` : `hint|${hint}`;
    if (cell.shown === shown) return;
    other.player = null;
    cell.el.className = camera ? "player live" : "player";
    cell.badge.hidden = true;
    const nodes = [];
    if (camera) {
      this._paint(cell, camera, nodes, shown);
      return;
    }
    if (other.url) {
      const apple = (navigator.vendor || "").startsWith("Apple") &&
        document.createElement("video").canPlayType("application/vnd.apple.mpegurl");
      const own = !apple && customElements.get("ha-hls-player");
      const player = document.createElement(own ? "ha-hls-player" : "video");
      player.className = "video";
      player.controls = false;
      player.muted = true;
      player.playsInline = true;
      if (own) {
        player.hass = this._hass;
        player.autoPlay = true;
        player.url = other.url;
      } else {
        player.autoplay = true;
        player.setAttribute("playsinline", "");
        player.addEventListener("loadedmetadata", () => {
          if (!rec.paused) player.play().catch(() => {});
        });
        player.src = other.url;
      }
      other.player = player;
      nodes.push(player, this._veil(player));
    } else if (waiting) {
      nodes.push(this._busy());
    } else {
      const text = document.createElement("div");
      text.className = "hint";
      text.textContent = hint;
      nodes.push(text);
    }
    this._paint(cell, camera, nodes, shown);
  }

  // Home Assistant's own launch logo, served by the instance itself.
  _busy() {
    const box = document.createElement("div");
    box.className = "hint busy";
    const logo = document.createElement("img");
    logo.src = LOADING_LOGO;
    logo.alt = "";
    logo.addEventListener("error", () => logo.remove());
    const text = document.createElement("span");
    text.textContent = this._t("loading");
    box.append(logo, text);
    return box;
  }

  _failed(state) {
    const box = document.createElement("div");
    box.className = "hint fail";
    box.setAttribute("role", "status");
    box.innerHTML = FAILED_LOGO;
    // Home Assistant's own message is English only; it stays reachable on hover.
    if (state.detail) box.title = state.detail;
    const text = document.createElement("strong");
    text.textContent = this._t(state.fail);
    box.append(text);
    if (state.fail === "camera_failed") {
      const next = document.createElement("span");
      next.textContent = this._t("retrying");
      box.append(next);
    }
    return box;
  }

  // The loader stays over a new player until its first picture.
  _veil(player) {
    const busy = this._busy();
    this._onPlaying(player, () => busy.remove());
    return busy;
  }

  _onPlaying(player, done) {
    const hook = () => {
      const video = this._video(player);
      if (!video) return false;
      if (video.readyState > 2) done();
      video.addEventListener("playing", done, { once: true });
      video.addEventListener("loadeddata", done, { once: true });
      return true;
    };
    if (!hook()) Promise.resolve(player.updateComplete).then(() => hook() || setTimeout(hook, 300));
  }

  // What the single camera view adds: the SD/HD switch and its HD, and the zoom. Live HD is the main
  // stream converted while watched; a recording in HD is the same download converted at 1920.
  _syncSingle() {
    const parts = this._parts;
    const cell = parts && this._view === "rec" && !this._all ? parts.cell : null;
    if (this._zoom && this._zoom.cell !== cell) this._setZoom(this._zoom.cell, 1, 0, 0);
    const live = !!cell && this._showsLive() && !!this._channelCamera(this._rec.channel);
    if (!this._qualityButton) {
      this._qualityButton = this._button("", "SD", (ev) => {
        ev.stopPropagation();
        this._toggleQuality();
      }, { cls: "quality" });
    }
    const button = this._qualityButton;
    if (!cell || this._onCard()) button.remove();
    else if (button.parentNode !== cell.el) cell.el.append(button);
    const channel = live && this._quality === "hd" ? this._rec.channel : null;
    const hd = this._hd;
    if (hd && (hd.cell !== cell || hd.channel !== channel)) this._dropHd();
    if (channel != null && !this._hd) this._openHd(cell, channel);
    this._paintQuality();
  }

  _zoomable(cell, ev) {
    return this._view === "rec" && !this._all && !!this._parts && this._parts.cell === cell &&
      !(ev.target && ev.target.closest && ev.target.closest(".quality"));
  }

  _zoomOf(cell) {
    const zoom = this._zoom && this._zoom.cell === cell ? this._zoom : { z: 1, x: 0, y: 0 };
    return { z: zoom.z, x: zoom.x, y: zoom.y };
  }

  // x and y are the shift as a fraction of the cell, so a resize (full screen) keeps the framing.
  _setZoom(cell, z, x, y) {
    z = Math.min(ZOOM_MAX, Math.max(1, z));
    if (z < 1.02) [z, x, y] = [1, 0, 0];
    x = Math.min(0, Math.max(1 - z, x));
    y = Math.min(0, Math.max(1 - z, y));
    this._zoom = z > 1 ? { cell, z, x, y } : null;
    const style = cell.el.style;
    style.setProperty("--zoom", z);
    style.setProperty("--zx", `${x * 100}%`);
    style.setProperty("--zy", `${y * 100}%`);
    cell.el.toggleAttribute("data-zoomed", z > 1);
  }

  // `from` is the zoom when the gesture began; the content point under `before` ends under `after`.
  _zoomTo(cell, from, z, before, after) {
    const rect = cell.el.getBoundingClientRect();
    const px = (before[0] - rect.left - from.x * rect.width) / from.z;
    const py = (before[1] - rect.top - from.y * rect.height) / from.z;
    z = Math.min(ZOOM_MAX, Math.max(1, z));
    this._setZoom(cell, z, (after[0] - rect.left - z * px) / rect.width,
      (after[1] - rect.top - z * py) / rect.height);
  }

  _wireZoom(cell) {
    const el = cell.el;
    let gesture = null;
    let lastTap = null;
    const points = (ev) => [...ev.touches].map((touch) => [touch.clientX, touch.clientY]);
    const mid = (pts) => [(pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2];
    const dist = (pts) => Math.hypot(pts[0][0] - pts[1][0], pts[0][1] - pts[1][1]) || 1;
    const begin = (ev) => {
      gesture = { from: this._zoomOf(cell), pts: points(ev), at: Date.now(), moved: gesture ? gesture.moved : false };
    };
    el.addEventListener("touchstart", (ev) => {
      if (!this._zoomable(cell, ev)) return;
      this._touchedAt = Date.now();
      begin(ev);
      if (ev.touches.length > 1) ev.preventDefault();
    }, { passive: false });
    el.addEventListener("touchmove", (ev) => {
      if (!gesture || !this._zoomable(cell, ev)) return;
      const pts = points(ev);
      const { from } = gesture;
      if (pts.length > 1 && gesture.pts.length > 1) {
        ev.preventDefault();
        gesture.moved = true;
        this._zoomTo(cell, from, from.z * dist(pts) / dist(gesture.pts), mid(gesture.pts), mid(pts));
      } else if (pts.length === 1 && from.z > 1) {
        ev.preventDefault();
        const [dx, dy] = [pts[0][0] - gesture.pts[0][0], pts[0][1] - gesture.pts[0][1]];
        if (Math.hypot(dx, dy) > 8) gesture.moved = true;
        const rect = el.getBoundingClientRect();
        this._setZoom(cell, from.z, from.x + dx / rect.width, from.y + dy / rect.height);
      } else if (pts.length === 1 && Math.hypot(pts[0][0] - gesture.pts[0][0], pts[0][1] - gesture.pts[0][1]) > 8) {
        gesture.moved = true;
      }
    }, { passive: false });
    el.addEventListener("touchend", (ev) => {
      if (!gesture) return;
      // One finger lifted from a pinch: the other one pans from here.
      if (ev.touches.length) {
        begin(ev);
        return;
      }
      const tap = !gesture.moved && gesture.pts.length === 1 && Date.now() - gesture.at < 300;
      const point = gesture.pts[0];
      gesture = null;
      if (!tap) {
        lastTap = null;
        return;
      }
      if (lastTap && Date.now() - lastTap.at < 320 &&
          Math.hypot(point[0] - lastTap.point[0], point[1] - lastTap.point[1]) < 40) {
        ev.preventDefault();
        lastTap = null;
        this._toggleZoom(cell, point);
      } else {
        lastTap = { at: Date.now(), point };
      }
    });
    el.addEventListener("touchcancel", () => { gesture = null; });
    // A mouse: ctrl + wheel (a trackpad pinch) or any wheel once zoomed, double click, drag.
    el.addEventListener("wheel", (ev) => {
      if (!this._zoomable(cell, ev) || (!ev.ctrlKey && !this._zoom)) return;
      ev.preventDefault();
      const from = this._zoomOf(cell);
      const point = [ev.clientX, ev.clientY];
      // A mouse notch is about 100, a trackpad pinch a few units per event: about 1.3x a notch at most.
      const delta = Math.max(-25, Math.min(25, ev.deltaY));
      this._zoomTo(cell, from, from.z * Math.exp(-delta * 0.01), point, point);
    }, { passive: false });
    el.addEventListener("dblclick", (ev) => {
      if (!this._zoomable(cell, ev) || Date.now() - (this._touchedAt || 0) < 1000) return;
      this._toggleZoom(cell, [ev.clientX, ev.clientY]);
    });
    el.addEventListener("pointerdown", (ev) => {
      if (ev.pointerType !== "mouse" || ev.button !== 0 || !this._zoom || !this._zoomable(cell, ev)) return;
      const start = { from: this._zoomOf(cell), x: ev.clientX, y: ev.clientY };
      el.setPointerCapture(ev.pointerId);
      const move = (e) => {
        const rect = el.getBoundingClientRect();
        this._setZoom(cell, start.from.z, start.from.x + (e.clientX - start.x) / rect.width,
          start.from.y + (e.clientY - start.y) / rect.height);
      };
      const up = () => {
        el.removeEventListener("pointermove", move);
        el.removeEventListener("pointerup", up);
        el.removeEventListener("pointercancel", up);
      };
      el.addEventListener("pointermove", move);
      el.addEventListener("pointerup", up);
      el.addEventListener("pointercancel", up);
    });
  }

  _toggleZoom(cell, point) {
    const from = this._zoomOf(cell);
    if (from.z > 1) this._setZoom(cell, 1, 0, 0);
    else this._zoomTo(cell, from, ZOOM_TAP, point, point);
  }

  _toggleQuality() {
    this._quality = this._quality === "hd" ? "sd" : "hd";
    const rec = this._rec;
    // A recording starts over at the same moment, converted at the other size.
    if (rec.at != null && rec.cursor != null) this._playAt(rec.cursor);
    else this._syncSingle();
  }

  _paintQuality() {
    const button = this._qualityButton;
    if (!button) return;
    const hd = this._hd;
    button.querySelector("span").textContent = this._quality === "hd" ? "HD" : "SD";
    const recording = this._rec.at != null;
    button.classList.toggle("on", this._quality === "hd" && (recording || (!!hd && hd.ready)));
    button.classList.toggle("busy", !recording && !!hd && !hd.ready);
    button.title = this._t(this._quality === "hd" ? "quality_hd" : "quality_sd");
    button.setAttribute("aria-label", button.title);
  }

  // HD is a subscription: unsubscribing, or the app dropping its connection, stops the conversion.
  async _openHd(cell, channel) {
    const holder = document.createElement("div");
    holder.className = "stream hd waiting";
    const hd = { cell, channel, holder, player: null, url: null, unsub: null, ready: false, time: -1, moved: 0 };
    this._hd = hd;
    if (cell.live) cell.live.holder.after(holder);
    else cell.badge.before(holder);
    hd.timer = setTimeout(() => !hd.ready && this._hdFailed(hd), HD_START);
    try {
      hd.unsub = await this._hass.connection.subscribeMessage((event) => this._hdSource(hd, event.url), {
        type: "intelbras_dvr/live/start",
        channel,
        ...(this._rec.entry ? { entry_id: this._rec.entry } : {}),
      });
    } catch (err) {
      this._hdFailed(hd);
      return;
    }
    if (this._hd !== hd) this._release(hd);
  }

  // A reconnected socket subscribes again and may get a new conversion.
  _hdSource(hd, url) {
    if (this._hd !== hd || hd.url === url) return;
    hd.url = url;
    if (hd.player) hd.player.remove();
    hd.player = this._hdPlayer(url, () => this._hdFailed(hd));
    hd.holder.append(hd.player);
    this._onPlaying(hd.player, () => {
      if (this._hd !== hd || hd.ready) return;
      hd.ready = true;
      hd.moved = Date.now();
      hd.holder.classList.remove("waiting");
      this._paintQuality();
    });
  }

  _release(hd) {
    const unsub = hd.unsub;
    hd.unsub = null;
    if (unsub) Promise.resolve(unsub()).catch(() => {});
  }

  _hdPlayer(url, onError) {
    // Safari plays HLS by itself; elsewhere Home Assistant's player.
    const apple = (navigator.vendor || "").startsWith("Apple") &&
      document.createElement("video").canPlayType("application/vnd.apple.mpegurl");
    const own = !apple && customElements.get("ha-hls-player");
    const player = document.createElement(own ? "ha-hls-player" : "video");
    player.className = "video";
    player.controls = false;
    player.muted = true;
    if (own) {
      player.hass = this._hass;
      player.autoPlay = true;
      player.playsInline = true;
      player.url = url;
    } else {
      player.autoplay = true;
      player.playsInline = true;
      player.setAttribute("playsinline", "");
      player.addEventListener("error", onError);
      player.src = url;
    }
    return player;
  }

  // A frozen HD picture (the DVR or the conversion stopped) gives way to SD.
  _checkHd() {
    const hd = this._hd;
    const video = hd && hd.ready ? this._video(hd.player) : null;
    if (!video) return;
    if (video.currentTime !== hd.time) {
      hd.time = video.currentTime;
      hd.moved = Date.now();
    } else if (Date.now() - hd.moved > HD_STALL) {
      this._hdFailed(hd);
    }
  }

  _hdFailed(hd) {
    if (this._hd !== hd) return;
    this._dropHd();
    this._quality = "sd";
    this._paintQuality();
    this._toast(this._t("hd_failed"));
  }

  _dropHd() {
    const hd = this._hd;
    if (!hd) return;
    this._hd = null;
    clearTimeout(hd.timer);
    this._release(hd);
    hd.holder.remove();
    // A plain video keeps downloading after it leaves the page.
    if (hd.player && hd.player.tagName === "VIDEO") {
      hd.player.removeAttribute("src");
      hd.player.load();
    }
    this._paintQuality();
  }

  _toast(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", {
      detail: { message }, bubbles: true, composed: true,
    }));
  }

  _isLive() {
    return this._rec.at == null && this._isToday() && !this._seeking && !this._rec.note;
  }

  _startTick() {
    clearInterval(this._tick);
    this._tick = setInterval(() => this._onTick(), 1000);
  }

  _onTick() {
    const rec = this._rec;
    if (this._view !== "rec" || !this._parts) return;
    this._checkHd();
    const video = this._video();
    this._fitShape(video || this._livePicture());
    this._syncSound();
    if (this._isToday() && Date.now() - (this._refreshed || 0) > (rec.error ? RETRY_LIST : 120000)) this._refreshRanges();
    if (video && rec.at != null) this._holdRate(video);
    if (this._seeking || rec.paused) return;
    if (video && rec.at != null) {
      rec.cursor = this._clockOf(video.currentTime || 0);
      this._syncOthers();
      if (video.ended) {
        if (this._ending === video) return;
        this._ending = video;
        const end = Number.isFinite(video.duration) ? this._clockOf(video.duration) : rec.at + WINDOW;
        const next = Math.max(rec.at + 1, Math.ceil(end));
        // Today has grown while this stretch played, so the recorded ranges are read again first.
        if (next < DAY) (this._isToday() ? this._refreshRanges() : Promise.resolve()).then(() => this._playAt(next));
        return;
      }
      this._watchStall(video);
    }
    this._follow();
  }

  _watchStall(video) {
    const player = this._player;
    const now = Date.now();
    const time = video.currentTime || 0;
    let stall = this._stall;
    if (!stall || stall.player !== player) stall = this._stall = { player, time, moved: 0, since: 0, veil: null };
    if (!stall.veil) {
      if (time !== stall.time) Object.assign(stall, { time, moved: now, since: 0 });
      else if (stall.moved && now - stall.moved >= HOLD_AFTER) this._holdStall(stall, video, now);
      return;
    }
    const ends = [video.buffered, video.seekable].filter((r) => r.length).map((r) => r.end(r.length - 1));
    if (Math.max(0, ...ends) - time >= REFILL) {
      this._clearStall();
      video.play().catch(() => {});
    } else if (now - stall.since > STALL) {
      this._clearStall();
      this._playAt(this._rec.cursor);
    }
  }

  _holdStall(stall, video, now) {
    const cell = this._parts && this._parts.cell;
    if (!cell) return;
    stall.since = stall.since || now;
    stall.veil = this._busy();
    stall.veil.classList.add("over");
    cell.badge.before(stall.veil);
    cell.layer.push(stall.veil);
    video.pause();
  }

  _clearStall() {
    const stall = this._stall;
    if (!stall || !stall.veil) return;
    stall.veil.remove();
    stall.veil = null;
    stall.moved = Date.now();
  }

  // Today keeps growing, so the recorded stretch is drawn again from time to time.
  async _refreshRanges() {
    this._refreshed = Date.now();
    const asked = `${this._rec.channel}|${this._rec.day}`;
    try {
      const answer = await this._fetchRanges();
      if (asked !== `${this._rec.channel}|${this._rec.day}` || !this._parts) return;
      this._rec.ranges = answer.ranges;
      this._rec.today = answer.today;
      if (this._rec.error) {
        Object.assign(this._rec, { error: null, entry: answer.entry_id, channels: answer.channels });
        this._parts.cell.badge.textContent = this._t("live");
      }
      this._drawBlocks();
      this._loadPeople();
    } catch (_) { /* the next round tries again */ }
  }

  _center() {
    const { scroll, track } = this._parts;
    if (!track.offsetWidth) return 0;
    return Math.max(0, Math.min(DAY - 1, (scroll.scrollLeft / track.offsetWidth) * DAY));
  }

  _scrollTo(second) {
    const { scroll, track } = this._parts;
    const left = Math.round((second / DAY) * track.offsetWidth);
    if (Math.abs(scroll.scrollLeft - left) < 1) return;
    this._autoUntil = performance.now() + 250;
    this._autoLeft = left;
    scroll.scrollLeft = left;
  }

  _shownSecond() {
    if (this._seeking) return this._center();
    if (this._isLive()) return this._nowSecond();
    return this._rec.cursor != null ? this._rec.cursor : this._center();
  }

  // Keeps the needle on the moment being shown: the present when live, the video otherwise.
  _follow() {
    if (!this._parts || this._seeking) return;
    const second = this._shownSecond();
    this._scrollTo(second);
    this._syncControls(second);
    this._drawTicks();
  }

  _syncControls(second) {
    const parts = this._parts;
    if (!parts) return;
    const rec = this._rec;
    parts.now.textContent = rec.ranges === null
      ? this._t("loading")
      : clock(second != null ? second : this._shownSecond());
    parts.live.classList.toggle("on", this._isLive());
    // A DVR without the detection has nothing to jump to.
    const unknown = rec.people && !rec.people.length && rec.peopleOn == null;
    for (const [button, step] of [[parts.before, -1], [parts.after, 1]]) {
      button.hidden = !!unknown;
      button.setAttribute("aria-disabled", String(this._person(step) == null));
    }
    parts.pause.disabled = rec.at == null;
    parts.pause.querySelector("ha-icon").setAttribute("icon", rec.paused ? "mdi:play" : "mdi:pause");
    parts.pause.title = this._t(rec.paused ? "play" : "pause");
    parts.pause.setAttribute("aria-label", parts.pause.title);
    parts.rate.disabled = rec.at == null;
    parts.rate.classList.toggle("on", rec.at != null && rec.rate !== 1);
    parts.rate.querySelector("span").textContent = `${rec.at == null ? 1 : rec.rate}x`;
  }

  _setSpan(seconds) {
    const second = this._shownSecond();
    this._rec.span = seconds;
    this._sizeTrack();
    this._scrollTo(second);
    this._ticksKey = null;
    this._drawTicks();
    this._parts.span.querySelector("span").textContent =
      SPANS.find((entry) => entry.seconds === seconds).label;
  }

  // Half a strip of padding on each side lets midnight reach the needle.
  _sizeTrack() {
    const { scroll, track } = this._parts;
    const width = scroll.parentNode.clientWidth;
    track.parentNode.style.padding = `0 ${width / 2}px`;
    track.style.width = `${Math.round(width * (DAY / this._rec.span))}px`;
  }

  _drawnRanges() {
    const ranges = this._rec.ranges || [];
    if (!this._source(this._rec.channel).camera) return ranges;
    const drawn = [];
    for (const [from, to] of ranges) {
      const last = drawn[drawn.length - 1];
      if (last && from - last[1] <= SEAM) last[1] = Math.max(last[1], to);
      else drawn.push([from, to]);
    }
    return drawn;
  }

  _drawBlocks() {
    const { track } = this._parts;
    for (const old of track.querySelectorAll(".block, .person")) old.remove();
    const strip = (ranges, className) => (ranges || []).map(([from, to]) => {
      const node = document.createElement("div");
      node.className = className;
      node.style.left = `${(from / DAY) * 100}%`;
      node.style.width = `${((to - from) / DAY) * 100}%`;
      return node;
    });
    track.prepend(...strip(this._drawnRanges(), "block"), ...strip(this._rec.people, "person"));
  }

  // Only the labels near the needle exist: at ten minutes across, a day is a very long strip.
  _drawTicks() {
    const { track } = this._parts;
    const span = SPANS.find((entry) => entry.seconds === this._rec.span);
    const center = this._center();
    const first = Math.max(0, Math.floor((center - span.seconds) / span.step) * span.step);
    const last = Math.min(DAY, center + span.seconds);
    const key = `${span.seconds}|${first}|${track.offsetWidth}`;
    if (key === this._ticksKey) return;
    this._ticksKey = key;
    for (const old of track.querySelectorAll(".tick")) old.remove();
    for (let second = first; second <= last; second += span.step) {
      const tick = document.createElement("div");
      tick.className = "tick";
      tick.style.left = `${(second / DAY) * track.offsetWidth}px`;
      tick.textContent = second >= DAY ? "24:00" : clock(second, false);
      track.append(tick);
    }
  }

  _fillPlayer() {
    const parts = this._parts;
    if (!parts) return;
    const rec = this._rec;
    const cell = parts.cell;
    this._player = null;
    const camera = this._showsLive() ? this._channelCamera(rec.channel) : null;
    cell.el.className = camera ? "player live" : "player";
    this._grid.classList.toggle("live", !!camera);
    cell.badge.hidden = !camera || this._all;
    cell.badge.textContent = rec.error ? `${this._t("live")} · ${rec.error}` : this._t("live");
    this._fitShape(null);
    const nodes = [];
    if (camera) {
      this._paint(cell, camera);
    } else if (rec.url) {
      // Safari plays HLS by itself; elsewhere Home Assistant's player is the steady one.
      const apple = (navigator.vendor || "").startsWith("Apple") &&
        document.createElement("video").canPlayType("application/vnd.apple.mpegurl");
      const own = (!apple || rec.plain === false) && customElements.get("ha-hls-player");
      const player = document.createElement(own ? "ha-hls-player" : "video");
      player.className = "video";
      player.controls = false;
      player.muted = true;
      if (own) {
        player.hass = this._hass;
        player.autoPlay = true;
        player.playsInline = true;
        player.url = rec.url;
      } else {
        player.autoplay = true;
        player.playsInline = true;
        player.setAttribute("playsinline", "");
        player.addEventListener("loadedmetadata", () => {
          if (!rec.paused) player.play().catch(() => {});
        });
        player.addEventListener("error", () => {
          if (this._player !== player) return;
          // One more try with Home Assistant's player before giving up.
          if (rec.plain !== false && customElements.get("ha-hls-player")) {
            rec.plain = false;
            this._fillPlayer();
            return;
          }
          const code = player.error ? player.error.code : "?";
          this._stop();
          rec.note = this._t("play_failed", { err: `video error ${code}` });
          this._fillPlayer();
        });
        player.src = rec.url;
      }
      this._player = player;
      nodes.push(player, this._veil(player));
    } else {
      const text = rec.note || rec.error || (rec.at != null
        ? this._t("starting")
        : rec.ranges === null
          ? this._t("loading")
          : rec.ranges.length ? this._t("pick_time") : this._t("no_recordings_day"));
      if (!rec.note && !rec.error && (rec.at != null || rec.ranges === null)) {
        nodes.push(this._busy());
      } else {
        const hint = document.createElement("div");
        hint.className = "hint";
        hint.textContent = text;
        nodes.push(hint);
      }
    }
    if (!camera) this._paint(cell, null, nodes);
    this._syncSingle();
    if (this._all) for (const other of this._others) this._fillOther(other);
    this._syncControls();
  }

  _renderTimeline(box) {
    const rec = this._rec;
    const kept = this._others;
    this._others = [];
    const channels = this._all ? this._allChannels() : [];
    if (!channels.includes(rec.channel)) channels.unshift(rec.channel);
    const used = channels.map((channel) => {
      const cell = this._cell(this._channelCamera(channel), channel);
      cell.tag.textContent = this._label(channel);
      cell.tag.hidden = !this._all;
      if (channel !== rec.channel) {
        const before = kept.find((other) => other.channel === channel) || {};
        this._others.push({ at: null, url: null, token: null, note: null, player: null,
          ...before, channel, cell });
      }
      return cell;
    });
    this._layout(used);
    const cell = used[channels.indexOf(rec.channel)];

    const chips = document.createElement("div");
    chips.className = "chips";
    const count = rec.channels || this._ownCameras().length || 1;
    const chosen = this._chosenChannels();
    chips.hidden = chosen.length === 1;
    for (const channel of chosen.length ? chosen : Array.from({ length: count }, (_, n) => n + 1)) {
      chips.append(this._button("", this._label(channel),
        () => channel !== rec.channel && this._loadDay({ channel }),
        { on: channel === rec.channel, cls: "pill" }));
    }

    const nav = document.createElement("div");
    nav.className = "nav";
    const date = document.createElement("input");
    date.type = "date";
    date.style.colorScheme = this._hass.themes && this._hass.themes.darkMode ? "dark" : "light";
    date.value = rec.day || "";
    date.max = rec.today || "";
    date.setAttribute("aria-label", this._t("date"));
    date.addEventListener("change", () => date.value && this._loadDay({ day: date.value }));
    const next = this._button("mdi:chevron-right", this._t("next_day"),
      () => this._loadDay({ day: this._day(1) }), { text: false, cls: "round" });
    next.disabled = !rec.day || rec.day >= (rec.today || "");
    const prev = this._button("mdi:chevron-left", this._t("prev_day"),
      () => rec.day && this._loadDay({ day: this._day(-1) }), { text: false, cls: "round" });
    const gap = document.createElement("div");
    gap.className = "gap";
    const span = this._button("mdi:arrow-expand-horizontal",
      SPANS.find((entry) => entry.seconds === rec.span).label, () => {
        const index = SPANS.findIndex((entry) => entry.seconds === this._rec.span);
        this._setSpan(SPANS[(index + 1) % SPANS.length].seconds);
      }, { cls: "pill" });
    span.title = this._t("scale");
    span.setAttribute("aria-label", span.title);
    nav.append(prev, date, next, gap, span);

    const when = document.createElement("div");
    when.className = "when";
    const now = document.createElement("div");
    now.className = "now";
    const before = this._button(this._onCard() ? "mdi:skip-previous" : "mdi:account-arrow-left", this._t("person_prev"), () => this._jumpPerson(-1),
      { text: false, cls: "round" });
    const after = this._button(this._onCard() ? "mdi:skip-next" : "mdi:account-arrow-right", this._t("person_next"), () => this._jumpPerson(1),
      { text: false, cls: "round" });
    when.append(before, now, after);

    const timeline = document.createElement("div");
    timeline.className = "timeline";
    const scroll = document.createElement("div");
    scroll.className = "scroll";
    const padding = document.createElement("div");
    padding.className = "pad";
    const track = document.createElement("div");
    track.className = "track";
    padding.append(track);
    scroll.append(padding);
    const needle = document.createElement("div");
    needle.className = "needle";
    timeline.append(scroll, needle);

    const transport = document.createElement("div");
    transport.className = "transport";
    const left = document.createElement("div");
    left.className = "side";
    const right = document.createElement("div");
    right.className = "side end";
    const jump = (step) => this._playAt(Math.max(0, this._shownSecond() + step));
    const pause = this._button("mdi:pause", this._t("pause"), () => this._togglePause(),
      { text: false, cls: "round main" });
    const live = this._button("", this._t("live"), () => this._goLive(), { cls: "pill golive" });
    right.append(live);
    const rate = this._button("mdi:play-speed", "1x", () => {
      const rates = this._rates();
      this._setRate(rates[(rates.indexOf(this._rec.rate) + 1) % rates.length]);
    }, { cls: "pill" });
    rate.title = this._t("speed");
    rate.setAttribute("aria-label", rate.title);
    left.append(rate);
    transport.append(
      left,
      this._button("mdi:rewind-60", this._t("back_1m"), () => jump(-60), { text: false, cls: "round" }),
      pause,
      this._button("mdi:fast-forward-60", this._t("fwd_1m"), () => jump(60), { text: false, cls: "round" }),
      right);

    box.append(...(this._all ? [] : [chips]), nav, when, timeline, transport);
    this._parts = { cell, now, before, after, scroll, track, span, pause, live, rate };
    this._ticksKey = null;
    this._seeking = false;
    this._wireScroll(scroll);
    this._fillPlayer();
    this._drawBlocks();
    // Widths are only real once the browser has laid the new nodes out.
    requestAnimationFrame(() => {
      if (!this._parts || this._parts.scroll !== scroll) return;
      this._sizeTrack();
      this._follow();
    });
    if (!this._resize) {
      this._resize = new ResizeObserver(() => {
        if (!this._parts || this._seeking) return;
        const second = this._shownSecond();
        this._sizeTrack();
        this._ticksKey = null;
        this._scrollTo(second);
        this._drawTicks();
      });
    }
    this._resize.disconnect();
    this._resize.observe(scroll);
  }

  // Dragging the strip under the needle picks the moment; letting go plays from there.
  _wireScroll(scroll) {
    let settle = null;
    let held = false;
    let drag = null;
    const arm = () => {
      clearTimeout(settle);
      settle = setTimeout(() => {
        if (held || drag || !this.isConnected) return;
        if (!this._parts || this._parts.scroll !== scroll || !this._seeking) return;
        const second = this._center();
        this._seeking = false;
        this._playAt(second);
      }, 450);
    };
    scroll.addEventListener("scroll", () => {
      if (performance.now() < (this._autoUntil || 0)) return;
      // The event of our own scroll can come late on a busy phone, and a closing dialog
      // scrolls the strip to zero: neither is a drag, and each would start another video.
      if (!this._seeking && Math.abs(scroll.scrollLeft - this._autoLeft) < 2) return;
      if (!this.isConnected || !scroll.clientWidth) return;
      this._seeking = true;
      this._parts.now.textContent = clock(this._center());
      this._parts.live.classList.remove("on");
      this._drawTicks();
      arm();
    }, { passive: true });
    scroll.addEventListener("touchstart", () => { held = true; }, { passive: true });
    const lift = () => {
      held = false;
      if (this._seeking) arm();
    };
    scroll.addEventListener("touchend", lift, { passive: true });
    scroll.addEventListener("touchcancel", lift, { passive: true });
    // A finger scrolls the strip natively; a mouse needs the drag done by hand.
    scroll.addEventListener("pointerdown", (ev) => {
      if (ev.pointerType !== "mouse" || ev.button !== 0) return;
      drag = { x: ev.clientX, left: scroll.scrollLeft, moved: false };
      scroll.setPointerCapture(ev.pointerId);
      scroll.classList.add("drag");
    });
    scroll.addEventListener("pointermove", (ev) => {
      if (!drag) return;
      const delta = ev.clientX - drag.x;
      if (Math.abs(delta) > 3) drag.moved = true;
      if (drag.moved) {
        this._autoUntil = 0;
        scroll.scrollLeft = drag.left - delta;
      }
    });
    const release = (ev) => {
      if (!drag) return;
      const moved = drag.moved;
      drag = null;
      scroll.classList.remove("drag");
      this._autoUntil = 0;
      if (moved) {
        if (this._seeking) arm();
        return;
      }
      // A plain click brings that point under the needle.
      const box = scroll.getBoundingClientRect();
      scroll.scrollLeft += ev.clientX - (box.left + box.width / 2);
    };
    scroll.addEventListener("pointerup", release);
    scroll.addEventListener("pointercancel", release);
  }
}

// Every live picture of the dashboard, the ones inside nested shadow roots included.
function dashboardStreams() {
  const found = [];
  const walk = (root, inside) => {
    for (const el of root.querySelectorAll("*")) {
      if (inside && el.localName === "ha-camera-stream") found.push(el);
      else if (el.shadowRoot) walk(el.shadowRoot, inside || el.localName === "hui-root");
    }
  };
  walk(document, false);
  return found;
}

const PAUSED = new Map();
const PAUSERS = new Set();
let pauseTimer = null;

// Leaving the page is what makes Home Assistant's player close the connection, so the live
// picture is swapped for its last frame instead of only being paused.
function pauseStream(node) {
  const box = node.getBoundingClientRect();
  const video = findVideo(node);
  const still = document.createElement("canvas");
  const wide = video && video.videoWidth;
  still.style.cssText = `display:block;width:100%;height:${box.height}px;`;
  if (wide) {
    // The size on screen is enough: a 4K frame per camera would weigh on a phone.
    still.width = Math.min(wide, Math.round(box.width * (window.devicePixelRatio || 1))) || wide;
    still.height = Math.round(still.width * video.videoHeight / wide);
    still.style.objectFit = getComputedStyle(video).objectFit;
    try { still.getContext("2d").drawImage(video, 0, 0, still.width, still.height); } catch (_) { /* blank */ }
  }
  node.replaceWith(still);
  PAUSED.set(node, { still, css: node.style.cssText, width: box.width, height: box.height });
}

// The still stays in place until the camera is moving again.
function resumeStream(node, { still, css, width, height }) {
  if (!still.isConnected) return;
  node.style.cssText = `${css};position:absolute;visibility:hidden;width:${width}px;height:${height}px;`;
  still.before(node);
  const since = Date.now();
  const wait = setInterval(() => {
    const video = findVideo(node);
    const moving = video && video.readyState > 2 && video.currentTime > 0;
    if (!moving && Date.now() - since < 10000 && node.isConnected) return;
    clearInterval(wait);
    node.style.cssText = css;
    still.remove();
  }, 100);
  RESUMING.set(node, () => {
    clearInterval(wait);
    node.style.cssText = css;
    still.remove();
  });
}

const RESUMING = new Map();

// There is no single way to ask a video whether it carries sound.
function hasSound(video) {
  if (video.srcObject && video.srcObject.getAudioTracks) return video.srcObject.getAudioTracks().length > 0;
  return !!(video.mozHasAudio || video.webkitAudioDecodedByteCount ||
    (video.audioTracks && video.audioTracks.length));
}

function findVideo(root, tag = "VIDEO") {
  for (const el of (root.shadowRoot || root).querySelectorAll("*")) {
    if (el.tagName === tag) return el;
    const inner = el.shadowRoot && findVideo(el, tag);
    if (inner) return inner;
  }
  return null;
}

function syncPause() {
  if (PAUSERS.size) {
    for (const node of dashboardStreams()) {
      // Reopened before the picture was back: finish that swap, then start this one.
      if (RESUMING.has(node)) RESUMING.get(node)();
      RESUMING.delete(node);
      pauseStream(node);
    }
    // A camera that comes back, or a card drawn meanwhile, is paused too.
    if (!pauseTimer) pauseTimer = setInterval(syncPause, 2000);
    return;
  }
  clearInterval(pauseTimer);
  pauseTimer = null;
  const paused = [...PAUSED];
  PAUSED.clear();
  RESUMING.clear();
  for (const [node, kept] of paused) resumeStream(node, kept);
}

// Goes inside a dialog: the cameras of the dashboard behind it stop while it is open.
class IntelbrasDvrPause extends HTMLElement {
  setConfig() {
    // Nothing to show, but not `hidden`: Home Assistant takes hidden cards out of the page.
    this.style.display = "none";
  }

  connectedCallback() {
    PAUSERS.add(this);
    setTimeout(syncPause);
  }

  disconnectedCallback() {
    PAUSERS.delete(this);
    // Going from one dialog to another, or being moved, does not wake the cameras up.
    setTimeout(syncPause, 400);
  }

  getCardSize() {
    return 0;
  }
}

if (!customElements.get("intelbras-dvr-pause")) {
  customElements.define("intelbras-dvr-pause", IntelbrasDvrPause);
}

// The quality of the dashboard's cameras is a choice of this browser: a phone on mobile data
// and the tablet on the wall do not want the same. The pairs are kept with it, so that a
// dashboard already opens on the last choice instead of starting the heavy pictures first.
const QUALITY_KEY = "intelbras-dvr-quality";
const QUALITY_CARD = "hui-picture-glance-card";
const QUALITY = { low: false, pairs: {} };
try {
  const kept = JSON.parse(localStorage.getItem(QUALITY_KEY)) || {};
  QUALITY.low = kept.low === true;
  QUALITY.pairs = kept.pairs || {};
} catch (_) { /* no storage: high, as the dashboard was written */ }

function keepQuality() {
  try { localStorage.setItem(QUALITY_KEY, JSON.stringify(QUALITY)); } catch (_) { /* this visit only */ }
}

function atQuality(config) {
  const light = QUALITY.low && config && QUALITY.pairs[config.camera_image];
  return light ? { ...config, camera_image: light } : config;
}

// Only what the card draws changes; the configuration Home Assistant saves stays as written.
customElements.whenDefined(QUALITY_CARD).then(() => {
  const card = customElements.get(QUALITY_CARD).prototype;
  const original = card.setConfig;
  card.setConfig = function setConfig(config) {
    this._dvrWritten = config;
    return original.call(this, atQuality(config));
  };
});

function applyQuality(root = document) {
  for (const el of root.querySelectorAll("*")) {
    if (el.localName === QUALITY_CARD) {
      const written = el._dvrWritten || el._config;
      if (written && atQuality(written).camera_image !== el._config.camera_image) el.setConfig(written);
    } else if (el.shadowRoot) applyQuality(el.shadowRoot);
  }
}

class IntelbrasDvrQualityButton extends HTMLElement {
  connectedCallback() {
    if (!this.shadowRoot) this._draw();
    this.show();
  }

  _draw() {
    this.attachShadow({ mode: "open" }).innerHTML = `<style>
      button { all:unset; box-sizing:border-box; display:flex; align-items:center; justify-content:center;
        min-width:32px; height:28px; border-radius:14px; cursor:pointer;
        color:var(--secondary-text-color); --mdc-icon-size:20px; -webkit-tap-highlight-color:transparent }
      :host([bar]) button { width:48px; height:48px; border-radius:50%; color:inherit; --mdc-icon-size:24px }
      button:focus-visible { outline:2px solid var(--primary-color); outline-offset:-2px }
      @media (hover:hover) {
        button:hover { color:var(--primary-text-color) }
        :host([bar]) button:hover { color:inherit;
          background:color-mix(in srgb, currentColor 8%, transparent) }
      }
    </style><button type="button"><ha-icon></ha-icon></button>`;
    this.shadowRoot.querySelector("button").addEventListener("click", (event) => {
      event.stopPropagation();
      QUALITY.low = !QUALITY.low;
      keepQuality();
      applyQuality();
      this.show();
    });
  }

  show() {
    const button = this.shadowRoot && this.shadowRoot.querySelector("button");
    if (!button) return;
    const label = t(this.hass, QUALITY.low ? "grid_sd" : "grid_hd");
    button.title = label;
    button.setAttribute("aria-label", label);
    button.firstElementChild.icon = QUALITY.low ? "mdi:standard-definition" : "mdi:high-definition";
  }
}

// A badge for a heading card, with HD or SD. `place: toolbar` puts the button in the bar at the
// top instead. Home Assistant has no slot for that, so the button is slipped in beside its own;
// where that bar is not found, or is being used to edit, it stays in the heading.
class IntelbrasDvrQualityBadge extends HTMLElement {
  setConfig(config) {
    if (!config.cameras || typeof config.cameras !== "object") throw new Error("cameras: {high: low}");
    QUALITY.pairs = { ...QUALITY.pairs, ...config.cameras };
    keepQuality();
    this._toolbar = config.place === "toolbar";
    if (this.isConnected) this._place();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._button) return;
    const first = !this._button.hass;
    this._button.hass = hass;
    if (first) this._button.show();
  }

  connectedCallback() {
    if (!this._button) {
      this._button = document.createElement("intelbras-dvr-quality-button");
      this._button.hass = this._hass;
    }
    let root = this;
    while (root && root.localName !== "hui-root") root = root.getRootNode().host;
    this._root = root && root.shadowRoot;
    this._place();
    if (this._root) {
      // Entering or leaving the edit mode redraws the bar.
      this._watch = new MutationObserver(() => this._place());
      this._watch.observe(this._root, { childList: true, subtree: true });
    }
    setTimeout(applyQuality);
  }

  disconnectedCallback() {
    if (this._watch) this._watch.disconnect();
    this._button.remove();
  }

  _place() {
    if (!this._button) return;
    const bar = this._toolbar && this._root && !this._root.querySelector(".edit-mode") &&
      this._root.querySelector(".toolbar .action-items");
    const home = bar || this;
    if (this._button.parentNode !== home) {
      this._button.toggleAttribute("bar", !!bar);
      home.prepend(this._button);
    }
    // The empty badge would still take the gap between badges.
    const box = this.parentElement && this.parentElement.localName === "hui-heading-badge" ? this.parentElement : this;
    box.style.display = bar ? "none" : "";
  }
}

if (!customElements.get("intelbras-dvr-quality-badge")) {
  customElements.define("intelbras-dvr-quality-button", IntelbrasDvrQualityButton);
  customElements.define("intelbras-dvr-quality-badge", IntelbrasDvrQualityBadge);
}

customElements.define("intelbras-dvr-card", IntelbrasDvrCard);

window.customCards = window.customCards || [];
window.customCards.push({
  type: "intelbras-dvr-card",
  name: tn("card_name"),
  description: tn("card_desc"),
  preview: true,
});
