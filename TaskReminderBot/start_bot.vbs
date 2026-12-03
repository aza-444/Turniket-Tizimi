Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "C:\Users\AZA\Desktop\Terminal\TaskReminderBot"
WshShell.Run chr(34) & "C:\Users\AZA\Desktop\Terminal\TaskReminderBot\venv\Scripts\pythonw.exe" & Chr(34) & " " & Chr(34) & "main.py" & Chr(34), 0
Set WshShell = Nothing
