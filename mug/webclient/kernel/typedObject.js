/**
 * The typed-object envelope and the schema reference.
 *
 * A `TypedObject` wraps a data object with the `SchemaRef` that names its schema.
 * It carries a command payload, an accepted receipt result, and a domain-error
 * detail. The data has no domain meaning until a reader resolves the referenced
 * schema and validates the data against it (second-stage validation); the guard
 * here only checks the envelope shape, exactly as the Python `TypedObject` model
 * does at the structural layer.
 */
import { isSchemaName, isSha256Hex } from './scalars.js';
function isDigest(value) {
    if (typeof value !== 'object' || value === null) {
        return false;
    }
    const digest = value;
    return (digest.algorithm === 'sha-256' &&
        typeof digest.hex === 'string' &&
        isSha256Hex(digest.hex));
}
function isSafeInteger(value) {
    return (typeof value === 'number' &&
        Number.isInteger(value) &&
        value >= 0 &&
        value <= 9007199254740991);
}
/** Report whether a value is a well-formed schema reference. */
export function isSchemaRef(value) {
    if (typeof value !== 'object' || value === null) {
        return false;
    }
    const ref = value;
    return (typeof ref.name === 'string' &&
        isSchemaName(ref.name) &&
        isSafeInteger(ref.version) &&
        isDigest(ref.digest));
}
/**
 * Report whether a value is a well-formed typed-object envelope.
 *
 * It checks the envelope shape only -- a valid schema reference and a plain data
 * object of at most 256 members. It does not resolve the schema or validate the
 * data against it; that is the reader's second stage.
 */
export function isTypedObject(value) {
    if (typeof value !== 'object' || value === null) {
        return false;
    }
    const object = value;
    if (!isSchemaRef(object.schema)) {
        return false;
    }
    if (typeof object.data !== 'object' ||
        object.data === null ||
        Array.isArray(object.data)) {
        return false;
    }
    return Object.keys(object.data).length <= 256;
}
