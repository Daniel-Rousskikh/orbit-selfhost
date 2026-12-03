"""Identify outputs explicitly; never restore onto a newly changed default."""
import json
import re
import subprocess
import sys


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.PIPE, timeout=8)


def main():
    request = json.load(sys.stdin)
    expected, muted = request.get('output'), request.get('muted')
    if sys.platform == 'darwin':
        import ctypes as C
        class Address(C.Structure):
            _fields_ = [('selector', C.c_uint32), ('scope', C.c_uint32), ('element', C.c_uint32)]
        def four(s): return int.from_bytes(s.encode(), 'big')
        ca = C.CDLL('/System/Library/Frameworks/CoreAudio.framework/CoreAudio')
        cf = C.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        ca.AudioObjectGetPropertyData.argtypes = [C.c_uint32, C.POINTER(Address), C.c_uint32, C.c_void_p, C.POINTER(C.c_uint32), C.c_void_p]
        ca.AudioObjectGetPropertyData.restype = C.c_int32
        ca.AudioObjectGetPropertyDataSize.argtypes = [C.c_uint32, C.POINTER(Address), C.c_uint32, C.c_void_p, C.POINTER(C.c_uint32)]
        ca.AudioObjectGetPropertyDataSize.restype = C.c_int32
        ca.AudioObjectSetPropertyData.argtypes = [C.c_uint32, C.POINTER(Address), C.c_uint32, C.c_void_p, C.c_uint32, C.c_void_p]
        ca.AudioObjectSetPropertyData.restype = C.c_int32
        cf.CFStringGetCString.argtypes = [C.c_void_p, C.c_char_p, C.c_long, C.c_uint32]
        cf.CFStringGetCString.restype = C.c_bool
        cf.CFRelease.argtypes = [C.c_void_p]
        def get(device, selector, typ=C.c_uint32, scope='glob'):
            addr = Address(four(selector), four(scope), 0)
            value, size = typ(), C.c_uint32(C.sizeof(typ))
            if ca.AudioObjectGetPropertyData(device, C.byref(addr), 0, None, C.byref(size), C.byref(value)):
                raise RuntimeError('This output does not expose the requested audio control')
            return value.value
        def array(device, selector, scope='glob'):
            addr, size = Address(four(selector), four(scope), 0), C.c_uint32()
            if ca.AudioObjectGetPropertyDataSize(device, C.byref(addr), 0, None, C.byref(size)) or size.value > 65536:
                raise RuntimeError('Audio outputs are unavailable')
            values = (C.c_uint32 * (size.value // 4))()
            if ca.AudioObjectGetPropertyData(device, C.byref(addr), 0, None, C.byref(size), values):
                raise RuntimeError('Audio outputs changed. Please refresh them.')
            return list(values)
        def string(device, selector):
            value, buf = get(device, selector, C.c_void_p), C.create_string_buffer(2048)
            try:
                if not cf.CFStringGetCString(value, buf, len(buf), 0x08000100):
                    raise RuntimeError('Cannot identify output')
                return buf.value.decode()
            finally: cf.CFRelease(value)
        def describe(device):
            return {'id': device, 'uid': string(device, 'uid '), 'name': string(device, 'lnam')[:160], 'platform': 'darwin', 'virtual': get(device, 'tran') in (four('virt'), four('grup'))}
        default_id = get(1, 'dOut')
        if request.get('list') is True:
            outputs = []
            for ident in array(1, 'dev#')[:128]:
                try:
                    if not array(ident, 'stm#', 'outp'): continue
                    output = describe(ident)
                    output['default'] = ident == default_id
                    try: output['muted'], output['controllable'] = bool(get(ident, 'mute', scope='outp')), True
                    except RuntimeError: output['controllable'] = False
                    outputs.append(output)
                except RuntimeError: continue
            print(json.dumps({'outputs': outputs}))
            return
        device = int(expected['id']) if expected else default_id
        output = describe(device)
        if expected and (expected.get('uid') != output['uid'] or expected.get('platform') != 'darwin'):
            raise RuntimeError('The original output changed or disconnected. Restore remains pending.')
        if isinstance(muted, bool):
            value, addr = C.c_uint32(int(muted)), Address(four('mute'), four('outp'), 0)
            if ca.AudioObjectSetPropertyData(device, C.byref(addr), 0, None, C.sizeof(value), C.byref(value)):
                raise RuntimeError('This output does not support mute control')
        status = bool(get(device, 'mute', scope='outp'))
    elif sys.platform == 'linux':
        graph = json.loads(run('pw-dump'))
        core = next(x['info'] for x in graph if x.get('type') == 'PipeWire:Interface:Core')
        instance = str(core['cookie']) + ':' + open('/proc/sys/kernel/random/boot_id').read().strip()
        def describe(target):
            info = run('wpctl', 'inspect', str(target))
            ident, serial = re.search(r'^id (\d+),', info), re.search(r'object.serial = "([^\"]+)"', info)
            if not ident or not serial or not re.search(r'media.class = "Audio/Sink"', info):
                raise RuntimeError('Cannot identify audio output')
            description = re.search(r'node.description = "([^\"]+)"', info)
            return {'id': int(ident[1]), 'uid': serial[1], 'platform': 'linux', 'instance': instance,
                    'virtual': bool(re.search(r'node.virtual\s*=\s*"true"|factory.name\s*=\s*"support.null-audio-sink"', info)),
                    'name': description[1][:160] if description else 'Audio output'}
        if request.get('list') is True:
            outputs = []
            try: default_id = describe('@DEFAULT_AUDIO_SINK@')['id']
            except RuntimeError: default_id = None
            for item in graph:
                if item.get('type') != 'PipeWire:Interface:Node' or item.get('info', {}).get('props', {}).get('media.class') != 'Audio/Sink': continue
                try:
                    output = describe(item['id'])
                    output.update(default=output['id'] == default_id, controllable=True, muted='[MUTED]' in run('wpctl', 'get-volume', str(output['id'])))
                    outputs.append(output)
                except (RuntimeError, subprocess.SubprocessError): continue
                if len(outputs) >= 128: break
            print(json.dumps({'outputs': outputs}))
            return
        output = describe(int(expected['id']) if expected else '@DEFAULT_AUDIO_SINK@')
        if expected and any(expected.get(k) != output[k] for k in ('id', 'uid', 'platform', 'instance')):
            raise RuntimeError('The original output changed or disconnected. Restore remains pending.')
        if isinstance(muted, bool): run('wpctl', 'set-mute', str(output['id']), '1' if muted else '0')
        status = '[MUTED]' in run('wpctl', 'get-volume', str(output['id']))
    else:
        raise RuntimeError('Audio controls currently support Mac and Linux.')
    print(json.dumps({'muted': status, 'output': output}))


try:
    main()
except RuntimeError as error:
    print(json.dumps({'error': str(error)}))
except Exception:
    print(json.dumps({'error': 'This computer’s audio output is unavailable. Check its sound settings.'}))
