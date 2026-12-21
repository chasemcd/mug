/**
 * The participant client surface.
 *
 * This barrel re-exports the client core -- the wire minter, the session, the
 * driver, the renderer, and the activity types -- for a test or an embedder. It
 * does not import `bootstrap`, which reaches for the browser globals and starts
 * the client as a side effect; the `index.html` shell loads that module directly.
 */
export { buildCommand, uuid7, idempotencyKey, instant, base64url, DEMO_INTENT, } from './wire.js';
export { ParticipantSession } from './session.js';
export { ParticipantClient } from './client.js';
export { startDebug, debugIfServed } from './debug.js';
export { PeerMesh } from './p2p.js';
export { P2PEdge } from './p2pEdge.js';
export { createMeshExecutor, meshRunConfig, preloadMeshRuntime } from './p2pGame.js';
export { browserPeerConnectionFactory, fetchBrowserPeerConnectionFactory, } from './p2pRtc.js';
export { captureSubmissionFrame, peerCompleteFrame, peerReadyFrame, } from './p2pOutbound.js';
export { isP2PInboundType, parseP2PInboundFrame } from './p2pWire.js';
export { createRenderer } from './renderer.js';
export { LoadedAssets, browserDecoder } from './assets.js';
export { preloadBrowserGame, playBrowserEpisode } from './browserGame.js';
export { renderChat, renderForm, renderContent, renderComplete } from './ui.js';
