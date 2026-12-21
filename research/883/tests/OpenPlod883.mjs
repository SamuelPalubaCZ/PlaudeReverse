// Run only against the reviewed revision from the report. Extract only its standalone parser.
import { readFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import assert from 'node:assert/strict';
const source = readFileSync(process.argv[2], 'utf8');
const parser = source.match(/^export function parseNoteProAdvertisement\([^]*?^\}/m)?.[0];
assert.ok(parser);
const {parseNoteProAdvertisement: parse} = await import('data:text/javascript,' + encodeURIComponent(stripTypeScriptTypes(parser)));
const sample = Uint8Array.from([93,0,2,115,3,4,86,6,1,1,8,136,48,0,0,0,0,0,0,68,22,0,4,1]);
const data = parse(sample);
assert.equal(data.project,883);
assert.equal(data.protocolVersion,22);
assert.equal(data.encrypted,true);
assert.deepEqual(parse(sample.slice(0,22)),data);
assert.deepEqual(parse(sample.slice().fill(0,6,10)),data);
console.log(data.project,data.protocolVersion,data.encrypted,'firmware' in data);
