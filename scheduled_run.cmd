@echo off
rem Daily resume of the Alien Space of Science hardware run (created by Claude).
rem Removes its own scheduled task once the whole pipeline has finished.
cd /d E:\dataset
echo. >> hw_runs\main.log
echo ===== scheduled run %DATE% %TIME% ===== >> hw_runs\main.log
"C:\Python314\python.exe" run_hw_pipeline.py >> hw_runs\main.log 2>&1
if exist hw_runs\main\reconstructions\DONE schtasks /Delete /TN "AlienSpace-HW-Pipeline" /F >> hw_runs\main.log 2>&1
