"""Supervise one SSH command; close its process group if its control channel ends."""
import sys,json,subprocess,os,signal,threading,time
r=json.loads(sys.stdin.buffer.readline(3*1024*1024));p=subprocess.Popen(['/bin/sh','-lc',r['command']],stdin=subprocess.PIPE,start_new_session=True)
def stop():
 try:os.killpg(p.pid,signal.SIGTERM)
 except ProcessLookupError:return
 time.sleep(.25)
 try:os.killpg(p.pid,signal.SIGKILL)
 except ProcessLookupError:pass
for sig in (signal.SIGHUP,signal.SIGTERM):
 signal.signal(sig,lambda signum,frame:(stop(),sys.exit(128+signum)))
def control():
 try:os.read(0,1)
 finally:stop()
threading.Thread(target=control,daemon=True).start()
try:
 p.stdin.write(r.get('input','').encode());p.stdin.close();code=p.wait()
finally:stop()
sys.exit(code)
