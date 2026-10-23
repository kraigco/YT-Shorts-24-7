' Starts the dashboard with no console window and opens it in the browser.
' Output and errors go to dashboard.log. Stop it with stop_web.bat.
' To watch the output in a console window instead:  wscript run_web.vbs console
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
If WScript.Arguments.Count > 0 Then
    shell.Run "cmd /k .venv\Scripts\python.exe -u web.py", 1, False
Else
    shell.Run "cmd /c .venv\Scripts\python.exe -u web.py >> dashboard.log 2>&1", 0, False
End If
