' roda o .bat da mesma pasta sem abrir janela
Set fso = CreateObject("Scripting.FileSystemObject")
pasta = fso.GetParentFolderName(WScript.ScriptFullName)
Set WshShell = CreateObject("WScript.Shell")
WshShell.Run """" & pasta & "\iniciar_painel_dono.bat""", 0, False
