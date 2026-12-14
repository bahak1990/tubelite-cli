Set objShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
strDir = fso.GetParentFolderName(WScript.ScriptFullName) & "\tubelite-cli"
objShell.CurrentDirectory = strDir
objShell.Run "pyw -m tubelite serve", 0, False
