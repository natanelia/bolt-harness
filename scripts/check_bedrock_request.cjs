// Optional offline oracle for the synthetic profile in check_bedrock_login.py.
// Use an explicitly supplied SDK installation, without a network client.
'use strict';
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const assert = require('node:assert/strict');
const root = process.argv[2];
const packages = ['@aws-sdk/credential-provider-ini', '@smithy/core', '@smithy/signature-v4'];
const {fromIni} = require(join(root, packages[0]));
const {createRequire} = require('node:module');
const fromSdk = createRequire(join(root, '@smithy/core/package.json'));
const {Sha256Node} = fromSdk('@smithy/core/checksum');
const {SignatureV4} = require(join(root, packages[2]));

async function verify() {
  const input = JSON.parse(readFileSync(0, 'utf8'));
  const credentials = await fromIni({
    profile: 'work',
    filepath: join(process.env.HOME, '.aws/credentials'),
    configFilepath: join(process.env.HOME, '.aws/config'),
    ignoreCache: true
  })();
  assert(credentials.accessKeyId === 'ASIAEXAMPLEFORTESTS1');
  const signer = new SignatureV4({
    service: 'bedrock', region: 'eu-west-1', credentials, sha256: Sha256Node
  });
  const host = 'bedrock-runtime.eu-west-1.amazonaws.com';
  const stamp = input.date.replace(/^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)Z$/, '$1-$2-$3T$4:$5:$6Z');
  const {headers} = await signer.sign({
    method: 'POST', protocol: 'https:', hostname: host, path: input.path,
    headers: {host, 'content-type': input.contentType}, body: input.body
  }, {signingDate: new Date(stamp)});
  assert(headers['x-amz-date'] === input.date);
  assert(headers['x-amz-security-token'] === input.token);
  assert(headers['x-amz-content-sha256'] === input.hash);
  assert(headers.authorization === input.authorization);
  return Object.fromEntries(packages.map(name => [name, require(join(root, name, 'package.json')).version]));
}

verify().then(versions => console.log(JSON.stringify(versions))).catch(() => {
  console.error('AWS SDK sign-in or signature comparison failed');
  process.exitCode = 1;
});
