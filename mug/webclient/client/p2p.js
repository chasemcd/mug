/** Own one browser WebRTC mesh, its generation fence, and its teardown. */
import { p2pSchema, signalPayloadJson } from './p2pOutbound.js';
import { parseRtcSignalPayload, } from './p2pRtc.js';
import { acceptValidationMessage, channelValidation, startChannelValidation, } from './p2pValidation.js';
export class PeerMesh {
    constructor(config) {
        this.config = config;
        this.legs = new Map();
        this.pendingRequests = new Set();
        this.timeout = null;
        this.started = false;
        this.settled = false;
        this.closed = false;
        this.readyPromise = new Promise((resolve, reject) => {
            this.resolveReady = resolve;
            this.rejectReady = reject;
        });
    }
    /** Open and validate every server-assigned pairwise channel. */
    open() {
        if (this.started) {
            return this.readyPromise;
        }
        this.started = true;
        try {
            for (const peer of this.config.bootstrap.peers) {
                this.createLeg(peer.peer_handle, peer.role);
                if (this.closed) {
                    return this.readyPromise;
                }
            }
            this.timeout = this.config.setTimer(() => this.fail(new Error('P2P mesh validation timed out')), this.config.bootstrap.validation_timeout_ms);
            for (const leg of this.legs.values()) {
                if (leg.role === 'offerer') {
                    void this.offer(leg).catch((error) => this.fail(asError(error)));
                }
            }
        }
        catch (error) {
            this.fail(asError(error));
        }
        return this.readyPromise;
    }
    /** Apply one authenticated server-stamped relay delivery. */
    async receiveSignal(signal, socketEpoch) {
        if (!this.isCurrent(signal.room_handle, signal.negotiation_generation, socketEpoch)) {
            this.fail(new Error('stale P2P signal delivery'));
            return;
        }
        const leg = this.legs.get(signal.source_peer_handle);
        if (leg === undefined || this.closed) {
            this.fail(new Error('P2P signal came from an unknown peer'));
            return;
        }
        try {
            if (signal.signal_kind === 'offer') {
                await this.receiveOffer(leg, parseRtcSignalPayload(signal));
            }
            else if (signal.signal_kind === 'answer') {
                await this.receiveAnswer(leg, parseRtcSignalPayload(signal));
            }
            else if (signal.signal_kind === 'candidate') {
                await this.receiveCandidate(leg, parseRtcSignalPayload(signal));
            }
            else {
                await this.receiveCandidate(leg, null);
            }
        }
        catch (error) {
            this.fail(asError(error));
        }
    }
    /** Observe relay acceptance; a rejected signal invalidates the whole mesh. */
    receiveSignalAck(ack, socketEpoch) {
        if (socketEpoch !== this.config.socketEpoch || this.closed) {
            return;
        }
        if (!this.pendingRequests.delete(ack.request_id)) {
            return;
        }
        if (ack.status === 'rejected') {
            this.fail(new Error('P2P signal rejected: ' + ack.error_code));
        }
    }
    /** Close every partial or open leg. Safe to call more than once. */
    close(reason = new Error('P2P mesh closed')) {
        var _a, _b, _c;
        if (this.closed) {
            return;
        }
        const rejectPending = this.started && !this.settled;
        this.settled = true;
        this.closed = true;
        if (this.timeout !== null) {
            this.config.clearTimer(this.timeout);
            this.timeout = null;
        }
        for (const leg of this.legs.values()) {
            (_a = leg.channel) === null || _a === void 0 ? void 0 : _a.close();
            leg.connection.close();
        }
        (_c = (_b = this.config.createPeerConnection).release) === null || _c === void 0 ? void 0 : _c.call(_b);
        this.pendingRequests.clear();
        if (rejectPending) {
            this.rejectReady(reason);
        }
    }
    createLeg(peerHandle, role) {
        const connection = this.config.createPeerConnection(peerHandle, this.config.bootstrap);
        const leg = {
            peerHandle,
            role,
            connection,
            channel: null,
            localDescriptionSent: false,
            remoteDescriptionSet: false,
            descriptionReceived: false,
            endOfCandidatesSent: false,
            pendingLocal: [],
            pendingRemote: [],
            validation: channelValidation(),
            validated: false,
        };
        this.legs.set(peerHandle, leg);
        connection.onIceCandidate((candidate) => this.localCandidate(leg, candidate));
        connection.onConnectionStateChange(() => this.connectionChanged(leg));
        connection.onDataChannel((channel) => {
            if (leg.role !== 'answerer') {
                this.fail(new Error('offerer received an unexpected data channel'));
            }
            else {
                this.bindChannel(leg, channel);
            }
        });
        this.connectionChanged(leg);
        if (role === 'offerer') {
            const channel = connection.createDataChannel(this.config.bootstrap.data_channel.label, { ordered: false, maxRetransmits: 0 });
            this.bindChannel(leg, channel);
        }
    }
    bindChannel(leg, channel) {
        if (this.closed) {
            channel.close();
            return;
        }
        if (leg.channel !== null) {
            channel.close();
            this.fail(new Error('peer created more than one mesh data channel'));
            return;
        }
        if (channel.label !== this.config.bootstrap.data_channel.label ||
            channel.ordered !== false ||
            channel.maxRetransmits !== 0) {
            channel.close();
            this.fail(new Error('peer created a non-conforming mesh data channel'));
            return;
        }
        leg.channel = channel;
        channel.onOpen(() => this.channelOpened(leg));
        channel.onMessage((data) => this.channelMessage(leg, data));
        channel.onClose(() => this.channelFailed(leg, 'closed'));
        channel.onError(() => this.channelFailed(leg, 'failed'));
        if (channel.readyState === 'open') {
            this.channelOpened(leg);
        }
        else if (channel.readyState === 'closed') {
            this.channelFailed(leg, 'closed');
        }
    }
    async offer(leg) {
        const description = await leg.connection.createOffer();
        await leg.connection.setLocalDescription(description);
        await this.send(leg, 'offer', description);
        leg.localDescriptionSent = true;
        await this.flushLocal(leg);
    }
    async receiveOffer(leg, description) {
        if (leg.role !== 'answerer' || leg.descriptionReceived) {
            throw new Error('unexpected P2P offer');
        }
        leg.descriptionReceived = true;
        await this.setRemote(leg, description);
        const answer = await leg.connection.createAnswer();
        await leg.connection.setLocalDescription(answer);
        await this.send(leg, 'answer', answer);
        leg.localDescriptionSent = true;
        await this.flushLocal(leg);
    }
    async receiveAnswer(leg, description) {
        if (leg.role !== 'offerer' || leg.descriptionReceived) {
            throw new Error('unexpected P2P answer');
        }
        leg.descriptionReceived = true;
        await this.setRemote(leg, description);
    }
    async setRemote(leg, description) {
        await leg.connection.setRemoteDescription(description);
        leg.remoteDescriptionSet = true;
        const pending = leg.pendingRemote.splice(0);
        for (const candidate of pending) {
            await leg.connection.addIceCandidate(candidate);
        }
    }
    async receiveCandidate(leg, candidate) {
        if (leg.remoteDescriptionSet) {
            await leg.connection.addIceCandidate(candidate);
        }
        else {
            if (leg.pendingRemote.length >= 64) {
                throw new Error('too many remote ICE candidates arrived before SDP');
            }
            leg.pendingRemote.push(candidate);
        }
    }
    localCandidate(leg, candidate) {
        if (this.closed || (candidate === null && leg.endOfCandidatesSent)) {
            return;
        }
        const item = candidate === null
            ? { kind: 'end_of_candidates' }
            : { kind: 'candidate', payload: candidate };
        if (candidate === null) {
            leg.endOfCandidatesSent = true;
        }
        if (!leg.localDescriptionSent) {
            if (leg.pendingLocal.length >= 64) {
                this.fail(new Error('local RTC emitted too many ICE candidates before SDP'));
                return;
            }
            leg.pendingLocal.push(item);
            return;
        }
        void this.send(leg, item.kind, item.payload).catch((error) => this.fail(asError(error)));
    }
    async flushLocal(leg) {
        const pending = leg.pendingLocal.splice(0);
        for (const item of pending) {
            await this.send(leg, item.kind, item.payload);
        }
    }
    async send(leg, kind, payload) {
        if (this.closed) {
            throw new Error('P2P mesh is closed');
        }
        const requestId = this.config.nextRequestId();
        if (this.pendingRequests.size >= 256) {
            throw new Error('too many unacknowledged P2P signals');
        }
        const payloadJson = signalPayloadJson(kind, payload);
        const signal = {
            schema: p2pSchema(this.config.bootstrap, 'mug.api-09.p2p-signal'),
            request_id: requestId,
            room_handle: this.config.bootstrap.room_handle,
            target_peer_handle: leg.peerHandle,
            negotiation_generation: this.config.bootstrap.negotiation_generation,
            signal_kind: kind,
            ...(payloadJson === undefined ? {} : { payload_json: payloadJson }),
        };
        this.pendingRequests.add(requestId);
        const sent = await this.config.sendSignal({ type: 'p2p_signal', signal }, this.config.socketEpoch);
        if (!sent) {
            this.pendingRequests.delete(requestId);
            throw new Error('stale socket refused a P2P signal');
        }
    }
    channelOpened(leg) {
        if (this.closed || leg.channel === null) {
            return;
        }
        startChannelValidation(leg.validation, this.config.bootstrap.room_handle, this.config.bootstrap.negotiation_generation, this.config.nextRequestId(), (data) => { var _a; return (_a = leg.channel) === null || _a === void 0 ? void 0 : _a.send(data); });
    }
    channelMessage(leg, data) {
        if (this.closed) {
            return;
        }
        if (leg.validated) {
            return;
        }
        if (typeof data !== 'string') {
            this.fail(new Error('P2P channel validation requires text frames'));
            return;
        }
        const result = acceptValidationMessage(leg.validation, data, this.config.bootstrap.room_handle, this.config.bootstrap.negotiation_generation, (reply) => { var _a; return (_a = leg.channel) === null || _a === void 0 ? void 0 : _a.send(reply); });
        if (result === 'exceeded') {
            this.fail(new Error('P2P channel validation traffic exceeded its bound'));
            return;
        }
        if (result === 'complete') {
            leg.validated = true;
            this.finishIfReady();
        }
    }
    finishIfReady() {
        if (this.settled || [...this.legs.values()].some((leg) => !leg.validated)) {
            return;
        }
        const channels = new Map();
        for (const [peer, leg] of this.legs) {
            if (leg.channel === null || leg.channel.readyState !== 'open') {
                return;
            }
            channels.set(peer, leg.channel);
        }
        this.settled = true;
        if (this.timeout !== null) {
            this.config.clearTimer(this.timeout);
            this.timeout = null;
        }
        this.resolveReady(channels);
    }
    connectionChanged(leg) {
        // Not 'disconnected': a connection often comes back from that by itself, and the
        // browser reports 'failed' when it does not.
        if (['closed', 'failed'].includes(leg.connection.connectionState)) {
            this.fail(new Error('P2P connection ' + leg.connection.connectionState));
        }
    }
    channelFailed(leg, state) {
        if (!this.closed) {
            this.fail(new Error('P2P channel to ' + leg.peerHandle + ' ' + state));
        }
    }
    isCurrent(room, generation, epoch) {
        return (room === this.config.bootstrap.room_handle &&
            generation === this.config.bootstrap.negotiation_generation &&
            epoch === this.config.socketEpoch);
    }
    fail(error) {
        if (this.closed) {
            return;
        }
        this.close(error);
        this.config.onFailure(error);
    }
}
function asError(value) {
    return value instanceof Error ? value : new Error(String(value));
}
