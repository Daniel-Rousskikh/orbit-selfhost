"""One bounded file operation below an explicitly granted directory."""
import os,sys,json,base64,hashlib,stat
MAX_SIZE=1024**4
CHUNK=1024**2

def identity(info):
    return {'dev': str(info.st_dev), 'ino': str(info.st_ino)}


def open_approved_root(root, expected=None):
    """Return an owned directory FD only after verifying the entire absolute path and identity."""
    if not os.path.isabs(root):
        raise ValueError('Choose an absolute root')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open('/', flags)
    try:
        for component in root.split('/'):
            if not component:
                continue
            if component in ('.', '..'):
                raise ValueError('Invalid root')
            child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        if expected is not None and identity(os.fstat(fd)) != expected:
            raise ValueError('Approved root changed; approve it again')
        return fd
    except BaseException:
        os.close(fd)
        raise


def main():
 r=json.load(sys.stdin);root=r['root'];parts=r.get('path','').split('/')
 if not os.path.isabs(root) or any(p in ('.','..') for p in parts) or r.get('path','').startswith('/') or '\x00' in r.get('path',''):raise ValueError('Invalid path')
 def fingerprint(s):return dict(identity(s),size=s.st_size,mtime=str(s.st_mtime_ns),ctime=str(s.st_ctime_ns))
 def regular(s):
  if not stat.S_ISREG(s.st_mode) or s.st_size>MAX_SIZE:raise ValueError('Choose a regular file up to 1 TiB')
 def unchanged(s):
  if r.get('fingerprint') and fingerprint(s)!=r['fingerprint']:raise ValueError('Source changed; start a new transfer')
  if r.get('identity') and identity(s)!=r['identity']:raise ValueError('Transfer temporary was replaced')
 def hash_file(f,length):
  h=hashlib.sha256();left=length
  while left:
   data=os.read(f,min(CHUNK,left))
   if not data:raise ValueError('File changed while hashing')
   h.update(data);left-=len(data)
  return h.hexdigest()
 fd=open_approved_root(root,r.get('rootIdentity'))
 try:
  parts=[p for p in parts if p]
  for part in parts[:-1]:
   child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd);os.close(fd);fd=child
  name=parts[-1] if parts else '.';op=r['op']
  if op=='list':
   d=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
   try:
    entries=[]
    for n in sorted(os.listdir(d))[:1000]:
     if n.startswith('.orbit-transfer-'):continue
     s=os.stat(n,dir_fd=d,follow_symlinks=False)
     entries.append({'name':n,'size':s.st_size,'directory':stat.S_ISDIR(s.st_mode),'symlink':stat.S_ISLNK(s.st_mode)})
    print(json.dumps({'entries':entries}))
   finally:os.close(d)
  elif op in ('stat','read','hash'):
   try:f=os.open(name,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW,dir_fd=fd)
   except FileNotFoundError:
    if op!='stat':raise
    print(json.dumps({'exists':False}));sys.exit(0)
   try:
    s=os.fstat(f);regular(s);unchanged(s);result={'exists':True,'size':s.st_size,'identity':identity(s),'fingerprint':fingerprint(s)}
    if op=='read':
     offset=r.get('offset',0)
     if not isinstance(offset,int) or offset<0 or offset>s.st_size:raise ValueError('Invalid offset')
     os.lseek(f,offset,os.SEEK_SET);result['data']=base64.b64encode(os.read(f,CHUNK)).decode()
    elif op=='hash':
     length=r.get('length',s.st_size)
     if not isinstance(length,int) or length<0 or length>s.st_size:raise ValueError('Invalid hash length')
     result['sha256']=hash_file(f,length)
    if fingerprint(os.fstat(f))!=fingerprint(s):raise ValueError('Source changed during the operation')
    print(json.dumps(result))
   finally:os.close(f)
  elif op=='write':
   if not name.startswith('.orbit-transfer-'):raise ValueError('Writes require a transfer temporary')
   data=base64.b64decode(r['data'],validate=True);offset=r['offset']
   if not isinstance(offset,int) or len(data)>CHUNK or offset<0 or offset+len(data)>MAX_SIZE:raise ValueError('File limit exceeded')
   flags=os.O_WRONLY|os.O_NOFOLLOW|(os.O_CREAT|os.O_EXCL if r.get('create',offset==0) else 0)
   f=os.open(name,flags,0o600,dir_fd=fd)
   try:
    s=os.fstat(f);regular(s);unchanged(s)
    if s.st_size!=offset:raise ValueError('Transfer offset differs')
    os.lseek(f,offset,os.SEEK_SET);written=0
    while written<len(data):written+=os.write(f,data[written:])
    os.fsync(f);result={'identity':identity(os.fstat(f)),'size':offset+len(data)}
   finally:os.close(f)
   print(json.dumps(result))
  elif op=='commit':
   dest=r['destination']
   if not name.startswith('.orbit-transfer-') or not dest or '/' in dest or dest in ('.','..') or '\x00' in dest:raise ValueError('Invalid destination')
   f=os.open(name,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW,dir_fd=fd)
   try:
    before=os.fstat(f);regular(before);unchanged(before)
    digest=hash_file(f,before.st_size)
    if fingerprint(os.fstat(f))!=fingerprint(before):raise ValueError('Transfer changed while verifying')
    if digest!=r['sha256'] or before.st_size!=r.get('size',before.st_size):raise ValueError('Checksum mismatch')
    named=os.stat(name,dir_fd=fd,follow_symlinks=False)
    if fingerprint(named)!=fingerprint(before):raise ValueError('Transfer temporary changed')
    # Atomic no-overwrite publication. The private temporary stays available until
    # the job record is durable, allowing recovery if the coordinator exits here.
    os.link(name,dest,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
    os.fsync(fd)
    print(json.dumps({'sha256':digest,'identity':identity(before)}))
   finally:os.close(f)
  elif op=='remove':
   if not name.startswith('.orbit-transfer-'):raise ValueError('Not a transfer temporary')
   try:
    s=os.stat(name,dir_fd=fd,follow_symlinks=False);unchanged(s);os.unlink(name,dir_fd=fd);os.fsync(fd)
   except FileNotFoundError:pass
   print('{}')
  else:raise ValueError('Unknown operation')
 finally:os.close(fd)

if __name__ == '__main__':
    try:main()
    except ValueError as error:print(json.dumps({'error':str(error)}))
    except FileExistsError:print(json.dumps({'error':'A file already exists at the destination'}))
    except FileNotFoundError:print(json.dumps({'error':'The file or folder is no longer available'}))
    except PermissionError:print(json.dumps({'error':'This computer cannot access the selected file or folder'}))
    except OSError as error:
     import errno
     message={errno.ELOOP:'Symbolic links are not allowed',errno.ENOSPC:'The destination is out of storage',errno.EDQUOT:'The destination storage quota is full',errno.EXDEV:'This destination does not support atomic file publication'}.get(error.errno,'The file operation could not be completed on this computer')
     print(json.dumps({'error':message}))
