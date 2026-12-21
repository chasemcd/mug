/** The private ping/ack envelope that proves a negotiated channel is bidirectional. */
export function channelValidation() {
    return { nonce: null, messages: 0, pingSeen: false, acked: false, complete: false };
}
export function validationMessage(kind, roomHandle, generation, nonce) {
    return {
        type: 'mug_mesh_validation',
        kind,
        room_handle: roomHandle,
        negotiation_generation: generation,
        nonce,
    };
}
export function startChannelValidation(state, room, generation, nonce, send) {
    if (state.nonce !== null) {
        return;
    }
    state.nonce = nonce;
    send(JSON.stringify(validationMessage('ping', room, generation, nonce)));
}
export function acceptValidationMessage(state, data, room, generation, send) {
    if (state.complete) {
        return 'complete';
    }
    state.messages += 1;
    if (data.length > 1024 || state.messages > 8) {
        return 'exceeded';
    }
    const message = parseValidationMessage(data);
    if (message === null ||
        message.room_handle !== room ||
        message.negotiation_generation !== generation) {
        return 'pending';
    }
    if (message.kind === 'ping') {
        send(JSON.stringify(validationMessage('ack', room, generation, message.nonce)));
        state.pingSeen = true;
    }
    else if (message.nonce === state.nonce) {
        state.acked = true;
    }
    state.complete = state.pingSeen && state.acked;
    return state.complete ? 'complete' : 'pending';
}
function parseValidationMessage(data) {
    let value;
    try {
        value = JSON.parse(data);
    }
    catch {
        return null;
    }
    if (value === null || typeof value !== 'object' || Array.isArray(value)) {
        return null;
    }
    const item = value;
    if (Object.keys(item).length !== 5 ||
        item.type !== 'mug_mesh_validation' ||
        (item.kind !== 'ping' && item.kind !== 'ack') ||
        typeof item.room_handle !== 'string' ||
        !Number.isSafeInteger(item.negotiation_generation) ||
        typeof item.nonce !== 'string' ||
        item.nonce.length === 0) {
        return null;
    }
    return {
        type: 'mug_mesh_validation',
        kind: item.kind,
        room_handle: item.room_handle,
        negotiation_generation: item.negotiation_generation,
        nonce: item.nonce,
    };
}
