' Starts the dashboard with no console window and opens it in the browser.
' Output and errors go to dashboard.log. Stop it with stop_web.bat.
' To watch the output in a console window instead:  wscript run_web.vbs console
' At Windows login (the Startup shortcut):  wscript run_web.vbs startup  (no browser tab)
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
mode = ""
If WScript.Arguments.Count > 0 Then mode = WScript.Arguments(0)
If mode = "console" Then
    shell.Run "cmd /k .venv\Scripts\python.exe -u web.py", 1, False
ElseIf mode = "startup" Then
    shell.Run "cmd /c .venv\Scripts\python.exe -u web.py --no-browser >> dashboard.log 2>&1", 0, False
Else
    shell.Run "cmd /c .venv\Scripts\python.exe -u web.py >> dashboard.log 2>&1", 0, False
End If
