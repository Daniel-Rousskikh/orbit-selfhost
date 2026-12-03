param([Parameter(Mandatory=$true)][ValidateSet('inspect','directory','file')][string]$Operation,[Parameter(Mandatory=$true)][string]$LiteralPath)
$ErrorActionPreference='Stop'
try {
  $path=[IO.Path]::GetFullPath($LiteralPath)
  if ($path.StartsWith('\\') -or $path.Substring(2).Contains(':')) { throw 'Local storage is required' }
  $owner=[Security.Principal.WindowsIdentity]::GetCurrent().User
  $allowed=@($owner.Value,'S-1-5-18','S-1-5-32-544')
  $current=[IO.Path]::GetPathRoot($path)
  foreach($part in $path.Substring($current.Length).Split('\')) {
    if (!$part) { continue }
    $current=Join-Path $current $part
    if (Test-Path -LiteralPath $current) {
      $item=Get-Item -Force -LiteralPath $current
      if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Reparse points are not private storage' }
    }
  }
  if ($Operation -eq 'directory') {
    if (!(Test-Path -LiteralPath $path)) {
      $acl=New-Object Security.AccessControl.DirectorySecurity
      $acl.SetOwner($owner)
      $acl.SetAccessRuleProtection($true,$false)
      foreach($sid in $allowed) {
        $id=New-Object Security.Principal.SecurityIdentifier($sid)
        $rule=New-Object Security.AccessControl.FileSystemAccessRule($id,'FullControl','ContainerInherit,ObjectInherit','None','Allow')
        $acl.AddAccessRule($rule)
      }
      # .NET Framework creates the directory with the requested DACL before
      # anything sensitive is written into it.
      [IO.Directory]::CreateDirectory($path,$acl) | Out-Null
    }
  }
  if ($Operation -eq 'file') {
    # Only a newly created empty temporary is initialized here. Elevated Windows
    # tokens otherwise assign Administrators as owner rather than the user SID.
    $newFile=Get-Item -Force -LiteralPath $path
    if ($newFile.PSIsContainer -or $newFile.Length -ne 0 -or ($newFile.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Expected a new empty private file' }
    $fileAcl=New-Object Security.AccessControl.FileSecurity
    $fileAcl.SetOwner($owner);$fileAcl.SetAccessRuleProtection($true,$false)
    foreach($sid in $allowed) {
      $id=New-Object Security.Principal.SecurityIdentifier($sid)
      $rule=New-Object Security.AccessControl.FileSystemAccessRule($id,'FullControl','Allow')
      $fileAcl.AddAccessRule($rule)
    }
    [IO.File]::SetAccessControl($path,$fileAcl)
  }
  $item=Get-Item -Force -LiteralPath $path
  if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Reparse points are not private storage' }
  $acl=if($item.PSIsContainer){[IO.Directory]::GetAccessControl($path)}else{[IO.File]::GetAccessControl($path)}
  $sid=$acl.GetOwner([Security.Principal.SecurityIdentifier]).Value
  if ($sid -ne $owner.Value) { throw 'Storage has an unexpected owner' }
  # Windows also grants administrators/SYSTEM access to the user's profile;
  # accept those trusted principals, but never other users or broad groups.
  foreach($ace in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
    if ($ace.AccessControlType -eq 'Allow' -and $ace.IdentityReference.Value -notin $allowed) {
      throw 'Storage permissions are too broad'
    }
  }
  if (!$acl.AreAccessRulesCanonical) { throw 'Noncanonical permissions are not supported' }
  @{ok=$true;directory=$item.PSIsContainer;owner=$sid}|ConvertTo-Json -Compress
} catch {
  if ($env:ORBIT_STORAGE_DIAGNOSTICS -eq '1') { [Console]::Error.WriteLine($_.Exception.Message) }
  [Console]::Error.WriteLine('Orbit requires private, locally owned storage without junctions or broad access.')
  exit 1
}
