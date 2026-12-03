import {resolve} from 'node:path';
import {homedir} from 'node:os';
import {windows,powershell} from './private-storage.mjs';
export const sshExecutable=windows?resolve(process.env.SystemRoot||'C:\\Windows','System32/OpenSSH/ssh.exe'):'/usr/bin/ssh';
const windowsTerminalInit="Import-Module ($PSHOME+'\\Modules\\Microsoft.PowerShell.Management\\Microsoft.PowerShell.Management.psd1') -ErrorAction Stop; Import-Module ($PSHOME+'\\Modules\\Microsoft.PowerShell.Utility\\Microsoft.PowerShell.Utility.psd1') -ErrorAction Stop";
export function terminalRuntime(){return {command:windows?powershell:process.env.SHELL||'/bin/sh',args:windows?['-NoLogo','-NoProfile','-NoExit','-Command',windowsTerminalInit]:['-l'],cwd:homedir()};}
export function commandRuntime(command){return windows?[powershell,['-NoLogo','-NoProfile','-NonInteractive','-Command',command]]:['/bin/sh',['-c',command]];}
export function pythonExecutable(){return process.env.ORBIT_WORKSPACE_PYTHON || (windows ? 'python' : 'python3');}

export function terminalEnvironment(){
 if(!windows)return {...process.env};
 // Use the OS profile and the standard Windows PowerShell module paths.
 const names=['SystemRoot','SystemDrive','WINDIR','COMSPEC','OS','PATHEXT','APPDATA','LOCALAPPDATA','ProgramFiles','ProgramFiles(x86)','ProgramW6432','CommonProgramFiles','CommonProgramFiles(x86)','CommonProgramW6432','USERNAME','USERDOMAIN','USERDOMAIN_ROAMINGPROFILE','HOMEDRIVE','HOMEPATH','TEMP','TMP','PATH'];
 const values={};for(const name of names){const key=Object.keys(process.env).find(k=>k.toLowerCase()===name.toLowerCase());if(key&&process.env[key])values[name]=process.env[key];}
 const modules=[resolve(homedir(),'Documents/WindowsPowerShell/Modules'),resolve(values.ProgramFiles||'C:\\Program Files','WindowsPowerShell/Modules'),resolve(values.SystemRoot||'C:\\Windows','System32/WindowsPowerShell/v1.0/Modules')].join(';');
 return {...values,USERPROFILE:homedir(),HOME:homedir(),TERM:'xterm-256color',PSModulePath:modules};
}
