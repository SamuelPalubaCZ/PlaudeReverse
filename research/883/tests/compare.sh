# Sourced by run.sh in the temporary build environment.
R=audiobridge-ai/recdock/plaud-web/src
mkdir "$tmp/variants"
python3 - "$tmp" <<'PY'
import sys,pathlib
root=pathlib.Path(sys.argv[1])
b=(root/'sample.ogg').read_bytes()
p=0
pages=[]
while p<len(b):
    assert b[p:p+4]==b'OggS'
    n=b[p+26]
    end=p+27+n+sum(b[p+27:p+27+n])
    pages.append(b[p:end])
    p=end
assert p==len(b) and len(pages)>=5 and pages[-1][5]&4
variants=dict(full=b,cut=b[:-13],missingEnd=b''.join(pages[:-1]),
    gap=b''.join(pages[:3]+pages[4:]),duplicate=b''.join(pages[:3]+pages[2:]),
    changed=b[:-1]+bytes([b[-1]^1]))
for name,data in variants.items():
    (root/'variants'/(name+'.ogg')).write_bytes(data)
PY
files=("$tmp/variants/"*.ogg)
java -cp "$tmp/classes:jars/*" Compare883Kt "${files[@]}"
cat > "$tmp/main.swift" <<'SWIFT'
import Foundation
for path in CommandLine.arguments.dropFirst() {
    let url = URL(fileURLWithPath:path)
    let bytes = try Data(contentsOf:url)
    let verdict = (try? OggValidator.duration(of:bytes)) == nil ? "rejected" : "accepted"
    print("Bridge",url.lastPathComponent,verdict)
}
SWIFT
swiftc "$P/"{OggValidator,Data+LittleEndian,ProtocolError}.swift "$tmp/main.swift" -o "$tmp/compare"
"$tmp/compare" "${files[@]}"
node --experimental-strip-types --input-type=module - "$R/audio/ogg.ts" "${files[@]}" <<'JS'
import fs from 'node:fs'
import path from 'node:path'
import {pathToFileURL} from 'node:url'
const {playableRecording}=await import(pathToFileURL(process.argv[2]))
for(const file of process.argv.slice(3)){
  console.log("RecDock",path.basename(file),playableRecording(new Uint8Array(fs.readFileSync(file)),{sessionId:1}).format)
}
JS
{
  echo 'import struct,sys,pathlib,subprocess'
  echo 'from dataclasses import dataclass'
  sed -n '34,35p;46,50p;76,135p' Nurozen/plaudio/plaudio/audio.py
  cat <<'PY'
for name in sys.argv[1:]:
    path=pathlib.Path(name)
    try:
        validate_ogg(path.read_bytes(),1)
        result='accepted'
    except AudioError:
        result='rejected'
    print('Plaudio',path.name,result)
    if path.stem in ('full','gap','missingEnd'):
        pcm=subprocess.check_output(['ffmpeg','-v','error','-i',name,'-ar','16000','-ac','1','-f','s16le','-'])
        print('FFmpeg',path.name,len(pcm)//2,'samples')
PY
} > "$tmp/media.py"
python3 "$tmp/media.py" "${files[@]}"
