Set WshShell = CreateObject("WScript.Shell")

' Bot papkasiga yo'lni yozamiz. Sizdagi yo'l quyidagicha:
BotPath = "C:\Users\AZA\Desktop\Terminal\TaskReminderBot"

' pythonw.exe konsol oynamasdan orqa fonda (background) ishga tushiradi
PythonPath = BotPath & "\venv\Scripts\pythonw.exe"
MainScript = BotPath & "\main.py"

' Command yaratish
Command = Chr(34) & PythonPath & Chr(34) & " " & Chr(34) & MainScript & Chr(34)

' Bot joylashgan papkaga o'tish (Database ishlashi uchun muhim)
WshShell.CurrentDirectory = BotPath

' 0 parametri - oynani umuman ko'rsatmaslik (hidden)
WshShell.Run Command, 0, False
