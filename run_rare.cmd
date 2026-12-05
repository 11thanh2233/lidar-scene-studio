@echo off
rem Chạy cả thí nghiệm trẻ em / trâu bò trên Windows: 2 nhánh x 3 seed, bỏ qua lượt đã có res.json, rồi gộp bảng.
rem   run_rare.cmd D:\robotaxi\.venv\Scripts\python D:\n3exp\pack D:\n3exp\runs 12000
setlocal
set PY=%1
set PACK=%2
set RUNS=%3
set STEPS=%4
set PYTHONIOENCODING=utf-8
for %%s in (1 2 3) do (
  for %%a in (A C) do (
    if not exist %RUNS%\%%a_s%%s\res.json (
      %PY% -X utf8 -I pillarnet.py train --pack %PACK% --arm %%a --seed %%s --steps %STEPS% --out %RUNS%\%%a_s%%s > %RUNS%_%%a_s%%s.log 2>&1
    )
  )
)
%PY% -X utf8 -I pillarnet.py report %RUNS%
