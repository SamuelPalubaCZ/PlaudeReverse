"""Isolated, reviewed parser fragments only. Pass a directory containing owner/repo trees."""
import sys, hashlib, struct
from dataclasses import dataclass
from pathlib import Path
def load(path, spans, digest):
    lines=(Path(sys.argv[1])/path).read_text().splitlines()
    part='\n'.join('\n'.join(lines[i-1:j]) for i,j in spans)
    if hashlib.sha256(part.encode()).hexdigest()!=digest:
        raise ValueError('Source revision mismatch')
    local={'struct':struct,'dataclass':dataclass,'__name__':__name__}
    exec(compile(part,path,'exec'),local)
    return local
nu=load('Nurozen/plaudio/plaudio/protocol.py',[(23, 24), (58, 59), (62, 63), (79, 104)],'5fc8883afe866e189789a082970d83b7a5c9aab5f275d0c0b65122cbb0b6528c')
vk=load('vkotios/plaud-local-assistant/src/localplaud/ble/protocol.py',[(37, 59)],'49fe5c1836673cea99fbb0140e32f600d8e127c5d43e295c17e32de765cd141a')
mr=load('jeanmartina/meeting-rec-studio/src/meeting_rec/plaud_ble_worker.py',[(42, 51)],'83b085fed238a657c01147784ac1b0263e07886953bc0373a3ce58e72dce060d')
sample=bytes([93,0,2,115,3,4,86,6,1,1,8,136,48,0,0,0,0,0,0,68,22,0,4,1])
for b in (sample,sample[:22],sample[:6]+bytes(4)+sample[10:]):
    a=nu['parse_advertisement'](b)
    assert a==nu['parse_advertisement'](b[2:])
    v=vk['parse_note_pro_advertisement'](b)
    m=mr['note_pro_details']({93:b[2:]})
    assert a.project==v.project==883
    assert a.serial==v.serial==m['serial'] and a.serial.startswith('883')
    assert a.protocol_version==v.protocol_version==m['protocol']==22
    assert not hasattr(a,'firmware') and not hasattr(v,'firmware') and 'firmware' not in m
    print('OK',len(b),a.project,a.protocol_version)
