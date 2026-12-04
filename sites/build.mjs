import {build} from 'esbuild';
import {cp,mkdir,readFile,writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import path from 'node:path';

const root = fileURLToPath(new URL('../', import.meta.url));
const dist = path.join(root,'dist');
const manifest = JSON.parse(await readFile(path.join(root,'.openai/hosting.json'),'utf8'));
if (!manifest.project_id || manifest.static) throw new Error('Set the Sites project ID in the Worker hosting manifest');
manifest.d1 = 'DB';
await mkdir(path.join(dist,'.openai'),{recursive:true});
await writeFile(path.join(dist,'.openai/hosting.json'),JSON.stringify(manifest,null,2)+'\n');
await cp(path.join(root,'drizzle'),path.join(dist,'.openai','drizzle'),{recursive:true});
await build({entryPoints:[path.join(root,'sites/worker/index.mjs')],bundle:true,
  format:'esm',platform:'browser',loader:{'.html':'text'},outfile:path.join(dist,'server/index.js')});
