/** Coordinate authenticated socket controls around one browser WebRTC mesh. */
import { PeerMesh } from './p2p.js';
import { captureSubmissionFrame, peerCompleteFrame, peerReadyFrame, } from './p2pOutbound.js';
/** Own the current bootstrap attempt and fence every callback to its socket. */
export class P2PEdge {
    constructor(config) {
        this.config = config;
        this.attempt = null;
        this.stopped = false;
    }
    receive(frame, control) {
        if (this.stopped) {
            return;
        }
        switch (frame.type) {
            case 'p2p_bootstrap':
                this.begin(frame.bootstrap, control);
                break;
            case 'p2p_signal_delivery':
                this.signal(frame.signal, control);
                break;
            case 'p2p_signal_ack':
                this.signalAck(frame.ack, control);
                break;
            case 'p2p_mesh_start':
                this.start(frame.start, control);
                break;
            case 'p2p_mesh_abort':
                this.abort(frame.abort, control);
                break;
            case 'p2p_mesh_finish':
                this.finish(frame.finish, control);
                break;
        }
    }
    disconnect(socketEpoch) {
        var _a;
        const attempt = this.attempt;
        if (attempt === null || attempt.control.socketEpoch !== socketEpoch) {
            return;
        }
        (_a = attempt.mesh) === null || _a === void 0 ? void 0 : _a.close();
        this.attempt = null;
        attempt.executor.onConnectionLost(socketEpoch);
    }
    stop() {
        var _a, _b;
        if (this.stopped) {
            return;
        }
        this.stopped = true;
        (_b = (_a = this.attempt) === null || _a === void 0 ? void 0 : _a.mesh) === null || _b === void 0 ? void 0 : _b.close();
        this.attempt = null;
    }
    begin(bootstrap, control) {
        var _a, _b;
        (_b = (_a = this.attempt) === null || _a === void 0 ? void 0 : _a.mesh) === null || _b === void 0 ? void 0 : _b.close();
        const attempt = {
            bootstrap,
            control,
            executor: this.config.newExecutor(),
            mesh: null,
            channels: null,
            handoff: null,
            pendingSignals: [],
            pendingAcks: [],
            started: false,
        };
        this.attempt = attempt;
        void this.prepare(attempt);
    }
    async prepare(attempt) {
        var _a;
        try {
            const factory = await this.config.prepareConnections(attempt.bootstrap);
            if (!this.isCurrent(attempt)) {
                (_a = factory.release) === null || _a === void 0 ? void 0 : _a.call(factory);
                return;
            }
            const mesh = new PeerMesh({
                bootstrap: attempt.bootstrap,
                socketEpoch: attempt.control.socketEpoch,
                createPeerConnection: factory,
                sendSignal: (frame, epoch) => epoch === attempt.control.socketEpoch
                    ? attempt.control.send(frame)
                    : Promise.resolve(false),
                nextRequestId: this.config.nextRequestId,
                setTimer: this.config.setTimer,
                clearTimer: this.config.clearTimer,
                onFailure: (error) => this.fail(attempt, error),
            });
            attempt.mesh = mesh;
            const opening = mesh.open();
            await this.drain(attempt);
            const channels = await opening;
            await this.ready(attempt, channels);
        }
        catch (error) {
            this.fail(attempt, asError(error));
        }
    }
    async drain(attempt) {
        if (attempt.mesh === null) {
            return;
        }
        for (const signal of attempt.pendingSignals.splice(0)) {
            await attempt.mesh.receiveSignal(signal, attempt.control.socketEpoch);
        }
        for (const ack of attempt.pendingAcks.splice(0)) {
            attempt.mesh.receiveSignalAck(ack, attempt.control.socketEpoch);
        }
    }
    async ready(attempt, channels) {
        var _a;
        if (!this.isCurrent(attempt)) {
            (_a = attempt.mesh) === null || _a === void 0 ? void 0 : _a.close();
            return;
        }
        attempt.channels = channels;
        const handoff = this.handoff(attempt, channels);
        attempt.handoff = handoff;
        // The executor takes the channels before this peer reports readiness, so by
        // the time any peer can start, every peer is already listening.
        attempt.executor.onMeshReady(attempt.bootstrap, handoff);
        const sent = await attempt.control.send(peerReadyFrame(attempt.bootstrap, [...channels.keys()]));
        if (!sent || !this.isCurrent(attempt)) {
            this.fail(attempt, new Error('stale socket refused P2P readiness'));
            return;
        }
    }
    handoff(attempt, channels) {
        return {
            bootstrap: attempt.bootstrap,
            channels,
            complete: (digest, frames) => {
                if (!attempt.started) {
                    return Promise.reject(new Error('P2P mesh has not started'));
                }
                return this.sendCurrent(attempt, peerCompleteFrame(attempt.bootstrap, digest, frames));
            },
            submitCapture: (digest, frames, payload, payloadDigest) => {
                if (!attempt.started) {
                    return Promise.reject(new Error('P2P mesh has not started'));
                }
                if (attempt.bootstrap.local_peer_handle !==
                    attempt.bootstrap.capture_owner_handle) {
                    return Promise.reject(new Error('only the capture owner may submit capture'));
                }
                return this.sendCurrent(attempt, captureSubmissionFrame(attempt.bootstrap, digest, frames, payload, payloadDigest));
            },
        };
    }
    signal(signal, control) {
        const attempt = this.currentFor(signal, control);
        if (attempt === null) {
            return;
        }
        if (attempt.mesh === null) {
            if (attempt.pendingSignals.length >= 64) {
                this.fail(attempt, new Error('too many P2P signals arrived before ICE setup'));
                return;
            }
            attempt.pendingSignals.push(signal);
        }
        else {
            void attempt.mesh.receiveSignal(signal, control.socketEpoch);
        }
    }
    signalAck(ack, control) {
        const attempt = this.attempt;
        if (attempt === null || attempt.control.socketEpoch !== control.socketEpoch) {
            return;
        }
        if (attempt.mesh === null) {
            if (attempt.pendingAcks.length >= 64) {
                this.fail(attempt, new Error('too many P2P acknowledgments arrived before ICE setup'));
                return;
            }
            attempt.pendingAcks.push(ack);
        }
        else {
            attempt.mesh.receiveSignalAck(ack, control.socketEpoch);
        }
    }
    start(start, control) {
        const attempt = this.currentFor(start, control);
        if (attempt === null || attempt.started) {
            return;
        }
        if (attempt.handoff === null ||
            start.capture_owner_handle !== attempt.bootstrap.capture_owner_handle) {
            this.fail(attempt, new Error('P2P start arrived before validated readiness'));
            return;
        }
        attempt.started = true;
        attempt.executor.onMeshStart(start, attempt.handoff);
    }
    abort(abort, control) {
        var _a;
        const attempt = this.currentFor(abort, control);
        if (attempt === null) {
            return;
        }
        (_a = attempt.mesh) === null || _a === void 0 ? void 0 : _a.close();
        this.attempt = null;
        attempt.executor.onMeshAbort(abort);
    }
    finish(finish, control) {
        var _a;
        const attempt = this.currentFor(finish, control);
        if (attempt === null || !attempt.started) {
            return;
        }
        (_a = attempt.mesh) === null || _a === void 0 ? void 0 : _a.close();
        this.attempt = null;
        attempt.executor.onMeshFinish(finish);
    }
    currentFor(boundary, control) {
        const attempt = this.attempt;
        if (attempt === null ||
            attempt.control.socketEpoch !== control.socketEpoch ||
            attempt.bootstrap.room_handle !== boundary.room_handle) {
            return null;
        }
        if (attempt.bootstrap.negotiation_generation !==
            boundary.negotiation_generation) {
            this.fail(attempt, new Error('stale P2P negotiation generation'));
            return null;
        }
        return attempt;
    }
    sendCurrent(attempt, frame) {
        return this.isCurrent(attempt)
            ? attempt.control.send(frame)
            : Promise.resolve(false);
    }
    isCurrent(attempt) {
        return !this.stopped && this.attempt === attempt;
    }
    fail(attempt, error) {
        var _a;
        if (!this.isCurrent(attempt)) {
            return;
        }
        (_a = attempt.mesh) === null || _a === void 0 ? void 0 : _a.close();
        this.attempt = null;
        attempt.control.close();
        attempt.executor.onConnectionLost(attempt.control.socketEpoch);
        this.config.onError(error.message);
    }
}
function asError(value) {
    return value instanceof Error ? value : new Error(String(value));
}
