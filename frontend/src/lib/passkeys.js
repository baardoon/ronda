// The fingerprint, face or PIN of this device instead of the password.
import { api, t } from './app.svelte.js';

const text = (buffer) => btoa(String.fromCharCode(...new Uint8Array(buffer))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
const bytes = (encoded) => Uint8Array.from(atob(encoded.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));

// Browsers only allow them over HTTPS and with a name: never with an address.
export const possible = isSecureContext && 'PublicKeyCredential' in window && !/^[\d.]+$|:/.test(location.hostname);

async function ask(what) {
  try { return await what(); } catch (e) {
    throw { text: t(e.name === 'InvalidStateError' ? 'passkey_known' : e.name === 'NotAllowedError' ? 'passkey_cancelled' : 'passkey_failed') };
  }
}

export async function add(name, password, code) {
  const made = await api('POST', '/passkeys/start', { password, code });
  const { response } = await ask(() => navigator.credentials.create({ publicKey: {
    challenge: bytes(made.challenge), rp: { name: location.hostname, id: location.hostname },
    user: { id: bytes(made.user), name: made.name, displayName: made.name },
    pubKeyCredParams: made.algorithms.map((alg) => ({ type: 'public-key', alg })),
    excludeCredentials: made.known.map((id) => ({ type: 'public-key', id: bytes(id) })),
    authenticatorSelection: { residentKey: 'required', requireResidentKey: true, userVerification: 'required' },
  } }));
  const key = response.getPublicKey?.();
  if (!key) throw { text: t('passkey_failed') };
  await api('POST', '/passkeys', { name, client_data: text(response.clientDataJSON), device_data: text(response.getAuthenticatorData()), public: text(key) });
}

export async function enter() {
  const { challenge } = await api('POST', '/passkeys/challenge');
  const { rawId, response } = await ask(() => navigator.credentials.get({ publicKey: { challenge: bytes(challenge), rpId: location.hostname, userVerification: 'required' } }));
  await api('POST', '/passkeys/login', { id: text(rawId), client_data: text(response.clientDataJSON),
    device_data: text(response.authenticatorData), signature: text(response.signature) });
}
