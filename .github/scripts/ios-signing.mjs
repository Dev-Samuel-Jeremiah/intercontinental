// App Store signing for the "iPhone app" workflow, with no Mac and no registered iPhone.
//
// With the App Store Connect API key (secrets ASC_KEY_ID, ASC_ISSUER_ID, ASC_KEY_P8) it asks Apple for an
// Apple Distribution certificate (from a key made on the runner) and an App Store provisioning profile.
// The profile is named "GitHub CI <certificate id>". When the next build starts, the earlier
// certificates and profiles are removed, after Apple has finished processing the upload they signed.
// Revoking them does not touch builds already in TestFlight or on the App Store.
//
//   node ios-signing.mjs create <csr.pem> <bundle id> <out dir>   → out dir: dist.cer, app.mobileprovision, info.env
//   node ios-signing.mjs tidy [hours]                              → removes CI certificates older than [hours] (default 2)
//   node ios-signing.mjs check <bundle id>                         → read only: is the key accepted, the app registered?
import crypto from 'node:crypto';
import fs from 'node:fs';

const API = 'https://api.appstoreconnect.apple.com/v1';
const PREFIX = 'GitHub CI ';
const { ASC_KEY_ID, ASC_ISSUER_ID, ASC_KEY_P8 } = process.env;

function token() {
  const b64u = (v) => Buffer.from(v).toString('base64url');
  const now = Math.floor(Date.now() / 1000);
  const head = b64u(JSON.stringify({ alg: 'ES256', kid: ASC_KEY_ID, typ: 'JWT' }));
  const body = b64u(JSON.stringify({ iss: ASC_ISSUER_ID, iat: now, exp: now + 900, aud: 'appstoreconnect-v1' }));
  const sig = crypto.sign('sha256', Buffer.from(`${head}.${body}`),
    { key: crypto.createPrivateKey(ASC_KEY_P8), dsaEncoding: 'ieee-p1363' });
  return `${head}.${body}.${b64u(sig)}`;
}

async function api(method, path, payload) {
  const res = await fetch(API + path, {
    method,
    headers: { Authorization: `Bearer ${token()}`, 'Content-Type': 'application/json' },
    body: payload ? JSON.stringify(payload) : undefined,
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : {};
  if (!res.ok) {
    const why = (data.errors || []).map((e) => `${e.title}: ${e.detail}`).join(' | ') || text;
    const err = new Error(`${method} ${path.split('?')[0]} → ${res.status} ${why}`);
    err.status = res.status;
    throw err;
  }
  return data;
}

// The CI certificates still alive, oldest first: [{certId, profileId, ageHours}]
async function ciCertificates() {
  const profiles = (await api('GET', '/profiles?limit=200&fields[profiles]=name')).data
    .filter((p) => p.attributes.name.startsWith(PREFIX));
  const certs = new Map((await api('GET', '/certificates?limit=200&filter[certificateType]=DISTRIBUTION')).data
    .map((c) => [c.id, c]));
  const found = profiles.map((p) => {
    const certId = p.attributes.name.slice(PREFIX.length).trim();
    const cert = certs.get(certId);
    // A certificate lasts one year, so its age is a year minus the time left.
    const ageHours = cert ? (365 * 24) - (new Date(cert.attributes.expirationDate) - Date.now()) / 3.6e6 : Infinity;
    return { certId, profileId: p.id, ageHours, alive: !!cert };
  });
  return found.sort((a, b) => b.ageHours - a.ageHours);
}

async function remove(item) {
  await api('DELETE', `/profiles/${item.profileId}`).catch((e) => console.log(`::warning::${e.message}`));
  if (item.alive) {
    await api('DELETE', `/certificates/${item.certId}`).catch((e) => console.log(`::warning::${e.message}`));
  }
  console.log(`Removed CI certificate ${item.certId} (${Number.isFinite(item.ageHours) ? item.ageHours.toFixed(1) + ' h old' : 'already gone'})`);
}

async function tidy(minHours) {
  for (const item of await ciCertificates()) {
    if (item.ageHours >= minHours) await remove(item);
  }
}

async function create(csrPath, bundle, dir) {
  const csrContent = fs.readFileSync(csrPath, 'utf8');
  const newCert = () => api('POST', '/certificates',
    { data: { type: 'certificates', attributes: { certificateType: 'DISTRIBUTION', csrContent } } });
  let cert;
  try {
    cert = await newCert();
  } catch (e) {
    if (e.status !== 409) throw e;
    // Apple allows only a few distribution certificates: free the CI ones and try once more.
    console.log(`::warning::${e.message}. Removing earlier CI certificates and trying again.`);
    for (const item of await ciCertificates()) await remove(item);
    try {
      cert = await newCert();
    } catch (e2) {
      throw new Error(`${e2.message}. Apple's limit on distribution certificates is reached. At developer.apple.com → `
        + 'Certificates, revoke the Apple Distribution certificates you no longer use, then run the build again.');
    }
  }
  const certId = cert.data.id;
  fs.writeFileSync(`${dir}/dist.cer`, Buffer.from(cert.data.attributes.certificateContent, 'base64'));

  const ids = (await api('GET', `/bundleIds?filter[identifier]=${encodeURIComponent(bundle)}&limit=200`)).data;
  const bundleId = ids.find((b) => b.attributes.identifier === bundle);
  if (!bundleId) {
    throw new Error(`The bundle ID ${bundle} is not registered. Register it at developer.apple.com → Identifiers.`);
  }
  const name = PREFIX + certId;
  const profile = await api('POST', '/profiles', {
    data: {
      type: 'profiles',
      attributes: { name, profileType: 'IOS_APP_STORE' },
      relationships: {
        bundleId: { data: { type: 'bundleIds', id: bundleId.id } },
        certificates: { data: [{ type: 'certificates', id: certId }] },
      },
    },
  });
  fs.writeFileSync(`${dir}/app.mobileprovision`, Buffer.from(profile.data.attributes.profileContent, 'base64'));
  fs.writeFileSync(`${dir}/info.env`,
    `CERT_ID=${certId}\nPROFILE_ID=${profile.data.id}\nPROFILE_NAME=${name}\nPROFILE_UUID=${profile.data.attributes.uuid}\n`);
  console.log(`Certificate ${certId} and profile "${name}" ready`);
}

async function check(bundle) {
  const ids = (await api('GET', `/bundleIds?filter[identifier]=${encodeURIComponent(bundle)}&limit=200`)).data;
  const b = ids.find((x) => x.attributes.identifier === bundle);
  console.log(`API key accepted. Bundle ID ${bundle}: ${b ? `registered (${b.attributes.platform})` : 'NOT registered'}`);
  const certs = (await api('GET', '/certificates?limit=200&filter[certificateType]=DISTRIBUTION')).data;
  console.log(`Distribution certificates: ${certs.length}`);
  for (const c of certs) console.log(`  ${c.id}  ${c.attributes.name}  expires ${c.attributes.expirationDate}`);
  const ci = await ciCertificates();
  console.log(`CI certificates: ${ci.length}`);
  const apps = (await api('GET', `/apps?filter[bundleId]=${encodeURIComponent(bundle)}`)).data;
  console.log(`App Store Connect app: ${apps.length ? `${apps[0].attributes.name} (${apps[0].id})` : 'none'}`);
}

const [cmd, ...args] = process.argv.slice(2);
try {
  if (!ASC_KEY_ID || !ASC_ISSUER_ID || !ASC_KEY_P8) throw new Error('ASC_KEY_ID, ASC_ISSUER_ID and ASC_KEY_P8 are needed');
  if (cmd === 'create') await create(...args);
  else if (cmd === 'check') await check(...args);
  else if (cmd === 'tidy') await tidy(Number(args[0] ?? 2));
  else throw new Error(`unknown command ${cmd}`);
} catch (e) {
  console.log(`::error::${e.message}`);
  process.exit(1);
}
