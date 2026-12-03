"""Typed Windows file operations, with locked directory ancestors and no reparses.

NTFS/ReFS local paths only. Open handles deny delete/write sharing for the
operation, so a junction/rename race cannot move a validated ancestor. A commit
links the already verified open file with FileLinkInformation, never by re-opening
its name; no-overwrite semantics retain resumable temporary files.
"""
import os, sys, json, base64, hashlib, stat, re, ctypes, ntpath
from ctypes import wintypes as W
import msvcrt
K=ctypes.WinDLL('kernel32',use_last_error=True)
N=ctypes.WinDLL('ntdll')
A=ctypes.WinDLL('advapi32',use_last_error=True)
A.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes=[W.LPCWSTR,W.DWORD,ctypes.POINTER(W.LPVOID),W.LPVOID];A.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype=W.BOOL
K.LocalFree.argtypes=[W.LPVOID];K.LocalFree.restype=W.LPVOID
K.CreateFileW.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,W.LPVOID,W.DWORD,W.DWORD,W.HANDLE];K.CreateFileW.restype=W.HANDLE
K.CloseHandle.argtypes=[W.HANDLE];K.CloseHandle.restype=W.BOOL
K.GetFileInformationByHandleEx.argtypes=[W.HANDLE,ctypes.c_int,W.LPVOID,W.DWORD];K.GetFileInformationByHandleEx.restype=W.BOOL
K.SetFileInformationByHandle.argtypes=[W.HANDLE,ctypes.c_int,W.LPVOID,W.DWORD];K.SetFileInformationByHandle.restype=W.BOOL
N.NtSetInformationFile.argtypes=[W.HANDLE,W.LPVOID,W.LPVOID,W.ULONG,ctypes.c_int];N.NtSetInformationFile.restype=W.LONG
N.RtlNtStatusToDosError.argtypes=[W.LONG];N.RtlNtStatusToDosError.restype=W.ULONG
MAX_SIZE=1024**4;CHUNK=1024**2;INVALID=ctypes.c_void_p(-1).value
class SecurityAttributes(ctypes.Structure):_fields_=[('length',W.DWORD),('descriptor',W.LPVOID),('inherit',W.BOOL)]
class AttributeTag(ctypes.Structure):_fields_=[('attributes',W.DWORD),('tag',W.DWORD)]
class LinkInfo(ctypes.Structure):_fields_=[('replace',W.DWORD),('root',W.HANDLE),('length',W.DWORD),('name',W.WCHAR*1)]
class IoStatus(ctypes.Structure):_fields_=[('status',ctypes.c_void_p),('information',ctypes.c_size_t)]

def component(value):
 if not isinstance(value,str) or not value or value in ('.','..') or value[-1] in '. ' or any(ord(c)<32 or c in '<>:"/\\|?*' for c in value) or re.fullmatch(r'(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?',value):raise ValueError('Unsupported Windows file name')
 return value

def open_handle(path,directory=False,write=False,create=False,delete=False):
 access=0x80000000 | (0x40000000 if write else 0) | (0x10000 if delete else 0)
 # Only readers may coexist. Keep every ancestor handle alive until completion.
 descriptor=W.LPVOID();security=None
 if create:
  if not A.ConvertStringSecurityDescriptorToSecurityDescriptorW('D:P(A;;FA;;;OW)(A;;FA;;;SY)(A;;FA;;;BA)',1,ctypes.byref(descriptor),None):raise ctypes.WinError(ctypes.get_last_error())
  security=SecurityAttributes(ctypes.sizeof(SecurityAttributes),descriptor,False)
 try:handle=K.CreateFileW(path,access,1,ctypes.byref(security) if security else None,1 if create else 3,0x00200000 | (0x02000000 if directory else 0),None)
 finally:
  if descriptor:K.LocalFree(descriptor)
 if handle==INVALID:raise ctypes.WinError(ctypes.get_last_error())
 info=AttributeTag()
 try:
  if not K.GetFileInformationByHandleEx(handle,9,ctypes.byref(info),ctypes.sizeof(info)):raise ctypes.WinError(ctypes.get_last_error())
  if info.attributes&0x400:raise ValueError('Junctions and reparse points are not allowed')
  if bool(info.attributes&0x10)!=directory:raise ValueError('Choose a directory' if directory else 'Choose a regular file')
  return handle
 except:K.CloseHandle(handle);raise

def main():
 r=json.loads(sys.stdin.buffer.read().decode('utf-8'));root=r['root'];relative=r.get('path','')
 if not isinstance(root,str) or not re.match(r'^[A-Za-z]:[\\/]',root) or root.startswith(('\\\\','//')):raise ValueError('Choose a local Windows drive folder')
 root=ntpath.normpath(root)
 rootparts=root[3:].split('\\') if len(root)>3 else []
 for p in rootparts:component(p)
 if not isinstance(relative,str) or relative.startswith('/') or '\\' in relative:raise ValueError('Invalid relative path')
 parts=[] if relative=='' else relative.split('/')
 for p in parts:component(p)
 handles=[];current=root[:3];f=None
 def identity(s):return {'dev':str(s.st_dev),'ino':str(s.st_ino)}
 def fingerprint(s):return dict(identity(s),size=s.st_size,mtime=str(s.st_mtime_ns),ctime=str(s.st_ctime_ns))
 def regular(s):
  if not stat.S_ISREG(s.st_mode) or s.st_size>MAX_SIZE:raise ValueError('Choose a regular file up to 1 TiB')
 def unchanged(s):
  if r.get('fingerprint') and fingerprint(s)!=r['fingerprint']:raise ValueError('Source changed; start a new transfer')
  if r.get('identity') and identity(s)!=r['identity']:raise ValueError('Transfer temporary was replaced')
 def hash_file(fd,length):
  h=hashlib.sha256()
  while length:
   data=os.read(fd,min(CHUNK,length))
   if not data:raise ValueError('File changed while hashing')
   h.update(data);length-=len(data)
  return h.hexdigest()
 try:
  handles.append(open_handle(current,directory=True))
  for part in rootparts:
   current=ntpath.join(current,part);handles.append(open_handle(current,directory=True))
  # Agent grants bind the physical root, not merely its spelling.
  rootstat=os.stat(root,follow_symlinks=False)
  if r.get('rootIdentity') and identity(rootstat)!=r['rootIdentity']:raise ValueError('Approved root changed; approve it again')
  if r['op']=='root-info':return {'identity':identity(rootstat)}
  for part in parts[:-1]:
   current=ntpath.join(current,part);handles.append(open_handle(current,directory=True))
  name=parts[-1] if parts else '';path=ntpath.join(current,name);op=r['op']
  if op=='list':
   if name:handles.append(open_handle(path,directory=True))
   entries=[]
   for n in sorted(os.listdir(path))[:1000]:
    if n.startswith('.orbit-transfer-'):continue
    s=os.stat(ntpath.join(path,n),follow_symlinks=False)
    entries.append({'name':n,'size':s.st_size,'directory':stat.S_ISDIR(s.st_mode),'symlink':bool(s.st_file_attributes&0x400)})
   return {'entries':entries}
  if not name:raise ValueError('Choose a file')
  if op=='remove' and not name.startswith('.orbit-transfer-'):raise ValueError('Not a transfer temporary')
  if op=='write':
   if not name.startswith('.orbit-transfer-'):raise ValueError('Writes require a transfer temporary')
   data=base64.b64decode(r['data'],validate=True);offset=r['offset']
   if type(offset)!=int or len(data)>CHUNK or offset<0 or offset+len(data)>MAX_SIZE:raise ValueError('File limit exceeded')
  try:h=open_handle(path,write=op=='write',create=op=='write' and r.get('create',offset==0),delete=op=='remove')
  except FileNotFoundError:
   if op=='stat':return {'exists':False}
   if op=='remove':return {}
   raise
  f=msvcrt.open_osfhandle(h,os.O_BINARY|(os.O_RDWR if op=='write' else os.O_RDONLY))
  s=os.fstat(f);regular(s);unchanged(s)
  if op in ('stat','read','hash'):
   result={'exists':True,'size':s.st_size,'identity':identity(s),'fingerprint':fingerprint(s)}
   if op=='read':
    offset=r.get('offset',0)
    if type(offset)!=int or offset<0 or offset>s.st_size:raise ValueError('Invalid offset')
    os.lseek(f,offset,0);result['data']=base64.b64encode(os.read(f,CHUNK)).decode()
   if op=='hash':
    length=r.get('length',s.st_size)
    if type(length)!=int or length<0 or length>s.st_size:raise ValueError('Invalid hash length')
    result['sha256']=hash_file(f,length)
   if fingerprint(os.fstat(f))!=fingerprint(s):raise ValueError('Source changed during operation')
   return result
  if op=='write':
   if s.st_nlink!=1:raise ValueError('A writable transfer temporary must have exactly one link')
   if s.st_size!=offset:raise ValueError('Transfer offset differs')
   os.lseek(f,offset,0);written=0
   while written<len(data):written+=os.write(f,data[written:])
   os.fsync(f);return {'identity':identity(os.fstat(f)),'size':offset+len(data)}
  if op=='commit':
   dest=component(r['destination'])
   if not name.startswith('.orbit-transfer-'):raise ValueError('Invalid transfer temporary')
   digest=hash_file(f,s.st_size)
   if fingerprint(os.fstat(f))!=fingerprint(s) or digest!=r['sha256'] or s.st_size!=r.get('size',s.st_size):raise ValueError('Checksum mismatch or transfer changed')
   encoded=dest.encode('utf-16-le');size=max(ctypes.sizeof(LinkInfo),LinkInfo.name.offset+len(encoded));buf=ctypes.create_string_buffer(size);info=LinkInfo.from_buffer(buf);info.replace=0;info.root=None;info.length=len(encoded);ctypes.memmove(ctypes.addressof(buf)+LinkInfo.name.offset,encoded,len(encoded));io=IoStatus()
   status=N.NtSetInformationFile(h,ctypes.byref(io),buf,size,11)
   if status<0:raise ctypes.WinError(N.RtlNtStatusToDosError(status))
   return {'sha256':digest,'identity':identity(s)}
  if op=='remove':
   delete=ctypes.c_ubyte(1)
   if not K.SetFileInformationByHandle(h,4,ctypes.byref(delete),1):raise ctypes.WinError(ctypes.get_last_error())
   return {}
  raise ValueError('Unknown operation')
 finally:
  if f is not None:os.close(f)
  for handle in reversed(handles):K.CloseHandle(handle)

if __name__=='__main__':
 try:print(json.dumps(main(),allow_nan=False))
 except ValueError as e:print(json.dumps({'error':str(e)}))
 except FileExistsError:print(json.dumps({'error':'A file already exists at the destination'}))
 except FileNotFoundError:print(json.dumps({'error':'The file or folder is no longer available'}))
 except OSError:print(json.dumps({'error':'The selected file or folder is unavailable, in use, or does not support safe Windows transfers'}))
