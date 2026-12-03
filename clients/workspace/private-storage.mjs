import {existsSync,lstatSync,mkdirSync,writeFileSync,renameSync,unlinkSync,openSync,closeSync,fsyncSync,fstatSync,constants} from 'node:fs';
import {dirname,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {execFileSync} from 'node:child_process';
import {randomUUID} from 'node:crypto';
export const windows=process.platform==='win32';
export const powershell=windows?resolve(process.env.SystemRoot||'C:\\Windows','System32/WindowsPowerShell/v1.0/powershell.exe'):null;
function acl(path,operation='inspect'){
  const args=['-NoLogo','-NoProfile','-NonInteractive','-File',fileURLToPath(new URL('./private-storage.ps1',import.meta.url)),'-Operation',operation,'-LiteralPath',resolve(path)];
  try{return JSON.parse(execFileSync(powershell,args,{windowsHide:true,encoding:'utf8',timeout:15000,maxBuffer:4096}));}catch{throw Error('Orbit storage must be private, locally owned and free of junctions.');}
}
export function assertPrivate(path,{directory=false,max=Infinity}={}){
  const s=lstatSync(path);
  if(s.isSymbolicLink()||!(directory?s.isDirectory():s.isFile())||s.size>max)throw Error('Orbit storage must be a private local '+(directory?'directory.':'file.'));
  if(windows)acl(path);else if(s.uid!==process.getuid()||s.mode&0o077)throw Error('Orbit storage must be private and owned by you.');
  return s;
}
export function ensurePrivateDirectory(path){
  if(windows){if(existsSync(path))assertPrivate(path,{directory:true});else acl(path,'directory');}else{
    mkdirSync(path,{recursive:true,mode:0o700});
    const fd=openSync(path,constants.O_RDONLY|constants.O_DIRECTORY|constants.O_NOFOLLOW);
    try{const s=fstatSync(fd);if(s.uid!==process.getuid()||s.mode&0o077)throw Error('Use a private directory owned by you (mode 0700) for Orbit storage.');}finally{closeSync(fd);}
    assertPrivate(path,{directory:true});
  }
}
function syncDirectory(path){
  // Win32 FlushFileBuffers does not support directory handles. Data itself is
  // fsynced before atomic rename; don't pretend Unix directory fsync succeeded.
  if(windows)return;
  const fd=openSync(path,'r');try{fsyncSync(fd);}finally{closeSync(fd);}
}
export function writePrivate(path,value){
  ensurePrivateDirectory(dirname(path));const temporary=path+'.'+randomUUID()+'.tmp';let fd;
  try{fd=openSync(temporary,'wx',0o600);if(windows)acl(temporary,'file');writeFileSync(fd,value);fsyncSync(fd);closeSync(fd);fd=undefined;if(windows)assertPrivate(temporary);renameSync(temporary,path);syncDirectory(dirname(path));}
  finally{if(fd!==undefined)closeSync(fd);try{unlinkSync(temporary);}catch{}}
}
