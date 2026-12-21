/** Builders for generation-fenced client-to-server P2P control frames. */
/** Derive another record's pinned schema from the authenticated bootstrap. */
export function p2pSchema(bootstrap, name) {
    return { name, version: 0, digest: { ...bootstrap.schema.digest } };
}
/** Encode bounded opaque RTC JSON before it reaches the socket send queue. */
export function signalPayloadJson(kind, payload) {
    if (payload === undefined) {
        return undefined;
    }
    const encoded = JSON.stringify(payload);
    const characterLimit = kind === 'candidate' ? 4096 : 65536;
    if (encoded.length > characterLimit ||
        new TextEncoder().encode(encoded).byteLength > 65536) {
        throw new Error('P2P ' + kind + ' payload exceeds its wire bound');
    }
    return encoded;
}
/** Build the all-links-validated claim sent before the server start barrier. */
export function peerReadyFrame(bootstrap, peerHandles) {
    const ready = {
        schema: p2pSchema(bootstrap, 'mug.api-09.p2p-peer-ready'),
        room_handle: bootstrap.room_handle,
        negotiation_generation: bootstrap.negotiation_generation,
        validated_peer_handles: [...peerHandles].sort(),
    };
    return { type: 'p2p_peer_ready', ready };
}
/** Build one peer's final replica evidence claim. */
export function peerCompleteFrame(bootstrap, trajectoryDigest, frameCount) {
    const complete = {
        schema: p2pSchema(bootstrap, 'mug.api-09.p2p-peer-complete'),
        room_handle: bootstrap.room_handle,
        negotiation_generation: bootstrap.negotiation_generation,
        trajectory_digest: trajectoryDigest,
        frame_count: frameCount,
    };
    return { type: 'p2p_peer_complete', complete };
}
/** Build the designated owner's bounded capture submission. */
export function captureSubmissionFrame(bootstrap, trajectoryDigest, frameCount, payloadJson, payloadDigest) {
    if (payloadJson.length < 1 || payloadJson.length > 1048576) {
        throw new Error('P2P capture payload must contain at most 1048576 characters');
    }
    const submission = {
        schema: p2pSchema(bootstrap, 'mug.api-09.p2p-capture-submission'),
        room_handle: bootstrap.room_handle,
        negotiation_generation: bootstrap.negotiation_generation,
        trajectory_digest: trajectoryDigest,
        frame_count: frameCount,
        payload_json: payloadJson,
        payload_digest: payloadDigest,
    };
    return { type: 'p2p_capture_submission', submission };
}
