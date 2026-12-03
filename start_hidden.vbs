Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "C:\Users\AZA\Desktop\Terminal"
WshShell.Run "cmd.exe /c " & Chr(34) & "C:\Users\AZA\Desktop\Terminal\start_windows.bat" & Chr(34), 0, False
Set WshShell = Nothing
